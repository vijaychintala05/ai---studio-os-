"""Wave 1 reliability tests: backups, safekeeping, data_safety, snapshots, and SQLite v82 migration."""
from __future__ import annotations

import datetime as dt
import io
import sqlite3
from pathlib import Path
from unittest import mock

import pytest

from studioos import backup, data_safety, hooks, safekeeping


def test_dump_row_counts_drains_large_stderr_without_deadlock(tmp_path):
    """#60: >64KB stderr output during pg_restore must not deadlock or block."""
    class FakeProc:
        def __init__(self):
            self.stdout = io.StringIO("COPY public.projects (id) FROM stdin;\n1\n2\n\\.\n")
            self.stderr = io.StringIO("WARNING: " + ("x" * 100_000) + "\n")
        def wait(self, timeout=None):
            return 0
        def kill(self):
            pass

    with mock.patch('subprocess.Popen', return_value=FakeProc()):
        counts = safekeeping.dump_row_counts(tmp_path / 'dummy.dump', {}, timeout=10)
    assert counts == {'public.projects': 2}


def test_due_handles_naive_timestamps_without_typeerror():
    """#61: naive ISO timestamps in status.json must not crash the safekeeping service loop."""
    naive_old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=10)).replace(tzinfo=None).isoformat()
    assert safekeeping.due(naive_old, hours=6) is True
    naive_recent = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()
    assert safekeeping.due(naive_recent, hours=6) is False


def test_data_safety_flags_unrecognized_env_and_severely_overdue_prod_drill(monkeypatch):
    """#63: STUDIOOS_ENV typo must fail health check; severely overdue prod drill must fail."""
    now = dt.datetime(2026, 6, 10, 12, 0, tzinfo=dt.timezone.utc)
    status = {
        'heartbeat': (now - dt.timedelta(minutes=2)).isoformat(),
        'last_backup': {'time': (now - dt.timedelta(hours=1)).isoformat(), 'size_bytes': 1024, 'rows_total': 10, 'backups_kept': 5,
                        'offsite': {'configured': True, 'ok': True},
                        'files': {'configured': True, 'files': 1, 'bytes': 100, 'problems': []}},
        'last_drill': {'time': (now - dt.timedelta(days=10)).isoformat(), 'ok': True, 'tables_checked': 5, 'rows_checked': 10},
        'config': {'backup_every_hours': 6, 'restore_drill_every_hours': 24, 'offsite_configured': True},
    }
    monkeypatch.setenv('STUDIOOS_ENV', 'prod')
    res = data_safety.health(status=status, now=now)
    env_check = next(c for c in res['checks'] if c['key'] == 'environment')
    assert env_check['level'] == 'fail'

    monkeypatch.setenv('STUDIOOS_ENV', 'production')
    res_prod = data_safety.health(status=status, now=now, env='production')
    drill_check = next(c for c in res_prod['checks'] if c['key'] == 'drill')
    assert drill_check['level'] == 'fail'


def test_backup_sqlite_streams_sha256_and_hooks_prune_snapshots(tmp_path, monkeypatch):
    """#70: backup_sqlite verifies integrity & hashes; hooks prune old pre-migration snapshots."""
    src = tmp_path / 'live.sqlite3'
    with sqlite3.connect(src) as con:
        con.execute('CREATE TABLE t (id INTEGER PRIMARY KEY)')
        con.execute('INSERT INTO t VALUES (1)')
    snap_dir = tmp_path / 'snaps'
    log_dir = tmp_path / 'logs'
    monkeypatch.setenv('STUDIOOS_SNAPSHOTS_DIR', str(snap_dir))
    monkeypatch.setenv('STUDIOOS_HOOK_LOG_DIR', str(log_dir))
    monkeypatch.setenv('STUDIOOS_SNAPSHOTS_KEEP', '3')

    from sqlalchemy import create_engine
    eng = create_engine(f'sqlite:///{src}')
    for i in range(5):
        res = hooks.before_schema_migration(eng, f'test-{i}')
        assert res['integrity'] == 'ok' and len(res['sha256']) == 64
    eng.dispose()
    kept = list(snap_dir.glob('before_schema_*'))
    assert len(kept) == 3
