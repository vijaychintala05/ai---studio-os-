"""Project schedules through the real screens' addresses and the real approval path. Fictional data only.
2030-06-03 is a Monday and Sunday is the studio's day off."""
import base64
import csv
import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text

from studioos import schedule_rules, time_rules
from studioos.db import Base, Project, SessionLocal, Task, TicketRecordEvent, User
from studioos.main import app
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.security import hash_password
from studioos.work_models import ProjectStage, TaskLink, TaskStructure
from tests.conftest import approved_form, write
from tests.test_client_portal_foundation import _host, _setup, _sign_in, portal_client, portal_env  # noqa: F401
from tests.test_v017_work_rules_app import propose, save

PASSWORD = 'a-long-fictional-passphrase'


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    import datetime as dt
    for module in (schedule_rules, time_rules):
        monkeypatch.setattr(module, 'studio_today', lambda *a, **k: dt.date(2030, 6, 3))


def plan(admin, *tasks, name='Fictional Lake House', **project):
    p = approved_form(admin, 'post', '/api/projects', {'name': name, 'budget': '100000', **project}).json()
    ids = [approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': t, 'start_date': s, 'due_date': d, **more}).json()['id']
           for t, s, d, more in ((*x, {}) if len(x) == 3 else x for x in tasks)]
    return p['id'], ids


def join(admin, a, b, **more):
    save(admin, 'work_link', {'predecessor_id': a, 'successor_id': b, 'kind': 'hard', **more})


def three(admin, **project):
    pid, ids = plan(admin, ('Fictional tiling', '2030-06-03', '2030-06-07'), ('Fictional joinery', '2030-06-07', '2030-06-11'),
                    ('Fictional painting', '2030-06-11', '2030-06-14'), **project)
    join(admin, ids[0], ids[1])
    join(admin, ids[1], ids[2])
    return pid, ids


def preview(client, pid, changes, **more):
    return write(client, 'post', f'/api/work/projects/{pid}/reschedule/preview',
                 {'changes': [{'id': i, 'start': s, 'due': d} for i, (s, d) in changes.items()], **more})


def dates(ids):
    with SessionLocal() as db:
        return [(db.get(Task, i).start_date, db.get(Task, i).due_date) for i in ids]


def person(username, role, projects=()):
    from studioos.db import ProjectMember
    with SessionLocal() as db:
        u = User(username=username, display_name=username.title() + ' Fictional', role=role, password_hash=hash_password(PASSWORD), active=True)
        db.add(u)
        db.flush()
        for pid in projects:
            db.add(ProjectMember(project_id=pid, user_id=u.id, added_by='admin'))
        db.commit()
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c


# ------------------------------------------------------------------ a delay reaches the linked tasks

def test_a_project_is_no_longer_on_track_when_a_delay_breaks_a_linked_date(admin):
    pid, (a, b, _) = three(admin)
    health = lambda: admin.get(f'/api/projects/{pid}/page').json()['health']
    assert health()['status'] == 'on_track'
    r = write(admin, 'patch', f'/api/tasks/{a}', {'due_date': '2030-06-20'})
    item = next(t for t in admin.get('/api/tickets').json() if t['id'] == r.json()['ticket_id'])['items'][0]
    assert any('Fictional joinery' in f and 'cannot start before 20 Jun 2030' in f for f in item['flags'])       # said before approving
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': []}).status_code == 200
    assert health()['status'] == 'at_risk'
    assert 'Fictional tiling' in str(health()['blocking'])


def test_work_planned_after_the_projects_finish_date_is_at_risk(admin):
    pid, _ = three(admin)
    with SessionLocal() as db:
        db.get(Project, pid).end_date = '2030-06-12'
        db.commit()
    health = admin.get(f'/api/projects/{pid}/page').json()['health']
    assert health['status'] == 'at_risk' and 'finish date' in str(health['blocking'])


