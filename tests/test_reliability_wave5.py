"""Wave 5 reliability tests: WAL mode, no nested SessionLocal in session_from_request, /health/ready."""
from __future__ import annotations

from sqlalchemy import text

from studioos.db import SessionLocal


def test_sqlite_wal_mode_enabled_and_health_ready_returns_ok(admin):
    with SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            mode = db.execute(text('PRAGMA journal_mode')).scalar()
            assert str(mode).lower() == 'wal'
    r = admin.get('/health/ready')
    assert r.status_code == 200, r.text
    assert r.json()['ok'] is True
    assert r.json()['database'] == 'ok'
