"""Verify schema v74 upgrade (task_comments and task_templates) matches a fresh database."""
from __future__ import annotations

from sqlalchemy import create_engine, inspect

from studioos.db import Base, TaskComment
from studioos.migrations import LATEST_VERSION, apply_migrations


def _table_columns(engine, table_name: str) -> set[str]:
    return {col['name'] for col in inspect(engine).get_columns(table_name)}


def test_v74_upgraded_database_matches_fresh(tmp_path):
    assert LATEST_VERSION >= 74
    fresh = create_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    Base.metadata.create_all(fresh)
    apply_migrations(fresh)

    upgraded = create_engine(f"sqlite:///{(tmp_path / 'upgraded.db').as_posix()}")
    Base.metadata.create_all(upgraded)
    with upgraded.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS task_comments")
        conn.exec_driver_sql("DROP TABLE IF EXISTS task_templates")
    apply_migrations(upgraded)

    for tbl in ('task_comments', 'task_templates'):
        assert _table_columns(upgraded, tbl) == _table_columns(fresh, tbl)
        assert len(_table_columns(upgraded, tbl)) >= 6