def test_moving_a_task_moves_everything_linked_to_it_in_one_approval(admin):
    pid, ids = three(admin)
    before = dates(ids)
    r = preview(admin, pid, {ids[0]: ('2030-06-03', '2030-06-14')})
    assert r.status_code == 200, r.text
    shown = r.json()
    assert [m['id'] for m in shown['moves']] == ids and shown['can_approve'] is True
    assert (shown['finish_before'], shown['finish_after']) == ('2030-06-14', '2030-06-21')
    assert dates(ids) == before                                                       # a preview writes nothing
    data = {'project_id': pid, 'moves': shown['moves'], 'keep_gaps': False, 'reason': 'Fictional tiles arrived late'}
    p = propose(admin, 'work_reschedule', data)
    assert p.status_code == 200, p.text
    assert dates(ids) == before                                                       # nor does a draft
    item = next(t for t in admin.get('/api/tickets').json() if t['id'] == p.json()['ticket_id'])['items'][0]
    assert item['title'] == 'Move linked tasks'
    assert 'Fictional painting: 11 Jun 2030 to 14 Jun 2030 → 18 Jun 2030 to 21 Jun 2030' in item['display_values']['moves']
    assert write(admin, 'post', f"/api/tickets/{p.json()['ticket_id']}/approve-and-save", {'confirmed': []}).status_code == 200
    assert dates(ids) == [('2030-06-03', '2030-06-14'), ('2030-06-14', '2030-06-18'), ('2030-06-18', '2030-06-21')]
    with SessionLocal() as db:
        assert len(db.scalars(select(TicketRecordEvent).where(TicketRecordEvent.ticket_id == p.json()['ticket_id'], TicketRecordEvent.entity_type == 'task')).all()) == 3
        assert {db.get(TaskStructure, i).start_date for i in ids} == {'2030-06-03', '2030-06-14', '2030-06-18'}


def test_a_move_is_refused_when_the_plan_changed_after_it_was_previewed(admin):
    pid, ids = three(admin)
    moves = preview(admin, pid, {ids[0]: ('2030-06-03', '2030-06-14')}).json()['moves']
    ticket = propose(admin, 'work_reschedule', {'project_id': pid, 'moves': moves, 'keep_gaps': False}).json()['ticket_id']
    with SessionLocal() as db:
        db.get(Task, ids[2]).due_date = '2030-06-15'
        db.commit()
    r = write(admin, 'post', f"/api/tickets/{ticket}/approve-and-save", {'confirmed': []})
    assert r.status_code >= 400 and dates(ids)[0] == ('2030-06-03', '2030-06-07')
    assert 'preview the move again' in r.text


def test_a_move_cannot_be_forged(admin):
    pid, ids = three(admin)
    other, (elsewhere,) = plan(admin, ('Fictional elsewhere', '2030-06-03', '2030-06-04'), name='Fictional Barn')
    moves = preview(admin, pid, {ids[0]: ('2030-06-03', '2030-06-14')}).json()['moves']
    data = {'project_id': pid, 'keep_gaps': False}
    assert propose(admin, 'work_reschedule', {**data, 'moves': moves[:1]}).status_code == 400           # a hidden knock-on
    bad = [dict(m) for m in moves]
    bad[2]['due'] = '2030-07-30'
    assert propose(admin, 'work_reschedule', {**data, 'moves': bad}).status_code == 400
    foreign = {**moves[0], 'id': elsewhere}
    assert propose(admin, 'work_reschedule', {**data, 'moves': [foreign]}).status_code == 400
    assert preview(admin, pid, {elsewhere: ('2030-06-05', '2030-06-06')}).status_code == 400


def test_a_date_that_breaks_the_tasks_own_link_is_refused(admin):
    pid, ids = three(admin)
    r = preview(admin, pid, {ids[1]: ('2030-06-04', '2030-06-05')})
    assert r.status_code == 400 and 'cannot start before 7 Jun 2030' in r.text


