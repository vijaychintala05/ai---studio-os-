"""Task reminders are sent, repeating tasks repeat as often as they say, and the next copy keeps where the task belongs.
Fictional data only."""
import datetime as dt

import pytest
from sqlalchemy import select

from studioos import reminder_core, task_notices
from studioos.db import NotificationEvent, SessionLocal, Task, User
from studioos.time_models import TaskEstimate
from studioos.work_models import ProjectClassification, TaskStructure
from tests.conftest import approved_form, write
from tests.test_v017_work_rules_app import save

DAY = dt.date(2030, 6, 12)


def make_task(admin, **extra):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House', 'budget': '100000'}).json()
    r = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Order fictional tiles', **extra})
    assert r.status_code == 200, r.text
    return p, r.json()


def sent(day=DAY, hour=9, minute=0):
    with SessionLocal() as db:
        task_notices.send_task_reminders(db, dt.datetime(day.year, day.month, day.day, hour, minute))
        db.commit()
        return [(e.recipient_id, e.title, e.body) for e in db.scalars(select(NotificationEvent).where(
            NotificationEvent.kind.like('task_reminder:%')).order_by(NotificationEvent.id))]


def change(admin, task_id, data):
    r = write(admin, 'patch', f'/api/tasks/{task_id}', data)
    assert r.status_code == 200, r.text
    r = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': []})
    assert r.status_code == 200, r.text


def me():
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == 'admin'))


# ------------------------------------------------------------------ when a reminder is for

@pytest.mark.parametrize('when,expected', [
    ('1 day before', dt.datetime(2030, 6, 11, 9, 0)),
    ('2 days before, 14:30', dt.datetime(2030, 6, 10, 14, 30)),
    ('1 week before, 9:15 AM', dt.datetime(2030, 6, 5, 9, 15)),
    ('On the due date, 6 pm', dt.datetime(2030, 6, 12, 18, 0)),
    ('2030-06-01', dt.datetime(2030, 6, 1, 9, 0)),
    ('2030-06-01 08:00', dt.datetime(2030, 6, 1, 8, 0)),
    ('when the tiles arrive', None), ('2030-02-31', None), ('1 day before, 25:00', None),
])
def test_a_reminder_is_read_as_a_day_and_time(when, expected):
    assert reminder_core.fire_at(when, '2030-06-12') == expected


def test_a_reminder_that_counts_from_the_due_date_needs_one():
    assert reminder_core.fire_at('1 day before', '') is None


# ------------------------------------------------------------------ sending

def test_a_reminder_reaches_the_person_once_at_its_time(admin):
    make_task(admin, assignee='admin', due_date='2030-06-13', reminders=[{'when': '1 day before, 10:00', 'note': 'Call the shop'}])
    assert sent(hour=9, minute=59) == []
    got = sent(hour=10)
    assert len(got) == 1
    who, title, body = got[0]
    assert who == me().id
    assert 'tiles' not in title.lower()                     # a lock screen never shows the task's name
    assert 'Order fictional tiles' in body and 'Call the shop' in body
    assert len(sent(hour=11)) == 1                          # once, however often the scheduler runs


def test_a_reminder_follows_the_due_date_when_it_moves(admin):
    _, t = make_task(admin, assignee='admin', due_date='2030-06-13', reminders=[{'when': '1 day before', 'note': ''}])
    assert len(sent()) == 1
    change(admin, t['id'], {'due_date': '2030-06-20'})
    assert len(sent()) == 1
    assert len(sent(dt.date(2030, 6, 19))) == 2


def test_finished_tasks_and_long_past_reminders_stay_quiet(admin):
    _, t = make_task(admin, assignee='admin', due_date='2030-06-13', reminders=[{'when': '1 day before', 'note': ''}])
    assert sent(dt.date(2030, 6, 25)) == []
    with SessionLocal() as db:
        db.get(Task, t['id']).status = 'done'
        db.commit()
    assert sent() == []


