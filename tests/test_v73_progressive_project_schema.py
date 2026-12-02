"""Test the v73 additive progressive project & invoice-derived budget schema."""
from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import MetaData, create_engine, inspect, text

from studioos.db import Base, engine
from studioos.migrations import PROGRESSIVE_PROJECT_COLUMNS, apply_migrations


@contextmanager
def isolated_engine(tmp_path, label):
    if engine.dialect.name != 'postgresql':
        temporary = create_engine(f'sqlite:///{tmp_path / (label + ".sqlite")}')
        try:
            yield temporary
        finally:
            temporary.dispose()
        return
    schema = f'proj_v73_{uuid4().hex}'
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


def test_v73_upgrade_matches_fresh_and_backfills_budgets(tmp_path, monkeypatch):
    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    new_cols = set(PROGRESSIVE_PROJECT_COLUMNS)
    with isolated_engine(tmp_path, 'upgraded') as upgraded, isolated_engine(tmp_path, 'fresh') as fresh:
        old = MetaData()
        for table in Base.metadata.sorted_tables:
            if table.name != 'project_budget_revisions':
                table.to_metadata(old)
        proj_tbl = old.tables['projects']
        for fk in list(proj_tbl.foreign_key_constraints):
            if any(c.name in new_cols for c in fk.columns):
                proj_tbl.constraints.discard(fk)
        for idx in list(proj_tbl.indexes):
            if any(c.name in new_cols for c in idx.columns):
                proj_tbl.indexes.discard(idx)
        for name in new_cols:
            col = proj_tbl.c.get(name)
            if col is not None:
                proj_tbl._columns.remove(col)
        old.create_all(upgraded)
        with upgraded.begin() as conn:
            conn.execute(proj_tbl.insert().values(name='Fictional Funded Villa', budget_paise=150000000))
            conn.execute(proj_tbl.insert().values(name='Fictional Enquiry Studio', budget_paise=0))
            conn.execute(old.tables['schema_migrations'].insert().values(
                version=72, description='Fictional v72 baseline',
            ))
        apply_migrations(upgraded)
        apply_migrations(fresh)
        with upgraded.connect() as prior, fresh.connect() as clean:
            assert prior.scalar(text('SELECT MAX(version) FROM schema_migrations')) >= 73
            assert table_shape(prior, 'projects') == table_shape(clean, 'projects')
            assert table_shape(prior, 'project_budget_revisions') == table_shape(clean, 'project_budget_revisions')
            rows = dict(prior.execute(text(
                'SELECT name, approved_budget_paise FROM projects'
            )).fetchall())
            assert rows['Fictional Funded Villa'] == 150000000
            assert rows['Fictional Enquiry Studio'] is None