def test_link_types_and_wait_days_are_saved_shown_and_checked(admin):
    pid, (a, b) = plan(admin, ('Fictional pour', '2030-06-03', '2030-06-05'), ('Fictional cure', '2030-06-10', '2030-06-12'))
    assert propose(admin, 'work_link', {'predecessor_id': a, 'successor_id': b, 'kind': 'hard', 'link_type': 'sideways'}).status_code == 400
    assert propose(admin, 'work_link', {'predecessor_id': a, 'successor_id': b, 'kind': 'hard', 'lag_days': 1000}).status_code == 400
    join(admin, a, b, link_type='finish_to_start', lag_days=3)
    got = admin.get(f'/api/work/projects/{pid}/schedule').json()
    assert [(l['link_type'], l['lag_days']) for l in got['links']] == [('finish_to_start', 3)] and got['broken'] == []
    moves = preview(admin, pid, {a: ('2030-06-03', '2030-06-08')}).json()['moves']
    assert moves[1]['start'] == '2030-06-12'                                                   # Saturday and three working days


def test_a_start_to_start_link_lets_the_second_task_close_once_the_first_has_begun(admin):
    pid, (a, b) = plan(admin, ('Fictional wiring', '', '2030-06-10'), ('Fictional plaster', '', '2030-06-10'))
    join(admin, a, b, link_type='start_to_start')
    assert write(admin, 'patch', f'/api/tasks/{b}/complete').status_code == 400
    with SessionLocal() as db:
        db.get(Task, a).status = 'in_progress'
        db.commit()
    assert write(admin, 'patch', f'/api/tasks/{b}/complete').status_code == 200


# ------------------------------------------------------------------ who may do what

def test_who_may_see_move_and_plan(admin):
    pid, ids = three(admin)
    architect, stranger, site = person('mira', 'architect', [pid]), person('nobo', 'architect'), person('site', 'site_engineer', [pid])
    assert stranger.get(f'/api/work/projects/{pid}/schedule').status_code == 404
    assert preview(stranger, pid, {ids[0]: ('2030-06-03', '2030-06-14')}).status_code == 404
    got = site.get(f'/api/work/projects/{pid}/schedule')
    assert got.status_code == 200 and got.json()['can']['move'] is False and got.json()['can']['hours'] is False
    assert preview(site, pid, {ids[0]: ('2030-06-03', '2030-06-14')}).status_code == 403
    moves = preview(architect, pid, {ids[0]: ('2030-06-03', '2030-06-14')}).json()
    assert moves['can_approve'] is False
    data = {'project_id': pid, 'moves': moves['moves'], 'keep_gaps': False}
    drafted = propose(architect, 'work_reschedule', data)
    assert drafted.status_code == 200
    assert write(architect, 'post', f"/api/tickets/{drafted.json()['ticket_id']}/approve-and-save", {'confirmed': []}).status_code in (403, 404)
    assert propose(stranger, 'work_reschedule', data).status_code == 404 and propose(site, 'work_reschedule', data).status_code == 403
    assert propose(architect, 'work_client_schedule', {'project_id': pid, 'shown': True}).status_code == 403
    for url in (f'/api/work/projects/{pid}/performance', '/api/work/workload'):
        assert architect.get(url).status_code == 403 and admin.get(url).status_code == 200


# ------------------------------------------------------------------ the plan

def test_the_plan_shows_the_critical_path_baselines_and_the_expected_finish(admin):
    pid, ids = three(admin)
    save(admin, 'work_baseline', {'project_id': pid, 'label': 'First plan'})
    moves = preview(admin, pid, {ids[1]: ('2030-06-10', '2030-06-13')}).json()['moves']
    save(admin, 'work_reschedule', {'project_id': pid, 'moves': moves, 'keep_gaps': False})
    save(admin, 'work_baseline', {'project_id': pid, 'label': 'Second plan'})
    got = admin.get(f'/api/work/projects/{pid}/schedule').json()
    assert [b['label'] for b in got['baselines']] == ['Second plan', 'First plan']
    assert all(t['slip'] == {'start': 0, 'due': 0} for t in got['tasks'])
    first = admin.get(f"/api/work/projects/{pid}/schedule?baseline_id={got['baselines'][1]['id']}").json()
    by = {t['id']: t for t in first['tasks']}
    assert by[ids[1]]['slip'] == {'start': 3, 'due': 2} and by[ids[0]]['slip'] == {'start': 0, 'due': 0}
    assert by[ids[1]]['critical'] and by[ids[2]]['critical'] and by[ids[0]]['spare'] == 2
    assert first['finish']['planned'] == first['finish']['expected'] == by[ids[2]]['due']
    assert first['finish']['baseline'] == '2030-06-14'
    assert admin.get(f'/api/work/projects/{pid}/schedule?baseline_id=99999').status_code == 400


