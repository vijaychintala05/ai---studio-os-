"""Test the v72 additive task migration against a fictional pre-v72 database."""
from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import Column, ForeignKey, Integer, MetaData, create_engine, inspect, text

from studioos.db import Base, engine
from studioos.migrations import _task_panel_columns, apply_migrations


@contextmanager
def isolated_engine(tmp_path, label):
    if engine.dialect.name != 'postgresql':
        temporary = create_engine(f'sqlite:///{tmp_path / (label + ".sqlite")}')
        try:
            yield temporary
        finally:
            temporary.dispose()
        return
    schema = f'task_v72_{uuid4().hex}'
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA {schema}'))
    temporary = create_engine(engine.url, connect_args={'options': f'-c search_path={schema}'})
    try:
        yield temporary
    finally:
        temporary.dispose()
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))


def table_shape(conn, table):
    inspector = inspect(conn)
    columns = {col['name']: (str(col['type']), col['nullable']) for col in inspector.get_columns(table)}
    unique = {tuple(key['column_names']) for key in inspector.get_unique_constraints(table)}
    indexes = {(tuple(index['column_names']), index['unique']) for index in inspector.get_indexes(table)}
    return columns, unique, indexes


def test_v72_upgrade_matches_fresh_and_preserves_existing_tasks(tmp_path, monkeypatch):
    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    new_cols = set(_task_panel_columns(engine.dialect.name))
    with isolated_engine(tmp_path, 'upgraded') as upgraded, isolated_engine(tmp_path, 'fresh') as fresh:
        old = MetaData()
        for table in Base.metadata.sorted_tables:
            table.to_metadata(old)
        tasks_tbl = old.tables['tasks']
        for fk in list(tasks_tbl.foreign_key_constraints):
            if any(c.name in new_cols for c in fk.columns):
                tasks_tbl.constraints.discard(fk)
        for idx in list(tasks_tbl.indexes):
            if any(c.name in new_cols for c in idx.columns):
                tasks_tbl.indexes.discard(idx)
        for name in new_cols:
            col = tasks_tbl.c.get(name)
            if col is not None:
                tasks_tbl._columns.remove(col)
        # Simulate pre-v72 NOT NULL constraint on tasks.project_id.
        tasks_tbl.c['project_id'].nullable = False
        old.create_all(upgraded)
        with upgraded.begin() as conn:
            res = conn.execute(old.tables['projects'].insert().values(name='Fictional Horizon Villa'))
            pid = res.inserted_primary_key[0]
            conn.execute(tasks_tbl.insert().values(
                project_id=pid,
                title='Fictional existing task',
                assignee='Asha',
                due_date='2026-12-10',
                status='open',
                progress=0,
            ))
            conn.execute(old.tables['schema_migrations'].insert().values(
                version=71, description='Fictional v71 baseline',
            ))
        apply_migrations(upgraded)
        apply_migrations(fresh)
        with upgraded.connect() as prior, fresh.connect() as clean:
            assert prior.scalar(text('SELECT MAX(version) FROM schema_migrations')) >= 72
            assert prior.scalar(text('SELECT title FROM tasks')) == 'Fictional existing task'
            assert table_shape(prior, 'tasks') == table_shape(clean, 'tasks')
            cols = table_shape(prior, 'tasks')[0]
            assert cols['project_id'][1] is True
            assert new_cols <= cols.keys()
