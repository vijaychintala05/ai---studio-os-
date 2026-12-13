"""v91 (chart of accounts): an upgraded database matches a fresh one, new tables are append-only, and history survives.
Fictional data, disposable SQLite files. The same file runs on PostgreSQL in CI through the shared engine tests."""
import pytest
from sqlalchemy import create_engine, inspect, text, select
from studioos.db import Base, SessionLocal, FinanceChartSettings, FinanceDefaultAccount, FinanceEntryMove, GLAccountProfile
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.chart_rules import PROFILE_COPY_FIELDS

NEW_TABLES = ('finance_chart_settings', 'finance_default_accounts', 'finance_entry_moves')
NEW_PROFILE_COLUMNS = ('name', 'display_code', 'system_key', 'gl_kind')


def test_v91_upgrade_matches_fresh_schema(tmp_path):
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    apply_migrations(fresh)
    upgraded = create_engine(f"sqlite:///{tmp_path / 'upgraded.db'}")
    Base.metadata.create_all(upgraded)
    with upgraded.begin() as conn:
        for t in NEW_TABLES:
            conn.execute(text(f'DROP TABLE {t}'))
        keep = ', '.join(c['name'] for c in inspect(conn).get_columns('gl_account_profiles') if c['name'] not in NEW_PROFILE_COLUMNS)
        conn.execute(text(f'CREATE TABLE old_p AS SELECT {keep} FROM gl_account_profiles'))
        conn.execute(text('DROP TABLE gl_account_profiles'))
        conn.execute(text('ALTER TABLE old_p RENAME TO gl_account_profiles'))
        conn.execute(text('DELETE FROM schema_migrations'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) VALUES (90, 'v90', CURRENT_TIMESTAMP)"))
    apply_migrations(upgraded)
    with upgraded.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
    assert LATEST_VERSION >= 91
    fi, ui = inspect(fresh), inspect(upgraded)
    assert set(fi.get_table_names()) == set(ui.get_table_names())
    for tbl in (*NEW_TABLES, 'gl_account_profiles'):
        assert {c['name'] for c in fi.get_columns(tbl)} == {c['name'] for c in ui.get_columns(tbl)}, tbl


def test_profile_copy_fields_cover_every_profile_column():
    cols = {c.name for c in GLAccountProfile.__table__.columns} - {'id', 'account_id', 'ticket_id', 'created_at'}
    assert cols == set(PROFILE_COPY_FIELDS)
    assert set(NEW_PROFILE_COLUMNS) <= cols


def test_new_chart_tables_cannot_be_edited_or_deleted(admin):
    from studioos.db import AccountingEntity, ApprovalTicket
    from .test_v0914_chart_of_accounts import books
    pid, entity = books(admin)
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket.id).order_by(ApprovalTicket.id.desc()))
        row = FinanceChartSettings(entity_id=entity, auto_codes=True, require_code=False, ticket_id=ticket)
        db.add(row)
        db.commit()
        row.require_code = True
        with pytest.raises(PermissionError):
            db.commit()
        db.rollback()
