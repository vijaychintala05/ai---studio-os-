"""Overdue tasks reach the manager after one working day and the Admin after three; holidays reach everyone. Fictional data only."""
import datetime as dt

from sqlalchemy import select

from studioos import business_notices as B
from studioos.db import NotificationEvent, Project, SessionLocal, Task, User, now
from studioos.people_models import PersonJob
from studioos.time_models import WorkHoliday
from studioos.time_rules import studio_today
from tests.test_r4_business_notices import person

THURSDAY = dt.date(2027, 3, 4)     # 7 March 2027 is a Sunday, the weekly day off


def task(db, title, assignee, due):
    project = db.scalar(select(Project)) or Project(name='Fictional Villa', client='Fictional Client')
    db.add(project)
    db.flush()
    row = Task(project_id=project.id, title=title, assignee=assignee, due_date=due.isoformat(), status='open')
    db.add(row)
    db.flush()
    return row


def notices(db, prefix):
    names = {u.id: u.username for u in db.scalars(select(User))}
    return [(names[e.recipient_id], e.title, e.body) for e in db.scalars(select(NotificationEvent).order_by(NotificationEvent.id))
            if e.kind.startswith(prefix)]


def run(day):
    with SessionLocal() as db:
        B.overdue_escalation(db, day)
        db.commit()
        return notices(db, 'team_late'), notices(db, 'owner_late')


def test_the_manager_hears_after_one_working_day_and_the_admin_after_three(admin):
    with SessionLocal() as db:
        ravi, boss = person(db, 'fictional_ravi', 'architect'), person(db, 'fictional_boss', 'manager')
        person(db, 'fictional_other', 'manager')
        db.add(PersonJob(user_id=ravi.id, effective_from='2027-01-01', manager_id=boss.id))
        task(db, 'Order tiles', 'Fictional_Ravi', THURSDAY)
        db.commit()
    assert run(dt.date(2027, 3, 5)) == ([], [])                                   # Friday: the person is reminded, nobody else
    team, owner = run(dt.date(2027, 3, 6))                                        # Saturday: one working day later
    assert [(who, title) for who, title, _ in team] == [('fictional_boss', 'Your team has overdue tasks')] and owner == []
    assert team[0][2] == 'Order tiles (Fictional_Ravi, 1 day late)'
    assert len(run(dt.date(2027, 3, 6))[0]) == 1                                  # once a day
    assert len(run(dt.date(2027, 3, 7))[0]) == 1                                  # Sunday: nothing is sent
    assert run(dt.date(2027, 3, 8))[1] == []                                      # Monday: two working days
    owner = run(dt.date(2027, 3, 9))[1]                                           # Tuesday: three
    assert [title for _, title, _ in owner] == ['Tasks are overdue by three days or more']


def test_a_holiday_does_not_count_as_a_day_late(admin):
    with SessionLocal() as db:
        person(db, 'fictional_boss', 'manager')
        task(db, 'Check plan', '', THURSDAY)
        db.add(WorkHoliday(holiday_date='2027-03-06', name='Fictional Festival', created_by='admin'))
        db.commit()
    assert run(dt.date(2027, 3, 6)) == ([], [])
    team, _ = run(dt.date(2027, 3, 8))
    assert team[0][2] == 'Check plan (nobody assigned, 1 day late)'


def test_a_finished_or_deleted_task_is_never_escalated(admin):
    with SessionLocal() as db:
        person(db, 'fictional_boss', 'manager')
        task(db, 'Finished', '', THURSDAY).status = 'done'
        task(db, 'Deleted', '', THURSDAY).deleted_at = now()
        db.commit()
    assert run(dt.date(2027, 3, 12)) == ([], [])


def holiday(db, name, day, **extra):
    row = WorkHoliday(holiday_date=day.isoformat(), name=name, created_by='admin', **extra)
    db.add(row)
    db.commit()
    return row


def test_everyone_hears_once_when_a_holiday_is_marked_and_when_it_is_cancelled(admin):
    today = studio_today()
    with SessionLocal() as db:
        person(db, 'fictional_asha', 'architect')
        gone = person(db, 'fictional_gone', 'architect')
        gone.active = False
        first = holiday(db, 'Fictional Festival', today + dt.timedelta(days=1))
        assert B.holidays_changed(db, today) == 2          # the Admin and Asha, not the person who left
        db.commit()
        assert B.holidays_changed(db, today) == 0
        holiday(db, 'Fictional Day A', today + dt.timedelta(days=20))
        holiday(db, 'Fictional Day B', today + dt.timedelta(days=30), half_day=True)
        assert B.holidays_changed(db, today) == 2          # two holidays, one notice each
        db.commit()
        asha = [n for n in notices(db, 'holiday:') if n[0] == 'fictional_asha']
        assert [t for _, t, _ in asha] == ['A holiday was marked', 'New holidays were marked']
        assert 'Fictional Day A' in asha[1][2] and '(half day)' in asha[1][2]
        first.retired_at = now()
        db.commit()
        assert B.holidays_changed(db, today) == 2
        db.commit()
        assert B.holidays_changed(db, today) == 0
        assert 'working day again' in notices(db, 'holiday_off')[0][2]


def test_a_state_holiday_reaches_only_people_who_work_there(admin):
    today = studio_today()
    with SessionLocal() as db:
        there = person(db, 'fictional_there', 'architect')
        person(db, 'fictional_elsewhere', 'architect')
        db.add(PersonJob(user_id=there.id, effective_from='2020-01-01', work_state='KA'))
        holiday(db, 'Fictional State Day', today + dt.timedelta(days=3), state='KA')
        assert B.holidays_changed(db, today) == 1
        db.commit()
        assert [who for who, _, _ in notices(db, 'holiday:')] == ['fictional_there']


def test_the_evening_reminder_is_skipped_when_it_was_marked_that_day(admin):
    today = studio_today()
    with SessionLocal() as db:
        row = holiday(db, 'Fictional Festival', today + dt.timedelta(days=1))
        assert B.holiday_tomorrow(db, today) == 0
        row.created_at = now() - dt.timedelta(days=3)
        db.commit()
        assert B.holiday_tomorrow(db, today) == 1
        db.commit()
        assert B.holiday_tomorrow(db, today) == 0


def test_a_normal_notice_can_go_to_phones_and_still_waits_for_quiet_hours(admin):
    from studioos import notifications
    late = dt.datetime(2027, 3, 4, 17, 0, tzinfo=dt.timezone.utc)      # 10:30 pm in India
    with SessionLocal() as db:
        u = person(db, 'fictional_quiet', 'architect')
        notifications.send(db, [u.id], kind='a', urgency='normal', title='Plain notice', at=late, push_ready=True)
        notifications.send(db, [u.id], kind='b', urgency='normal', title='Holiday notice', at=late, push_ready=True, phone=True)
        plain, phone = db.scalars(select(NotificationEvent).where(NotificationEvent.recipient_id == u.id).order_by(NotificationEvent.id)).all()
        assert (plain.channel, phone.channel, phone.held) == ('inbox', 'push', True)