def test_planned_against_actual_hours_and_the_value_of_work(admin):
    pid, ids = plan(admin, ('Fictional one', '2030-06-01', '2030-06-03', {'estimated_minutes': 600}), ('Fictional two', '2030-06-10', '2030-06-11', {'estimated_minutes': 600}))
    from studioos.time_models import TimeEntry
    with SessionLocal() as db:
        me = db.scalar(select(User).where(User.username == 'admin'))
        db.get(Task, ids[0]).progress = 50
        common = dict(user_id=me.id, task_id=ids[0], work_date='2030-06-03')
        db.info['studioos_actor'] = 'test'
        db.add(TimeEntry(**common, minutes=700, status='approved'))
        db.add(TimeEntry(**common, minutes=30, status='submitted'))
        db.commit()
    got = admin.get(f'/api/work/projects/{pid}/performance').json()
    line = got['tasks'][0]
    assert (line['planned_minutes'], line['actual_minutes'], line['waiting_minutes'], line['over_minutes']) == (600, 700, 30, 100)
    assert got['shares'] == {'planned_bps': 5000, 'done_bps': 2500, 'basis': 'hours'}
    assert got['value']['budget_paise'] == 100000_00 and got['value']['schedule_per_100'] == 50
    assert got['value']['earned_paise'] == 25000_00


# ------------------------------------------------------------------ who is busy

def test_the_weekly_workload_adds_up_over_projects(admin):
    c = person('mira', 'architect')
    c.close()
    a, _ = plan(admin, ('Fictional one', '2030-06-03', '2030-06-08', {'estimated_minutes': 1200, 'assignee': 'mira'}))
    b, _ = plan(admin, ('Fictional two', '2030-06-10', '2030-06-12', {'estimated_minutes': 600, 'assignee': 'Mira Fictional'}),
                ('Fictional loose', '2030-06-10', '2030-06-12'), name='Fictional Barn')
    got = admin.get('/api/work/workload?weeks=2').json()
    mira = next(p for p in got['people'] if p['name'] == 'Mira Fictional')
    assert got['weeks'] == ['2030-06-03', '2030-06-10'] and [w['planned'] for w in mira['weeks']] == [1200, 600]
    assert mira['weeks'][0]['capacity'] == 6 * mira['daily_minutes'] and mira['open_tasks'] == 2
    assert {t['project'] for t in got['tasks'].values()} == {'Fictional Lake House', 'Fictional Barn'}
    assert [t['title'] for t in got['unassigned']] == ['Fictional loose']


# ------------------------------------------------------------------ bringing tasks in

def read(client, pid, name, content):
    data = content if isinstance(content, bytes) else content.encode()
    return write(client, 'post', f'/api/work/projects/{pid}/import/preview', {'filename': name, 'file_b64': base64.b64encode(data).decode()})


def bring_in(admin, pid, name, content):
    r = read(admin, pid, name, content)
    assert r.status_code == 200, r.text
    rows = [{k: v for k, v in row.items() if k not in ('notes', 'exists')} for row in r.json()['rows']]
    save(admin, 'work_import', {'project_id': pid, 'source': name, 'rows': rows})
    return r.json()


CSV = '''ID,Task Name,Owner,Milestone,Start Date,Due Date,Estimated Hours,% Completed,Predecessors
1,Fictional demolition,mira,Shell,03/06/2030,05/06/2030,16,100,
2,Fictional masonry,Somebody Else,Shell,05/06/2030,14/06/2030,40h,25,1FS+2 days
3,Fictional paint,,Finishes,15/06/2030,20/06/2030,8:30,0,"2SS; Fictional demolition; 9"
'''


