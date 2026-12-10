"""The AI's private data copy: only what the person may see, read-only, and never the live database.
Fictional data only."""
from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import func, select

from studioos import data_workspace as dw
from studioos.db import Party, Project, ProjectMember, SessionLocal, SiteReport, Task, User
from studioos.time_models import TimeEntry, WorkLeave
from tests.test_v018_time_app import staff


def _make_world(admin):
    """Two projects, one assigned to the site engineer. Fictional names only."""
    with SessionLocal() as db:
        open_p = Project(name='Fictional Lake House', stage='Design')
        hidden_p = Project(name='Fictional Hill Office', stage='Site')
        db.add_all([open_p, hidden_p])
        db.flush()
        a_user = db.scalar(select(User).where(User.username == 'site.dw'))
        db.add(ProjectMember(project_id=open_p.id, user_id=a_user.id))
        t_open = Task(project_id=open_p.id, title='Fictional paint check', assignee='Site Dw', status='done',
                      progress=100, due_date='2026-11-20')
        t_hidden = Task(project_id=hidden_p.id, title='Fictional hidden task', assignee='Ravi Fict', status='open')
        db.add_all([t_open, t_hidden])
        db.flush()
        db.add(TimeEntry(user_id=a_user.id, task_id=t_open.id, work_date='2026-11-18', minutes=120,
                         status='approved', rate_paise_per_hour=50000, cost_paise=100000))
        db.add(TimeEntry(user_id=a_user.id, task_id=t_hidden.id, work_date='2026-11-18', minutes=60, status='draft'))
        db.add(SiteReport(project_id=open_p.id, note='Fictional site note', report_date='2026-11-18'))
        db.add(SiteReport(project_id=hidden_p.id, note='Fictional hidden note', report_date='2026-11-18'))
        db.add(WorkLeave(user_id=a_user.id, start_date='2026-11-19', end_date='2026-11-19', kind='leave'))
        client = Party(kind='client', name='Fictional Client Mehta', gstin='27ABCDE1234F1Z5')
        db.add(client)
        db.flush()
        open_project = db.get(Project, open_p.id)
        open_project.client_id = client.id      # the client is linked to the project the engineer works on
        db.commit()
        return open_p.id, hidden_p.id


@pytest.fixture
def world(admin):
    staff(admin, 'site.dw', 'site_engineer')
    staff(admin, 'manager.dw', 'manager')
    staff(admin, 'viewer.dw', 'viewer')
    staff(admin, 'accounts.dw', 'accounts')
    return _make_world(admin)


def _workspace(username):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        ws = dw.build(db, user)
        return ws


def _rows(ws, table):
    return ws.conn.execute(f'SELECT * FROM "{table}"').fetchall()


def _cols(ws, table):
    return list(ws.tables[table])


def test_site_engineer_sees_only_assigned_projects(world):
    ws = _workspace('site.dw')
    try:
        names = {r[1] for r in _rows(ws, 'projects')}
        assert names == {'Fictional Lake House'}
        assert {r[2] for r in _rows(ws, 'tasks')} == {'Fictional paint check'}
        assert {r[4] for r in _rows(ws, 'site_reports')} == {'Fictional site note'}
    finally:
        ws.close()


def test_site_engineer_never_sees_rates_or_money(world):
    ws = _workspace('site.dw')
    try:
        assert 'cost_paise' not in _cols(ws, 'time_entries')
        assert 'rate_paise_per_hour' not in _cols(ws, 'time_entries')
        assert all(_rows(ws, 'time_entries')), 'own entries are visible'
        assert 'Fictional Hill Office' not in repr(_rows(ws, 'projects'))
    finally:
        ws.close()


def test_site_engineer_sees_only_own_time_and_no_other_staff(world):
    ws = _workspace('site.dw')
    try:
        # One entry on the visible task, one on a hidden task: both are the engineer's own, so both are listed,
        # but nothing belongs to anyone else.
        owners = {r[0] for r in ws.conn.execute('SELECT user_id FROM time_entries')}
        assert len(owners) == 1
        assert [r[1].casefold() for r in _rows(ws, 'staff')] == ['site.dw']
        assert 'Fictional Client Mehta' in repr(_rows(ws, 'parties'))
    finally:
        ws.close()


def test_manager_sees_all_projects_and_staff_time(world):
    ws = _workspace('manager.dw')
    try:
        assert {r[1] for r in _rows(ws, 'projects')} == {'Fictional Lake House', 'Fictional Hill Office'}
        assert {r[1].casefold() for r in _rows(ws, 'staff')} >= {'site.dw', 'manager.dw'}
        assert 'cost_paise' in _cols(ws, 'time_entries')
        assert len(_rows(ws, 'time_entries')) == 2
    finally:
        ws.close()


