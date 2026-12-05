"""Section G: stored summaries, rename and hide, and no amounts for roles without money access. Fictional data only."""
from sqlalchemy import create_engine, inspect, select

from studioos import chat_history
from studioos.db import ChatSessionPreference, ChatSessionSummary, ChatSummaryProject, SessionLocal
from studioos.migrations import apply_migrations

from .conftest import write
from .test_chat_history_search import _seed
from .test_v0100_one_graph import add_user, client_for


def rows(client, **params):
    r = client.get('/api/chat/sessions', params=params or {'sort': 'newest'})
    assert r.status_code == 200, r.text
    return {row['id']: row for row in r.json()['items']}


def test_summary_is_written_with_the_change_and_matches_a_rebuild(admin):
    _seed()
    with SessionLocal() as db:
        stored = db.get(ChatSessionSummary, 'hist-sand')   # written by the same commit, before any read
        assert stored and stored.amount_paise == 1250000 and stored.status == 'Open draft'
        before = chat_history.snapshot(db, 'hist-sand')
        chat_history.rebuild(db, ['hist-sand'])
        db.commit()
        assert chat_history.snapshot(db, 'hist-sand') == before


def test_rename_and_hide_survive_a_rebuild(admin):
    _seed()
    assert write(admin, 'post', '/api/chat/sessions/hist-sand/preferences', {'title': 'Fictional sand order'}).status_code == 200
    with SessionLocal() as db:
        chat_history.rebuild(db, ['hist-sand'])
        db.commit()
    assert rows(admin)['hist-sand']['title'] == 'Fictional sand order'
    assert write(admin, 'post', '/api/chat/sessions/hist-sand/preferences', {'hidden': True}).status_code == 200
    assert 'hist-sand' not in rows(admin)


def test_only_the_owner_may_rename(admin):
    _seed()
    add_user(admin, 'fictional.other', 'manager')
    other = client_for('fictional.other')
    try:
        assert write(other, 'post', '/api/chat/sessions/hist-sand/preferences', {'title': 'x'}).status_code == 404
    finally:
        other.close()


def test_a_role_without_money_access_cannot_see_or_probe_amounts(admin):
    add_user(admin, 'fictional.site', 'site_engineer')
    site = client_for('fictional.site')
    try:
        write(site, 'post', '/api/chat', {'message': 'hello'})
        sid, = rows(site)
        with SessionLocal() as db:
            db.get(ChatSessionSummary, sid).amount_paise = 5000
            db.commit()
        for probe in ({'min_paise': '100000'}, {'max_paise': '1'}, {'has': 'amount', 'sort': 'largest'}):
            found = rows(site, **probe)
            assert list(found) == [sid] and found[sid]['amount_paise'] is None
    finally:
        site.close()


def test_history_tables_upgrade_matches_fresh_schema(tmp_path):
    old, fresh = (create_engine(f'sqlite:///{tmp_path / name}') for name in ('old.db', 'fresh.db'))
    tables = [ChatSummaryProject.__table__, ChatSessionSummary.__table__, ChatSessionPreference.__table__]
    try:
        apply_migrations(old)
        with old.begin() as conn:
            for table in tables:
                table.drop(conn)
            conn.exec_driver_sql('DELETE FROM schema_migrations WHERE version >= 83')
        apply_migrations(old)
        apply_migrations(fresh)
        for table in tables:
            shape = [[(c['name'], str(c['type']), c['nullable']) for c in inspect(e).get_columns(table.name)] for e in (old, fresh)]
            assert shape[0] == shape[1]
    finally:
        old.dispose()
        fresh.dispose()
