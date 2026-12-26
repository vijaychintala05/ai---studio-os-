"""Projects fixes, round 6: Home and the daily summaries read in plain words, closed projects are left out of project
health, and a deleted earlier task no longer holds up the tasks that depended on it. Fictional data only."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from studioos import home_routes, rhythm
from studioos import rhythm_core as c
from studioos import rhythm_summaries as summaries
from studioos import universal_engine as u
from studioos import work_rules_core as wc
from studioos.db import Project, SessionLocal, Task, User
from tests.conftest import approved_form, write
from tests.test_v017_work_rules_app import save as save_work

TODAY = dt.date(2026, 11, 20)


def _me(admin):
    user = admin.get('/api/auth/me').json()['user']
    return user['display_name'] or user['username']


def _setup(admin, name='Fictional Round Six Villa'):
    today = u._today()
    p = approved_form(admin, 'post', '/api/projects', {'name': name}).json()
    late = (today - dt.timedelta(days=3)).isoformat()
    a = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional slab pour', 'due_date': late}).json()
    b = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional plaster', 'due_date': today.isoformat()}).json()
    save_work(admin, 'work_link', {'predecessor_id': a['id'], 'successor_id': b['id'], 'kind': 'hard'})
    who = _me(admin)
    with SessionLocal() as db:
        for t in db.scalars(select(Task).where(Task.project_id == p['id'])):
            t.assignee = who
        db.commit()
    return p, a, b, today


def _widgets(role, today):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == 'admin'))
        db.expunge(user)
        user.role = role
        built = home_routes.build(db, user, today)
    return built


# ---------------------------------------------------------------- the summary lines (pure)

def test_summary_lines_name_tasks_and_days_not_numbers():
    item = {'task_id': 7, 'title': 'Fictional tiling', 'project': 'Fictional Villa', 'reason': 'due_today', 'due': '2026-11-20',
            'blocked_by': [8], 'blocked_by_titles': ['Fictional screed']}
    line = c.item_line(item)
    assert line == 'Fictional tiling (Fictional Villa) due 20 Nov 2026 waiting for "Fictional screed"'
    assert '#' not in line
    snag = {'task_id': None, 'snag_id': 9, 'title': 'Fictional crack', 'project': '', 'reason': 'snag', 'due': '', 'blocked_by': []}
    assert c.item_line(snag) == 'Snag: Fictional crack'
    assert c.item_line({**item, 'blocked_by_titles': []}) .endswith('waiting for 1 earlier task')


def test_morning_text_and_heading_use_readable_days():
    items = [{'task_id': 1, 'title': 'Fictional pour', 'reason': 'due_today', 'due': '2026-11-20', 'blocked_by': [2],
              'blocked_by_titles': ['Fictional shuttering']}]
    text = c.morning_text('Asha', items, TODAY)
    assert 'Asha, your tasks for 20 Nov 2026:' in text and '- Fictional pour: due today (waiting for "Fictional shuttering")' in text
    assert '2026-11-20' not in text and '#' not in text
    assert c.morning_text('Asha', [], TODAY).endswith('(20 Nov 2026).')
    summary = c.render_summary('Good morning Asha.', TODAY, c.MORNING_HEADINGS, {})
    assert summary.startswith('Good morning Asha. (20 Nov 2026)')


def test_owner_text_counts_and_names_what_holds_it_up():
    health = {'status': 'delayed', 'open': 1, 'overdue': 1,
              'blocking': {'task_id': 4, 'title': 'Fictional slab', 'reason': 'overdue since 17 Nov 2026'}}
    text = c.owner_text('Fictional Villa', health, TODAY)
    assert text == ('Fictional Villa on 20 Nov 2026: Delayed. 1 open task, 1 overdue. '
                    'Holding it up: "Fictional slab" (overdue since 17 Nov 2026).')


def test_at_risk_reason_names_the_earlier_task():
    tasks = [{'id': 1, 'title': 'Fictional frame', 'due': '2026-11-25', 'status': 'open'},
             {'id': 2, 'title': 'Fictional glazing', 'due': '2026-11-21', 'status': 'open'}]
    links = [{'predecessor_id': 1, 'successor_id': 2, 'kind': 'hard'}]
    health = c.project_health(tasks, links, TODAY)
    assert health['status'] == 'at_risk'
    assert health['blocking']['reason'] == 'due 21 Nov 2026 but waiting for "Fictional frame"'


def test_deleted_earlier_task_holds_nothing_up():
    links = [{'predecessor_id': 1, 'successor_id': 2, 'kind': 'hard'}]
    assert wc.blocking_open_predecessors(2, links, {1: 'deleted', 2: 'open'}) == []
    wc.check_can_close(2, links, {1: 'deleted', 2: 'open'})                     # no refusal
    assert wc.check_can_start(2, '2026-11-01', links, {1: '2026-11-30'}, {1: 'deleted'}) == 0
    assert c.open_blockers(2, links, {1: 'deleted'}) == []
    try:
        wc.check_can_close(2, links, {1: 'open', 2: 'open'}, {1: 'Fictional frame'})
    except ValueError as e:
        assert str(e) == 'This task cannot be closed while earlier tasks it depends on are still open: "Fictional frame"'
    else:
        raise AssertionError('an open earlier task must still hold the task')
    try:
        wc.check_can_start(2, '2026-11-01', links, {1: '2026-11-30'}, {1: 'open'})
    except ValueError as e:
        assert '(30 Nov 2026)' in str(e) and 'by 30 days.' in str(e)
    else:
        raise AssertionError('a start before the earlier task is due must be refused')


# ---------------------------------------------------------------- through the app

def test_task_can_close_once_its_earlier_task_is_deleted(admin):
    p, a, b, today = _setup(admin)
    blocked = write(admin, 'patch', f"/api/tasks/{b['id']}/complete")
    assert blocked.status_code in (400, 409, 422), blocked.text
    assert 'Fictional slab pour' in blocked.text and '#' not in str(blocked.json().get('detail', ''))
    save_work(admin, 'work_task_delete', {'task_id': a['id'], 'reason': 'entered by mistake'})
    mine = admin.get('/api/rhythm/mine').json()['items']
    assert [i for i in mine if i['task_id'] == b['id']][0]['blocked_by'] == []
    done = write(admin, 'patch', f"/api/tasks/{b['id']}/complete")
    assert done.status_code == 200, done.text
    saved = write(admin, 'post', f"/api/tickets/{done.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'fictional test'})
    assert saved.status_code == 200, saved.text
    with SessionLocal() as db:
        assert db.get(Task, b['id']).status == 'done'


def test_morning_list_names_the_task_it_waits_for(admin):
    p, a, b, today = _setup(admin)
    mine = admin.get('/api/rhythm/mine').json()['items']
    plaster = [i for i in mine if i['task_id'] == b['id']][0]
    assert plaster['blocked_by'] == [a['id']] and plaster['blocked_by_titles'] == ['Fictional slab pour']


def test_closed_project_has_no_health(admin):
    p, a, b, today = _setup(admin, 'Fictional Handed Over House')
    assert any(h['project_id'] == p['id'] for h in admin.get('/api/rhythm/projects').json()['projects'])
    with SessionLocal() as db:
        db.get(Project, p['id']).stage = 'Handover and closure'
        db.commit()
    assert not any(h['project_id'] == p['id'] for h in admin.get('/api/rhythm/projects').json()['projects'])
    with SessionLocal() as db:
        assert not any(h['project_id'] == p['id'] for h in rhythm.project_healths(db, today))


def test_home_widgets_read_in_words(admin):
    p, a, b, today = _setup(admin)
    built = _widgets('manager', today)
    risky = built['projects_at_risk']()['rows']
    assert risky and risky[0]['label'].startswith('Fictional Round Six Villa: Delayed, Fictional slab pour overdue since ')
    overdue = built['tasks_overdue']()['rows'][0]['label']
    assert overdue.startswith('Fictional slab pour (Fictional Round Six Villa) was due ') and '#' not in overdue
    assert str((today - dt.timedelta(days=3)).isoformat()) not in overdue
    admin_rows = _widgets('admin', today)['project_health']()['rows']
    assert any(r['label'] == 'Fictional Round Six Villa: Delayed' for r in admin_rows)
    with SessionLocal() as db:                                  # the architect's own list, as the admin sees all projects
        todos = rhythm.person_todos(db, db.scalar(select(User).where(User.role == 'admin')), today)
    original = rhythm.person_todos
    rhythm.person_todos = lambda db, user, day: todos
    try:
        arch = _widgets('architect', today)
        labels = [r['label'] for r in arch['my_tasks']()['rows']]
    finally:
        rhythm.person_todos = original
    assert 'Fictional slab pour: overdue' in labels and 'Fictional plaster: due today' in labels
    assert all('#' not in l for l in labels)


def test_home_week_list_uses_readable_days(admin):
    p, a, b, today = _setup(admin)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == 'admin'))
        db.expunge(user)
        user.role = 'architect'
        import studioos.home_routes as hr
        allowed_before = hr.visible_project_ids
        hr.visible_project_ids = lambda db, user: None
        try:
            week = [r['label'] for r in hr.build(db, user, today)['tasks_week']()['rows']]
        finally:
            hr.visible_project_ids = allowed_before
    assert any(l.startswith('Fictional plaster due ') for l in week)
    assert all(today.isoformat() not in l for l in week)


def test_home_snag_in_my_tasks_never_reads_none(admin):
    todos = [{'task_id': None, 'snag_id': 3, 'title': 'Fictional leak', 'project': '', 'reason': 'snag', 'due': '',
              'blocked_by': [], 'severity': 'low'}]
    original = rhythm.person_todos
    rhythm.person_todos = lambda db, user, today: todos
    try:
        rows = _widgets('architect', u._today())['my_tasks']()['rows']
    finally:
        rhythm.person_todos = original
    assert [r['label'] for r in rows] == ['Snag: Fictional leak: open snag']


def test_evening_tomorrow_skips_deleted_projects_and_names_the_project(admin):
    today = u._today()
    tomorrow = (today + dt.timedelta(days=1)).isoformat()
    who = _me(admin)
    keep = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Kept Studio'}).json()
    gone = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Removed Studio'}).json()
    for p, title in ((keep, 'Fictional kept task'), (gone, 'Fictional removed task')):
        approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': title, 'due_date': tomorrow})
    with SessionLocal() as db:
        for t in db.scalars(select(Task).where(Task.project_id.in_([keep['id'], gone['id']]))):
            t.assignee = who
        db.get(Project, gone['id']).deleted_at = dt.datetime.now(dt.timezone.utc)
        db.commit()
        user = db.scalar(select(User).where(User.role == 'admin'))
        lines = summaries.evening_sections(db, user, today, [], [])["Tomorrow's Priorities"]
    assert 'Fictional kept task (Fictional Kept Studio)' in lines
    assert not any('Fictional removed task' in l for l in lines)
