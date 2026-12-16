"""Fast per-test database reset for the test suite (opt-in: STUDIOOS_TEST_FAST_RESET=1).

Why: the ``client`` fixture used to drop every table and run the whole migration chain
(``init_db``) before each of about 4,500 tests. That costs about 1 second a test and was
roughly 90% of the suite's run time. Here the first test builds the schema the same way as
before and keeps a snapshot of it; every later test gets the snapshot back instead:

* PostgreSQL: the snapshot is a template database, and the test database is re-created from it.
* SQLite: the snapshot is a copy of the database file, copied back over the test database.

The state a test starts from is the same as a fresh ``drop_all`` + ``init_db``. A snapshot is
kept per distinct set of ``STUDIOOS_*`` environment variables, because the migrations read
some of them. If anything in the fast path fails, the reset falls back to the full rebuild
(and says so once), so a problem here makes the suite slower, never wrong.

Only ever used on the disposable test database named by STUDIOOS_TEST_DATABASE_URL (or the
default ``data/studioos_stage1_pytest.db``). Nothing here is imported by the application.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import warnings
from pathlib import Path

from sqlalchemy import create_engine, text


def fast_reset_enabled() -> bool:
    return os.environ.get('STUDIOOS_TEST_FAST_RESET', '').strip().lower() in {'1', 'true', 'yes', 'on'}


def _environment_key() -> str:
    """Snapshots are only reused when the migrations would have seen the same settings."""
    parts = sorted(f'{k}={v}' for k, v in os.environ.items() if k.startswith('STUDIOOS_') and k != 'STUDIOOS_TEST_SHARD')
    parts.append('DATABASE_URL=' + os.environ.get('DATABASE_URL', ''))
    return hashlib.sha1('\n'.join(parts).encode()).hexdigest()[:10]


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


class DatabaseResetter:
    """Resets the test database to a fresh, migrated, seeded state before a test."""

    def __init__(self, engine, rebuild):
        self.engine = engine
        self.rebuild = rebuild          # the original: drop_all + init_db
        self.snapshots: dict[str, object] = {}
        self.disabled = not fast_reset_enabled()
        self.url = engine.url
        self.is_sqlite = self.url.get_backend_name() == 'sqlite'
        if self.is_sqlite and (not self.url.database or self.url.database == ':memory:'):
            self.disabled = True        # nothing on disk to copy

    # -- public -----------------------------------------------------------------
    def reset(self) -> None:
        if self.disabled:
            self.rebuild()
            return
        key = _environment_key()
        try:
            if key in self.snapshots:
                self._restore(key)
            else:
                self.rebuild()
                self._take_snapshot(key)
        except Exception as exc:        # never let the speed-up make a test wrong
            self.disabled = True
            warnings.warn(f'Fast test-database reset turned off, using the full rebuild: {exc!r}')
            self.rebuild()

    def close(self) -> None:
        """Remove the snapshots (template databases / files) when the test run ends."""
        try:
            self.engine.dispose()
            for snap in self.snapshots.values():
                if self.is_sqlite:
                    Path(snap).unlink(missing_ok=True)
                else:
                    self._drop_database(snap)
        except Exception:
            pass
        self.snapshots.clear()

    # -- SQLite -----------------------------------------------------------------
    def _sqlite_paths(self):
        db = Path(self.url.database)
        return db, [Path(str(db) + '-wal'), Path(str(db) + '-shm')]

    def _sqlite_snapshot_path(self, key: str) -> Path:
        db, _ = self._sqlite_paths()
        return db.with_name(f'{db.name}.snapshot-{key}-{os.getpid()}')

    # -- PostgreSQL -------------------------------------------------------------
    def _maintenance_engine(self):
        return create_engine(self.url.set(database='postgres'), isolation_level='AUTOCOMMIT')

    def _drop_database(self, name: str) -> None:
        admin = self._maintenance_engine()
        try:
            with admin.connect() as conn:
                conn.execute(text(f'DROP DATABASE IF EXISTS {_quote(name)} WITH (FORCE)'))
        finally:
            admin.dispose()

    def _clone_database(self, source: str, target: str) -> None:
        admin = self._maintenance_engine()
        try:
            with admin.connect() as conn:
                # PostgreSQL 15+ can copy the files directly, which is about twice as fast
                # as the default for this small, throwaway database.
                strategy = ' STRATEGY FILE_COPY' if int(conn.execute(text('SHOW server_version_num')).scalar()) >= 150000 else ''
                conn.execute(text(f'DROP DATABASE IF EXISTS {_quote(target)} WITH (FORCE)'))
                conn.execute(text(f'CREATE DATABASE {_quote(target)} TEMPLATE {_quote(source)}{strategy}'))
        finally:
            admin.dispose()

    # -- take / restore ---------------------------------------------------------
    def _take_snapshot(self, key: str) -> None:
        self.engine.dispose()           # no open connections while copying
        if self.is_sqlite:
            db, _ = self._sqlite_paths()
            snap = self._sqlite_snapshot_path(key)
            snap.unlink(missing_ok=True)
            src = sqlite3.connect(str(db))
            try:
                dst = sqlite3.connect(str(snap))
                try:
                    src.backup(dst)     # consistent copy even in WAL mode
                finally:
                    dst.close()
            finally:
                src.close()
            self.snapshots[key] = snap
        else:
            template = f'{self.url.database}_tpl_{key}'[:63]
            self._clone_database(self.url.database, template)
            self.snapshots[key] = template

    def _restore(self, key: str) -> None:
        self.engine.dispose()           # close pooled connections first
        snap = self.snapshots[key]
        if self.is_sqlite:
            db, sidecars = self._sqlite_paths()
            for extra in sidecars:
                extra.unlink(missing_ok=True)
            shutil.copyfile(snap, db)
        else:
            self._clone_database(snap, self.url.database)