def test_a_spreadsheet_becomes_tasks_stages_and_links_after_approval(admin):
    person('mira', 'manager').close()
    pid, _ = plan(admin)
    r = read(admin, pid, 'plan.csv', CSV).json()
    assert [(x['start'], x['due'], x['minutes'], x['progress']) for x in r['rows']] == [
        ('2030-06-03', '2030-06-05', 960, 100), ('2030-06-05', '2030-06-14', 2400, 25), ('2030-06-15', '2030-06-20', 510, 0)]
    assert r['rows'][0]['assignee'] == 'Mira Fictional' and r['rows'][1]['assignee'] == ''
    assert 'does not match anyone' in r['rows'][1]['notes'][0] and '"9" is not in this file' in r['rows'][2]['notes'][0]
    with SessionLocal() as db:
        assert db.scalars(select(Task).where(Task.project_id == pid)).all() == []                  # reading writes nothing
    bring_in(admin, pid, 'plan.csv', CSV)
    with SessionLocal() as db:
        tasks = db.scalars(select(Task).where(Task.project_id == pid).order_by(Task.id)).all()
        assert [(t.title, t.status, t.progress) for t in tasks] == [('Fictional demolition', 'done', 100), ('Fictional masonry', 'in_progress', 25), ('Fictional paint', 'open', 0)]
        assert [(s.name, s.client_visible) for s in db.scalars(select(ProjectStage).order_by(ProjectStage.id))] == [('Shell', False), ('Finishes', False)]
        links = {(l.predecessor_id, l.successor_id): (l.link_type, l.lag_days) for l in db.scalars(select(TaskLink))}
        a, b, c = (t.id for t in tasks)
        assert links == {(a, b): ('finish_to_start', 2), (b, c): ('start_to_start', 0), (a, c): ('finish_to_start', 0)}
    assert all(x['exists'] for x in read(admin, pid, 'plan.csv', CSV).json()['rows'])


def test_the_plan_goes_out_to_a_spreadsheet_and_comes_back_the_same(admin):
    pid, ids = three(admin)
    join(admin, ids[0], ids[2], link_type='finish_to_finish', lag_days=2)
    r = admin.get(f'/api/work/projects/{pid}/schedule.csv')
    assert r.status_code == 200 and list(csv.reader(io.StringIO(r.text.lstrip('\ufeff'))))[0][1] == 'Task title'
    other, _ = plan(admin, name='Fictional Copy')
    bring_in(admin, other, 'schedule.csv', r.content)
    strip = lambda got: ([(t['title'], t['start'], t['due']) for t in got['tasks']],
                         sorted((got['tasks'].index(next(t for t in got['tasks'] if t['id'] == l['predecessor_id'])), l['link_type'], l['lag_days']) for l in got['links']))
    assert strip(admin.get(f'/api/work/projects/{pid}/schedule').json()) == strip(admin.get(f'/api/work/projects/{other}/schedule').json())


PROJECT_XML = '''<?xml version="1.0"?><Project xmlns="http://schemas.microsoft.com/project"><Tasks>
<Task><UID>0</UID><Name>Fictional house</Name><OutlineLevel>0</OutlineLevel><Summary>1</Summary></Task>
<Task><UID>1</UID><Name>Shell</Name><OutlineLevel>1</OutlineLevel><Summary>1</Summary></Task>
<Task><UID>2</UID><Name>Fictional walls</Name><OutlineLevel>2</OutlineLevel><Summary>0</Summary><Start>2030-06-03T08:00:00</Start><Finish>2030-06-05T17:00:00</Finish><Work>PT24H0M0S</Work><PercentComplete>10</PercentComplete></Task>
<Task><UID>3</UID><Name>Fictional roof</Name><OutlineLevel>2</OutlineLevel><Summary>0</Summary><Start>2030-06-07T08:00:00</Start><Finish>2030-06-08T17:00:00</Finish>
<PredecessorLink><PredecessorUID>2</PredecessorUID><Type>1</Type><LinkLag>9600</LinkLag></PredecessorLink></Task></Tasks>
<Resources><Resource><UID>5</UID><Name>mira</Name></Resource></Resources><Assignments><Assignment><TaskUID>3</TaskUID><ResourceUID>5</ResourceUID></Assignment></Assignments></Project>'''


