"""Schema v102: the AI chat V2 working tables (fictional data only). Additive, upgraded equals fresh, constraints hold."""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from studioos.db import Base
from studioos.migrations import LATEST_VERSION, apply_migrations

NEW_TABLES = {'ai_turns', 'ai_turn_events', 'ai_drafts', 'ai_draft_versions', 'chat_message_sources'}


def _shape(engine, tables):
    insp = inspect(engine)
    shape = {}
    for table in sorted(tables):
        shape[table] = {
            'columns': {c['name']: (str(c['type']), c['nullable']) for c in insp.get_columns(table)},
            'pk': tuple(insp.get_pk_constraint(table)['constrained_columns']),
            'unique': sorted(tuple(u['column_names']) for u in insp.get_unique_constraints(table)),
            'indexes': sorted((tuple(i['column_names']), bool(i['unique'])) for i in insp.get_indexes(table)),
            'fks': sorted((tuple(f['constrained_columns']), f['referred_table']) for f in insp.get_foreign_keys(table)),
            'checks': sorted((c['name'], ' '.join(str(c['sqltext']).split())) for c in insp.get_check_constraints(table)),
        }
    return shape


def _columns(engine):
    insp = inspect(engine)
    return {t: {c['name']: (str(c['type']), c['nullable']) for c in insp.get_columns(t)} for t in insp.get_table_names()}


