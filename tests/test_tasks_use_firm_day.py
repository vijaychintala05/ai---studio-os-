"""Task due dates are judged by the firm's calendar day (STUDIOOS_TIMEZONE, default India), not the server's UTC day.

Between midnight and 5:30 AM in India the server's UTC day is still yesterday, so a task due yesterday
was not shown as overdue, and the project code for a new project made just after New Year kept the old year.
Fictional data only."""
from datetime import datetime

from studioos import runtime_clock
from studioos.db import SessionLocal, Task
from studioos import project_budget, task_controls, task_panel

# 00:30 on 11 Jun 2030 in India is still 10 Jun 2030 in UTC. A day far from the real clock, so the test
# fails whenever the code reads the machine's own date.
INDIA_PAST_MIDNIGHT = '2030-06-10T19:00:00+00:00'


def _fake_clock(monkeypatch, stamp):
    monkeypatch.setattr(runtime_clock, 'utc_now', lambda: datetime.fromisoformat(stamp))


def _task(due):
    return Task(id=1, project_id=1, title='Fictional site measure', status='open', due_date=due, start_date='')


def test_a_task_due_yesterday_in_india_is_overdue_in_the_task_list(monkeypatch):
    _fake_clock(monkeypatch, INDIA_PAST_MIDNIGHT)
    row = task_panel.serialize_task_row(_task('2030-06-10'), 'Fictional Villa')
    assert row['is_overdue'] is True


def test_the_reminders_count_a_task_due_yesterday_in_india_as_overdue(monkeypatch):
    _fake_clock(monkeypatch, INDIA_PAST_MIDNIGHT)
    out = task_controls.task_reminders_summary(None, [_task('2030-06-10'), _task('2030-06-13')])
    assert [t['due_date'] for t in out['overdue']] == ['2030-06-10']
    assert [t['due_date'] for t in out['due_soon']] == ['2030-06-13']


def test_the_due_within_filter_counts_from_the_firms_day(monkeypatch, admin):
    from tests.test_work_management import _make_project
    pid = _make_project('Fictional Villa Firm Day')
    with SessionLocal() as db:
        db.add(Task(project_id=pid, title='Fictional firm day task', status='open', due_date='2030-06-11'))
        db.commit()
    # Only the firm's day is faked here: a faked UTC clock would also end the signed-in session.
    from datetime import date
    from studioos import chart_of_accounts
    monkeypatch.setattr(chart_of_accounts, 'local_today', lambda: date(2030, 6, 11))
    r = admin.get('/api/work-mgmt/tasks?due_within_days=0')
    assert r.status_code == 200, r.text
    titles = [t['title'] for t in r.json()['tasks']]
    assert 'Fictional firm day task' in titles


def test_a_new_project_code_uses_the_firms_year(monkeypatch):
    _fake_clock(monkeypatch, '2030-12-31T19:00:00+00:00')   # 00:30 on 1 Jan 2031 in India
    with SessionLocal() as db:
        code, centre = project_budget.next_project_code(db, 'FICT')
    assert code.startswith('FICT-2031-')
    assert centre == f'CC-{code}'