def test_a_microsoft_project_file_is_read(admin):
    person('mira', 'manager').close()
    pid, _ = plan(admin)
    rows = read(admin, pid, 'plan.xml', PROJECT_XML).json()['rows']
    assert [(r['title'], r['stage'], r['start'], r['minutes']) for r in rows] == [('Fictional walls', 'Shell', '2030-06-03', 1440), ('Fictional roof', 'Shell', '2030-06-07', 0)]
    assert rows[1]['after'] == [{'row': 1, 'link_type': 'finish_to_start', 'lag_days': 2}] and rows[1]['assignee'] == 'Mira Fictional'


@pytest.mark.parametrize('name,content,words', [
    ('plan.mpp', b'x', 'Save As'), ('plan.pdf', b'x', 'Choose an Excel'), ('plan.xlsx', b'not a zip', 'save it again'),
    ('plan.csv', 'just,some\n1,2\n', 'column names'), ('plan.csv', 'Task name,Due date\n', 'no tasks'),
    ('plan.xml', '<!DOCTYPE x [<!ENTITY a "b">]><Project/>'.encode('utf-16'), 'not one Microsoft Project saves'),
    ('plan.xml', '<!DOCTYPE x [<!ENTITY a "b">]><Project/>', 'not one Microsoft Project saves'), ('plan.xml', '<Project', 'could not be read'),
])
def test_a_file_that_cannot_be_read_says_what_to_do(admin, name, content, words):
    pid, _ = plan(admin)
    r = read(admin, pid, name, content)
    assert r.status_code == 400 and words in r.text


def test_bad_rows_are_refused_and_nothing_is_half_saved(admin):
    pid, _ = plan(admin)
    row = {'row': 1, 'title': 'Fictional a', 'start': '', 'due': '', 'after': []}
    two, last = {'row': 2, 'title': 'Fictional b', 'after': [{'row': 1}]}, {'row': 3, 'title': 'Fictional c', 'after': [{'row': 2}]}
    for rows, words in (([{**row, 'after': [{'row': 3}]}, two, last], 'loop'), ([{**row, 'due': '2030-02-31'}], 'real date'), ([{**row, 'assignee': 'Ghost'}], 'not on this project'),
                        ([row, row], 'again'), ([], 'Choose 1 to'), ([{**row, 'progress': 400}], 'progress'), ([{**row, 'parent': 7}], 'parent')):
        r = propose(admin, 'work_import', {'project_id': pid, 'source': 'x.csv', 'rows': rows})
        assert r.status_code == 400 and words in r.text, r.text


# ------------------------------------------------------------------ milestones that follow a stage

def test_a_milestone_that_follows_a_stage_shows_its_real_progress(admin):
    pid, ids = three(admin)
    save(admin, 'work_stage', {'project_id': pid, 'name': 'Finishes', 'client_visible': False})
    stage = admin.get(f'/api/work/projects/{pid}/structure').json()['stages'][0]['id']
    for i in ids[1:]:
        save(admin, 'work_task_structure', {'task_id': i, 'stage_id': stage, 'parent_task_id': None, 'client_visible': False})
    with SessionLocal() as db:
        db.get(Task, ids[1]).progress = 40
        db.commit()
    r = write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Fictional handover', 'target_date': '2030-06-12', 'stage_id': stage})
    assert r.status_code == 200, r.text
    m = r.json()['milestone']
    assert (m['stage_name'], m['progress_pct'], m['status'], m['expected_finish'], m['days_late']) == ('Finishes', 20, 'in_progress', '2030-06-14', 2)
    off = write(admin, 'patch', f"/api/work-mgmt/milestones/{m['id']}", {'stage_id': 0}).json()['milestone']
    assert off['stage_name'] == '' and off['progress_pct'] == 0
    assert write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Fictional x', 'stage_id': 9999}).status_code == 422


# ------------------------------------------------------------------ the client's schedule