def test_a_reminder_nobody_can_read_is_refused_with_plain_words(admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hut', 'budget': '1000'}).json()
    base = {'project_id': p['id'], 'title': 'Fictional job', 'due_date': '2030-06-13'}
    r = write(admin, 'post', '/api/tasks', {**base, 'reminders': [{'when': 'soonish', 'note': ''}]})
    assert r.status_code == 400 and 'reminder' in r.text.lower()
    r = write(admin, 'post', '/api/tasks', {**base, 'due_date': '', 'reminders': [{'when': '1 day before', 'note': ''}]})
    assert r.status_code == 400 and 'due date' in r.text


def test_an_old_reminder_nobody_can_read_does_not_block_other_changes(admin):
    _, t = make_task(admin, due_date='2030-06-13')
    with SessionLocal() as db:
        db.get(Task, t['id']).reminders = [{'when': 'soonish', 'note': 'old'}]
        db.commit()
    change(admin, t['id'], {'title': 'New name', 'reminders': [{'when': 'soonish', 'note': 'old'}]})
    assert sent() == []


# ------------------------------------------------------------------ repeating tasks

@pytest.mark.parametrize('frequency,interval,expected', [
    ('daily', 1, '2026-06-02'), ('weekly', 1, '2026-06-08'), ('weekly', 3, '2026-06-22'), ('biweekly', 1, '2026-06-15'),
    ('biweekly', 2, '2026-06-29'), ('monthly', 1, '2026-07-01'), ('quarterly', 1, '2026-09-01'), ('quarterly', 3, '2027-03-01'),
])
def test_a_repeating_task_repeats_as_often_as_it_says(frequency, interval, expected):
    from studioos.task_controls import next_occurrence_dates
    task = Task(title='Fictional repeat', due_date='2026-06-01', start_date='2026-05-30',
                recurrence={'frequency': frequency, 'interval': interval, 'until': ''})
    start, due = next_occurrence_dates(task, ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'])
    assert due == expected
    assert (dt.date.fromisoformat(due) - dt.date.fromisoformat(start)).days == 2


def test_the_next_copy_keeps_its_place_in_the_project(admin):
    p, t = make_task(admin, assignee='admin', due_date='2030-06-03', start_date='2030-06-01', room='Kitchen', trade='Tiling',
                     estimated_minutes=240, recurrence={'frequency': 'weekly', 'interval': 1, 'until': ''},
                     reminders=[{'when': '1 day before', 'note': ''}, {'when': '2030-06-02 08:00', 'note': 'Bring samples'}])
    save(admin, 'work_stage', {'project_id': p['id'], 'name': 'Finishes', 'client_visible': True})
    parent = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional parent'}).json()
    stage = admin.get(f"/api/work/projects/{p['id']}/structure").json()['stages'][0]['id']
    save(admin, 'work_task_structure', {'task_id': t['id'], 'stage_id': stage, 'parent_task_id': parent['id'], 'client_visible': True})
    save(admin, 'work_area', {'project_id': p['id'], 'kind': 'room', 'name': 'Kitchen', 'zone': '', 'revision': 0, 'archived': False})
    with SessionLocal() as db:
        from studioos.work_models import ProjectArea
        room = db.scalar(select(ProjectArea.id))
        db.add(ProjectClassification(project_id=p['id'], source='task', source_id=t['id'], room_ids=[room]))
        db.commit()
    done = write(admin, 'patch', f"/api/tasks/{t['id']}/complete")
    assert done.status_code == 200, done.text
    r = write(admin, 'post', f"/api/tickets/{done.json()['ticket_id']}/approve-and-save", {'confirmed': []})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        nxt = db.scalar(select(Task).where(Task.title == 'Order fictional tiles', Task.status == 'open'))
        assert (nxt.start_date, nxt.due_date, nxt.room, nxt.trade) == ('2030-06-08', '2030-06-10', 'Kitchen', 'Tiling')
        place = db.get(TaskStructure, nxt.id)
        assert (place.stage_id, place.parent_task_id, place.client_visible, place.start_date) == (stage, parent['id'], True, '2030-06-08')
        assert db.get(TaskEstimate, nxt.id).minutes == 240
        assert [x['when'] for x in nxt.reminders] == ['1 day before', '2030-06-09 08:00']   # a fixed day moves on with the task
        copy = db.scalar(select(ProjectClassification).where(ProjectClassification.source == 'task', ProjectClassification.source_id == nxt.id))
        assert copy.room_ids == [room]