def test_upgrade_from_v101_matches_a_fresh_database_and_changes_nothing_else(tmp_path):
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    apply_migrations(fresh)
    # A v101 database: every table except the five new ones, marked as schema version 101.
    old = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(old)
    with old.begin() as conn:
        for table in ('ai_draft_versions', 'ai_drafts', 'ai_turn_events', 'ai_turns', 'chat_message_sources'):
            conn.execute(text(f'DROP TABLE {table}'))
        conn.execute(text('DELETE FROM schema_migrations'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) VALUES (101, 'v101', CURRENT_TIMESTAMP)"))
    before = _columns(old)
    assert not NEW_TABLES & set(before)
    apply_migrations(old)
    with old.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 102
        assert conn.scalar(text('SELECT COUNT(*) FROM schema_migrations WHERE version = 102')) == 1
    assert set(inspect(old).get_table_names()) == set(inspect(fresh).get_table_names())
    assert _shape(old, NEW_TABLES) == _shape(fresh, NEW_TABLES)
    # No older table gained, lost or changed a column. (Indexes are not compared: the older steps of apply_migrations
    # add some indexes on every run, which is not part of v102.)
    assert {t: c for t, c in _columns(old).items() if t in before} == before


def test_applying_the_migration_twice_is_harmless(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'twice.db'}")
    apply_migrations(engine)
    apply_migrations(engine)
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT COUNT(*) FROM schema_migrations WHERE version = 102')) == 1


@pytest.fixture
def conn(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'rules.db'}")
    apply_migrations(engine)
    with engine.connect() as c:
        c.execute(text('PRAGMA foreign_keys=OFF'))      # these tests check the table's own rules, not parent rows
        yield c
        c.rollback()


def _turn(conn, turn_id='t1', request='req-1', user=1, status='queued'):
    conn.execute(text("INSERT INTO ai_turns (id, user_id, session_id, client_request_id, request_hash, status, access_scope, "
                      "attempt, cancel_requested, last_seq, created_at) "
                      "VALUES (:i, :u, 's1', :r, 'h', :s, '', 0, 0, 0, CURRENT_TIMESTAMP)"),
                 {'i': turn_id, 'u': user, 'r': request, 's': status})


def test_the_same_request_id_cannot_make_two_turns_for_one_person(conn):
    _turn(conn)
    with pytest.raises(IntegrityError):
        _turn(conn, turn_id='t2')                       # a retried send: same person, same client request id
    _turn(conn, turn_id='t3', user=2)                   # another person may use the same id
    _turn(conn, turn_id='t4', request='req-2')          # the same person's next request is a new turn


def test_only_one_turn_per_conversation_can_be_running(conn):
    _turn(conn, turn_id='r1', request='a', status='running')
    with pytest.raises(IntegrityError):
        _turn(conn, turn_id='r2', request='b', status='running')       # two workers starting the same conversation
    _turn(conn, turn_id='q1', request='c', status='queued')            # waiting turns may queue behind it
    _turn(conn, turn_id='q2', request='d', status='queued')
    conn.execute(text("UPDATE ai_turns SET status = 'done' WHERE id = 'r1'"))
    conn.execute(text("UPDATE ai_turns SET status = 'running' WHERE id = 'q1'"))   # the next one may start once it is finished


def test_status_and_kind_lists_are_checked_in_code_not_by_the_database():
    """A database CHECK on a list that will grow cannot be changed on an upgraded database, so none is used (see the module notes)."""
    from studioos import ai_turn_models as m
    assert set(m.TURN_STATUSES) >= {'queued', 'running', 'done', 'failed', 'cancelled', 'interrupted'}
    assert {'text_final', 'draft', 'access_changed', 'done'} <= set(m.EVENT_KINDS)
    names = {c.name for t in (m.AiTurn, m.AiTurnEvent, m.AiDraft, m.AiDraftVersion, m.ChatMessageSource)
             for c in t.__table__.constraints if c.name}
    assert not {n for n in names if n in ('ck_ai_turn_status', 'ck_ai_turn_event_kind', 'ck_ai_draft_status', 'ck_chat_source_kind')}


def _event(conn, turn_id, seq, kind='status'):
    conn.execute(text("INSERT INTO ai_turn_events (turn_id, seq, kind, payload, scope, created_at) "
                      "VALUES (:t, :s, :k, '{}', '', CURRENT_TIMESTAMP)"), {'t': turn_id, 's': seq, 'k': kind})


def test_turn_events_are_numbered_once_each_from_one(conn):
    _turn(conn)
    _event(conn, 't1', 1)
    _event(conn, 't1', 2)
    with pytest.raises(IntegrityError):
        _event(conn, 't1', 2)                           # the same number twice
    with pytest.raises(IntegrityError):
        _event(conn, 't1', 0)                           # numbering starts at 1
    _turn(conn, turn_id='t2', request='req-2')
    _event(conn, 't2', 1)                               # another turn has its own numbering


def _draft(conn, draft_id, turn_id, op, item_id=None, version=1, status='open'):
    conn.execute(text("INSERT INTO ai_drafts (id, turn_id, op_index, owner_id, session_id, ticket_item_id, kind, version, status, created_at) "
                      "VALUES (:i, :t, :o, 1, 's1', :it, 'finance_expense', :v, :st, CURRENT_TIMESTAMP)"),
                 {'i': draft_id, 't': turn_id, 'o': op, 'it': item_id, 'v': version, 'st': status})


def test_one_draft_per_operation_of_a_turn(conn):
    _turn(conn)
    _draft(conn, 'd1', 't1', 0, item_id=10)
    with pytest.raises(IntegrityError):
        _draft(conn, 'd2', 't1', 0, item_id=11)         # a retried worker preparing the same operation again
    _draft(conn, 'd3', 't1', 1, item_id=12)             # the turn's second operation is a different draft
    with pytest.raises(IntegrityError):
        _draft(conn, 'd4', 't1', 2, item_id=10)         # one ticket item belongs to one draft
    _draft(conn, 'd5', None, 0)                         # drafts made outside a turn: no turn, so no clash
    _draft(conn, 'd6', None, 0)


def test_draft_version_starts_at_one(conn):
    _turn(conn)
    with pytest.raises(IntegrityError):
        _draft(conn, 'd1', 't1', 0, version=0)


def test_each_draft_version_is_stored_once(conn):
    _turn(conn)
    _draft(conn, 'd1', 't1', 0)
    ins = text("INSERT INTO ai_draft_versions (draft_id, version, payload, fingerprint, created_at) "
               "VALUES ('d1', :v, '{}', 'f', CURRENT_TIMESTAMP)")
    conn.execute(ins, {'v': 1})
    conn.execute(ins, {'v': 2})
    with pytest.raises(IntegrityError):
        conn.execute(ins, {'v': 2})
    with pytest.raises(IntegrityError):
        conn.execute(ins, {'v': 0})


def test_a_reply_source_is_recorded_once(conn):
    ins = text("INSERT INTO chat_message_sources (message_id, resource_kind, resource_id, resource_key, scope_hash) "
               "VALUES (7, :k, :r, :key, '')")
    conn.execute(ins, {'k': 'project', 'r': 3, 'key': ''})
    conn.execute(ins, {'k': 'project', 'r': 4, 'key': ''})
    conn.execute(ins, {'k': 'finance', 'r': 0, 'key': 'bank'})        # a resource with a name instead of a number
    conn.execute(ins, {'k': 'finance', 'r': 0, 'key': 'payroll'})
    with pytest.raises(IntegrityError):
        conn.execute(ins, {'k': 'project', 'r': 3, 'key': ''})
    with pytest.raises(IntegrityError):
        conn.execute(ins, {'k': 'finance', 'r': 0, 'key': 'bank'})


def test_the_new_tables_hold_no_business_state():
    """They are working state, not business records: not in the write-guard list, and the guard test lists them as operational."""
    from studioos import db as models
    tracked = {e if isinstance(e, str) else e.__tablename__ for e in models._TRACKED}
    assert not NEW_TABLES & tracked
    assert NEW_TABLES <= set(Base.metadata.tables)


# ---- the same checks on PostgreSQL 16 (skipped on SQLite; CI runs the suite on both) ------------------------------------------

@pytest.fixture
def pg():
    from studioos.db import engine
    if engine.dialect.name != 'postgresql':
        pytest.skip('PostgreSQL only')
    Base.metadata.drop_all(engine)
    apply_migrations(engine)
    return engine


def test_postgres_upgrade_from_v101_matches_fresh(pg):
    fresh = _shape(pg, NEW_TABLES)
    older = _columns(pg)
    older = {t: c for t, c in older.items() if t not in NEW_TABLES}
    with pg.begin() as conn:
        for table in ('ai_draft_versions', 'ai_drafts', 'ai_turn_events', 'ai_turns', 'chat_message_sources'):
            conn.execute(text(f'DROP TABLE {table}'))
        conn.execute(text('DELETE FROM schema_migrations'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) VALUES (101, 'v101', CURRENT_TIMESTAMP)"))
    apply_migrations(pg)
    with pg.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 102
    assert _shape(pg, NEW_TABLES) == fresh
    assert {t: c for t, c in _columns(pg).items() if t not in NEW_TABLES} == older


def test_postgres_rules_hold_with_real_parent_rows(pg):
    from studioos.db import ChatSession, SessionLocal, User
    with SessionLocal() as db:
        user = User(username='fictional-pg-user', password_hash='x', role='admin')
        db.add(user)
        db.flush()
        db.add(ChatSession(id='pg-s1', user_id=user.id))
        db.commit()
        uid = user.id
    turn = text("INSERT INTO ai_turns (id, user_id, session_id, client_request_id, request_hash, status, access_scope, attempt, "
                "cancel_requested, last_seq, created_at) VALUES (:i, :u, 'pg-s1', :r, 'h', :s, '', 0, false, 0, CURRENT_TIMESTAMP)")
    with pg.connect() as conn:
        conn.execute(turn, {'i': 'p1', 'u': uid, 'r': 'req-1', 's': 'queued'})
        conn.commit()
        with pytest.raises(IntegrityError):                                   # a retried send
            conn.execute(turn, {'i': 'p2', 'u': uid, 'r': 'req-1', 's': 'queued'})
        conn.rollback()
        conn.execute(turn, {'i': 'p3', 'u': uid, 'r': 'req-3', 's': 'running'})
        conn.commit()
        with pytest.raises(IntegrityError):                                   # a second running turn in the same conversation
            conn.execute(turn, {'i': 'p4', 'u': uid, 'r': 'req-4', 's': 'running'})
        conn.rollback()
        ev = text("INSERT INTO ai_turn_events (turn_id, seq, kind, payload, scope, created_at) "
                  "VALUES ('p1', :s, 'status', '{}', '', CURRENT_TIMESTAMP)")
        conn.execute(ev, {'s': 1})
        conn.commit()
        for seq in (1, 0):                                                  # the same number twice; numbering starts at 1
            with pytest.raises(IntegrityError):
                conn.execute(ev, {'s': seq})
            conn.rollback()
        draft = text("INSERT INTO ai_drafts (id, turn_id, op_index, owner_id, session_id, kind, version, status, created_at) "
                     "VALUES (:i, 'p1', :o, :u, 'pg-s1', 'finance_expense', 1, 'open', CURRENT_TIMESTAMP)")
        conn.execute(draft, {'i': 'pd1', 'o': 0, 'u': uid})
        conn.commit()
        with pytest.raises(IntegrityError):                                   # one draft per operation of a turn
            conn.execute(draft, {'i': 'pd2', 'o': 0, 'u': uid})
        conn.rollback()
        ver = text("INSERT INTO ai_draft_versions (draft_id, version, payload, fingerprint, created_at) "
                   "VALUES ('pd1', :v, '{}', 'f', CURRENT_TIMESTAMP)")
        conn.execute(ver, {'v': 1})
        conn.commit()
        with pytest.raises(IntegrityError):                                   # each version once
            conn.execute(ver, {'v': 1})
        conn.rollback()