def test_the_client_sees_only_what_was_marked_and_only_once_it_is_switched_on(admin, portal_client):  # noqa: F811
    pid, _ = _setup(admin)
    with SessionLocal() as db:
        stage = ProjectStage(project_id=pid, name='Finishes', client_visible=True)
        secret = ProjectStage(project_id=pid, name='Inside costing', client_visible=False)
        db.add_all([stage, secret])
        db.flush()
        for title, s, visible in (('Paint walls', stage, True), ('Hidden snag', stage, False), ('Hidden costing', secret, False)):
            t = Task(project_id=pid, title=title, assignee='mira', start_date='2030-06-03', due_date='2030-06-07', status='open')
            db.add(t)
            db.flush()
            db.add(TaskStructure(task_id=t.id, stage_id=s.id, client_visible=visible))
        db.commit()
    assert portal_client.get('/portal-api/schedule', headers=_host('villa-one')).status_code == 401
    assert _sign_in(portal_client, 'villa-one').status_code == 200
    see = lambda: portal_client.get('/portal-api/schedule', headers=_host('villa-one'))
    assert see().json() == {'shown': False, 'stages': []}
    save(admin, 'work_client_schedule', {'project_id': pid, 'shown': True})
    assert see().json() == {'shown': True, 'stages': [{'name': 'Finishes', 'start': '2030-06-03', 'due': '2030-06-07', 'state': 'planned', 'items': [
        {'title': 'Paint walls', 'start': '2030-06-03', 'due': '2030-06-07', 'state': 'planned'}]}]}
    assert 'mira' not in see().text and 'Hidden' not in see().text
    save(admin, 'work_client_schedule', {'project_id': pid, 'shown': False})
    assert see().json()['shown'] is False


# ------------------------------------------------------------------ the database change (v114)

def test_v114_upgraded_schema_matches_a_fresh_one(tmp_path):
    fresh, old = create_engine(f'sqlite:///{tmp_path / "fresh.db"}'), create_engine(f'sqlite:///{tmp_path / "old.db"}')
    try:
        Base.metadata.create_all(fresh)
        Base.metadata.create_all(old)
        with old.begin() as c:                                    # the way the database was before
            c.execute(text('DROP TABLE project_schedule_settings'))
            c.execute(text('ALTER TABLE task_links DROP COLUMN lag_days'))
            c.execute(text('CREATE TABLE m2 AS SELECT * FROM project_milestones'))
            c.execute(text('DROP TABLE project_milestones'))
            c.execute(text('CREATE TABLE project_milestones (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, title VARCHAR(200) NOT NULL, phase VARCHAR(80) NOT NULL, '
                           'start_date VARCHAR(10), target_date VARCHAR(10), status VARCHAR(30) NOT NULL, progress_pct INTEGER NOT NULL, depends_on_id INTEGER, created_by INTEGER, created_at DATETIME NOT NULL)'))
            c.execute(text('DROP TABLE m2'))
            c.execute(text("INSERT INTO task_links (id, predecessor_id, successor_id, kind, link_type, created_by, retired_by, created_at) VALUES (1, 1, 2, 'hard', 'finish_to_start', 'x', '', CURRENT_TIMESTAMP)"))
        apply_migrations(old)
        with old.connect() as c:
            assert c.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 114
            assert c.scalar(text('SELECT lag_days FROM task_links')) == 0
        for table in ('task_links', 'project_milestones', 'project_schedule_settings'):
            assert {c['name'] for c in inspect(old).get_columns(table)} == {c['name'] for c in inspect(fresh).get_columns(table)}
        apply_migrations(old)                                     # a second start changes nothing
    finally:
        fresh.dispose()
        old.dispose()


def test_a_date_that_already_did_not_fit_does_not_stop_a_later_due_date(admin):
    pid, ids = three(admin)
    with SessionLocal() as db:
        db.get(Task, ids[0]).due_date = '2030-06-10'            # joinery starts on the 7th, so it no longer fits
        db.commit()
    r = preview(admin, pid, {ids[1]: ('2030-06-07', '2030-06-13')})
    assert r.status_code == 200 and [m['id'] for m in r.json()['moves']] == ids[1:]
    assert preview(admin, pid, {ids[1]: ('2030-06-05', '2030-06-13')}).status_code == 400