def test_viewer_sees_no_time_leave_or_other_people(world):
    ws = _workspace('viewer.dw')
    try:
        assert _rows(ws, 'time_entries') == []
        assert _rows(ws, 'work_leave') == []
        assert [r[1].casefold() for r in _rows(ws, 'staff')] == ['viewer.dw']
    finally:
        ws.close()


def test_accounts_sees_money_columns_and_every_project(world):
    ws = _workspace('accounts.dw')
    try:
        assert 'cost_paise' in _cols(ws, 'time_entries')
        assert len(_rows(ws, 'projects')) == 2
    finally:
        ws.close()


def test_tax_identifiers_are_never_copied(world):
    ws = _workspace('manager.dw')
    try:
        assert 'gstin' not in repr(_cols(ws, 'parties'))
        assert '27ABCDE1234F1Z5' not in repr(_rows(ws, 'parties'))
    finally:
        ws.close()


def test_secret_tables_do_not_exist_in_the_copy(world):
    ws = _workspace('manager.dw')
    try:
        names = set(ws.tables)
        assert names <= {spec.name for spec in dw.TABLES}
        assert not names & {'users', 'sessions', 'connector_tokens', 'ai_keys', 'audit'}
    finally:
        ws.close()


@pytest.mark.parametrize('sql', [
    "INSERT INTO projects (id, name) VALUES (99, 'Fictional Injected')",
    "UPDATE projects SET name = 'Fictional Changed'",
    "DELETE FROM tasks",
    "DROP TABLE tasks",
    "CREATE TABLE fictional_new (a)",
    "ATTACH DATABASE '/tmp/claude-0/x.db' AS other",
    "PRAGMA table_info(tasks)",
    "SELECT name FROM sqlite_master",
    "SELECT load_extension('nope')",
    "SELECT 1; DELETE FROM tasks",
])
def test_writes_and_escapes_are_refused(world, sql):
    ws = _workspace('manager.dw')
    try:
        with pytest.raises(dw.QueryError):
            dw.query(ws, sql)
        assert len(_rows(ws, 'tasks')) == 2
    finally:
        ws.close()


def test_select_works_and_is_bounded(world):
    ws = _workspace('manager.dw')
    try:
        result = dw.query(ws, 'SELECT title, status FROM tasks ORDER BY id')
        assert result['columns'] == ['title', 'status']
        assert len(result['rows']) == 2 and result['truncated'] is False
        capped = dw.query(ws, 'SELECT id FROM tasks', max_rows=1)
        assert len(capped['rows']) == 1 and capped['truncated'] is True
    finally:
        ws.close()


def test_a_slow_query_is_stopped(world, monkeypatch):
    ws = _workspace('manager.dw')
    try:
        monkeypatch.setattr(dw, 'QUERY_SECONDS', 0.0)
        slow = ('WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n) '
                'SELECT count(*) FROM n JOIN n AS m')
        with pytest.raises(dw.QueryError):
            dw.query(ws, slow)
    finally:
        ws.close()


def test_the_live_database_is_unchanged_by_any_query(world, admin):
    with SessionLocal() as db:
        before = (db.scalar(select(func.count()).select_from(Task)), db.scalar(select(func.count()).select_from(TimeEntry)))
    ws = _workspace('manager.dw')
    try:
        for sql in ('SELECT * FROM tasks', 'DELETE FROM tasks', 'UPDATE tasks SET status = "x"'):
            try:
                dw.query(ws, sql)
            except dw.QueryError:
                pass
    finally:
        ws.close()
    with SessionLocal() as db:
        after = (db.scalar(select(func.count()).select_from(Task)), db.scalar(select(func.count()).select_from(TimeEntry)))
    assert before == after


def test_describe_lists_only_tables_the_person_may_query(world):
    ws = _workspace('viewer.dw')
    try:
        described = {entry['table'] for entry in dw.describe(ws)}
        assert described == set(ws.tables)
        assert 'time_entries' in described and 'staff' in described
        for entry in dw.describe(ws):
            assert entry['meaning'] and all(c['meaning'] for c in entry['columns'])
    finally:
        ws.close()


def test_every_declared_column_exists_on_its_model():
    for spec in dw.TABLES:
        for column in spec.columns:
            assert hasattr(spec.model, column.attr), f'{spec.name}.{column.attr} is not a column of {spec.model.__name__}'


def test_each_copy_is_separate(world):
    a = _workspace('site.dw')
    b = _workspace('manager.dw')
    try:
        assert a.conn is not b.conn
        assert len(_rows(a, 'projects')) != len(_rows(b, 'projects'))
    finally:
        a.close()
        b.close()
