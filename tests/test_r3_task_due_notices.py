"""Task due-date notices. Fictional data only."""
import datetime as dt

from sqlalchemy import select

from studioos import task_notices, universal_engine as u
from studioos.db import NotificationEvent, SessionLocal, Task, User
from tests.conftest import approved_form


def make(admin, titles_due):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Villa Q', 'budget': '10000'}).json()
    name = admin.get('/api/auth/me').json()['user']
    who = name['display_name'] or name['username']
    for title, due in titles_due:
        approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': title, 'assignee': who, 'due_date': due.isoformat()})


def events():
    with SessionLocal() as db:
        return [(e.kind, e.urgency, e.title, e.body, e.channel) for e in db.scalars(select(NotificationEvent).order_by(NotificationEvent.id))]


def test_one_notice_per_kind_per_day_with_safe_title(admin):
    today = u._today()
    make(admin, [('Slab pour', today - dt.timedelta(days=2)), ('Tile order 24000', today - dt.timedelta(days=1)),
                 ('Plaster', today), ('Paint', today), ('Later job', today + dt.timedelta(days=5))])
    with SessionLocal() as db:
        assert task_notices.send_due_notices(db, today, 9) == 2
        db.commit()
        assert task_notices.send_due_notices(db, today, 10) == 0      # never twice in a day
    late, due = sorted(events())
    assert late[1] == 'urgent' and late[2] == 'You have overdue tasks' and 'Slab pour' in late[3]
    assert due[1] == 'needs_action' and due[2] == 'You have tasks due today' and 'Plaster' in due[3] and 'Later job' not in due[3]
    assert not any(ch.isdigit() for ch in late[2] + due[2])        # nothing that could look like an amount on a lock screen


def test_nothing_before_the_morning_hour_and_nothing_for_finished_tasks(admin):
    today = u._today()
    make(admin, [('Plaster', today)])
    with SessionLocal() as db:
        assert task_notices.send_due_notices(db, today, 6) == 0
        for t in db.scalars(select(Task)):
            t.status = 'done'
        db.commit()
        assert task_notices.send_due_notices(db, today, 9) == 0


def test_only_the_assigned_person_is_told(admin):
    today = u._today()
    make(admin, [('Plaster', today)])
    with SessionLocal() as db:
        for t in db.scalars(select(Task)):
            t.assignee = 'Someone Else'
        db.commit()
        assert task_notices.send_due_notices(db, today, 9) == 0
        assert db.scalars(select(User)).first() is not None
