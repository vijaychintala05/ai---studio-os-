from sqlalchemy import create_engine
from studioos import migrations
from tests.conftest import approved_form, write
from tests.test_v017_work_rules_app import project_with_tasks, save, propose


def test_upgrade_preserves_unbound_tasks(tmp_path, monkeypatch):
    engine = create_engine('sqlite:///' + str(tmp_path / 'old.db'))
    monkeypatch.setattr(migrations, 'before_schema_migration', lambda *_: None)
    migrations.apply_migrations(engine)
    with engine.begin() as c:
        c.exec_driver_sql('DROP TABLE tasks')
        c.exec_driver_sql("CREATE TABLE tasks (id INTEGER PRIMARY KEY, title TEXT, status TEXT, assignee TEXT, "
                          "due_date TEXT, created_at DATETIME, progress INTEGER, project_id INTEGER, "
                          "task_type TEXT, visibility TEXT, revision_no INTEGER)")
        c.exec_driver_sql('DELETE FROM schema_migrations WHERE version=104')
        c.exec_driver_sql("INSERT INTO tasks(id,title,status,assignee,due_date,created_at,progress,task_type,visibility,revision_no) VALUES(1,'Old','open','','',CURRENT_TIMESTAMP,0,'general','project',1)")
    migrations.apply_migrations(engine)
    migrations.apply_migrations(engine)
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT title,workflow_id,workflow_step,room,trade FROM tasks').one() == ('Old', None, None, None, None)


def test_task_keeps_published_version_and_project_totals(admin):
    p, _ = project_with_tasks(admin, 0)
    wf = dict(key='finish', name='Inspect finish', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin'], 'requires': ['comment']}]})
    save(admin, 'work_workflow_publish', wf)
    data = dict(project_id=p['id'], title='Check finish', workflow_key='finish', workflow_version=1, room='Kitchen', trade='Paint')
    tid = approved_form(admin, 'post', '/api/tasks', data).json()['id']
    url = f'/api/tasks/{tid}'
    assert admin.get(url).json()['automation']['step'] == 'ready'
    assert admin.get(url).json()['automation']['next'][0]['proof'] == ['comment']
    save(admin, 'work_workflow_publish', {**wf, 'name': 'New finish'})
    assert write(admin, 'post', '/api/tasks', data).status_code >= 400
    assert write(admin, 'patch', url, {'status': 'done'}).status_code >= 400
    move = dict(workflow_key='finish', target='task', target_id=tid, transition='verify', expected_revision=1)
    assert propose(admin, 'work_transition', move).status_code >= 400
    save(admin, 'work_transition', {**move, 'evidence': {'comment': 'Inspected'}})
    t = admin.get(url).json()
    assert (t['status'], t['progress'], t['automation']['version']) == ('done', 100, 1)
    assert propose(admin, 'work_transition', move).status_code >= 400
    summary = admin.get(f"/api/projects/{p['id']}/page").json()['data']['tasks']['completion']
    assert summary['rooms']['Kitchen'] == summary['trades']['Paint'] == {'done': 1, 'total': 1}


def test_postgres_task_upgrade(tmp_path, monkeypatch):
    import pytest
    pgserver = pytest.importorskip('pgserver')
    from sqlalchemy.orm import Session
    from studioos.db import Task
    engine = create_engine(pgserver.get_server(tmp_path / 'pg').get_uri())
    monkeypatch.setattr(migrations, 'before_schema_migration', lambda *_: None)
    migrations.apply_migrations(engine)
    with Session(engine) as session:
        session.add(Task(title='Fictional legacy task'))
        session.commit()
    with engine.begin() as c:
        for name in ('workflow_id', 'workflow_step', 'room', 'trade'):
            c.exec_driver_sql(f'ALTER TABLE tasks DROP COLUMN {name}')
        c.exec_driver_sql('DELETE FROM schema_migrations WHERE version=104')
    migrations.apply_migrations(engine)
    migrations.apply_migrations(engine)
    with engine.connect() as c:
        assert c.exec_driver_sql('SELECT title,workflow_id,workflow_step,room,trade FROM tasks').one() == (
            'Fictional legacy task', None, None, None, None)
    engine.dispose()


def test_project_scoping_of_export_and_tasks(admin):
    a, (first,) = project_with_tasks(admin, 1, 'Fictional North')
    b, _ = project_with_tasks(admin, 1, 'Fictional South')
    url = '/api/work-mgmt/tasks'
    query = f"?project_id={a['id']}"
    assert [t['id'] for t in admin.get(url + query).json()['tasks']] == [first['id']]
    csv = admin.get(url + '/export.csv' + query).text
    assert a['name'] in csv and b['name'] not in csv


def test_register_dates_coordinates_and_retry(admin):
    p, _ = project_with_tasks(admin, 0)
    data = dict(project_id=p['id'], title='Cover period', task_type='warranty',
                type_fields=dict(product='Flooring', begins='2026-03-01', expires='2025-03-01'))
    assert write(admin, 'post', '/api/tasks', data).status_code == 400
    data['type_fields']['expires'] = '2028-03-01'
    approved_form(admin, 'post', '/api/tasks', data)
    rows = admin.get(f"/api/projects/{p['id']}/page").json()['data']['tasks']['register']
    assert rows[0]['fields'] == data['type_fields']
    data.update(task_type='drawing_pin', type_fields=dict(revision_id='99999', page='2', x='40', y='25'))
    assert write(admin, 'post', '/api/tasks', data).status_code == 400
    payload = dict(kind='work_stage', data=dict(project_id=p['id'], name='Painting'), request_key='fictional-unique-key')
    post = lambda: write(admin, 'post', '/api/work/propose', payload)
    assert post().json()['ticket_id'] == post().json()['ticket_id']
    payload['data']['name'] = 'Changed after sending'
    assert post().status_code == 409


def test_project_template_binds_flow_and_rechecks_dependencies(admin):
    from studioos.db import SessionLocal, Task
    from sqlalchemy import select
    p, _ = project_with_tasks(admin, 0)
    save(admin, 'work_workflow_publish', dict(key='inspect', name='Inspection', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin']}]}))
    definition = dict(stages=[dict(key='design', name='Design')], tasks=[
        dict(key='layout', stage='design', title='Layout'),
        dict(key='check', stage='design', title='Inspect', workflow_key='inspect', workflow_version=1)
    ], links=[dict(pred='layout', succ='check', kind='hard')])
    save(admin, 'work_template_publish', dict(name='Layout review', key='review', definition=definition))
    apply = dict(template_key='review', project_id=p['id'], start_date='2026-08-01')
    assert propose(admin, 'work_apply_template', dict(apply, template_version=2)).status_code == 400
    save(admin, 'work_apply_template', dict(apply, template_version=1))
    with SessionLocal() as db:
        first, second = db.scalars(select(Task).where(Task.project_id == p['id']).order_by(Task.id)).all()
        assert second.workflow_step == 'ready'
        move = dict(target='task', target_id=second.id, workflow_key='inspect', expected_revision=1, transition='verify')
        first_id = first.id
    monitor = next(t for t in admin.get('/api/tasks').json() if t['id'] == second.id)
    assert monitor['run']['waiting_on'] == ['Layout']
    assert monitor['run']['next'][0]['people']
    assert admin.get(f'/api/tasks/{second.id}').json()['automation']['actions'] == []
    assert propose(admin, 'work_transition', move).status_code == 400
    changed = write(admin, 'patch', f'/api/tasks/{first_id}', {'status': 'done', 'direct_save': True})
    assert changed.json()['direct_saved']
    assert propose(admin, 'work_transition', dict(move, expected_revision=7)).status_code == 400
    save(admin, 'work_transition', move)


def test_progress_by_unit_and_revision_file_identity(admin):
    from studioos.db import Document, SessionLocal
    project, _ = project_with_tasks(admin, 0)
    pid = project['id']
    for i, unit in enumerate(['sqm', 'nos', 'sqm']):
        response = write(admin, 'post', '/api/work-mgmt/boq', dict(
            project_id=pid, item_code=f'floor_{i}', description='Covering', unit=unit, planned_qty=5, completed_qty=2))
        assert response.status_code == 200, response.text
    summary = admin.get(f'/api/projects/{pid}/page').json()['data']['tasks']
    assert summary['quantities'] == [{'unit': 'nos', 'planned': 5, 'completed': 2},
                                     {'unit': 'sqm', 'planned': 10, 'completed': 4}]
    with SessionLocal() as db:
        db.info['write_source'] = 'api:POST /api/documents/index-nas'
        doc = Document(project_id=pid, name='Fictional.png', relative_path='fictional/layout.png', category='drawing')
        db.add(doc)
        db.commit()
        doc_id = doc.id
    person = admin.get('/api/work-mgmt/options').json()['people'][0]['id']
    drawing = write(admin, 'post', '/api/work-mgmt/drawings', dict(
        project_id=pid, drawing_no='A-01', title='Layout', send_for_revision=True,
        revision_assignee_id=person, document_id=doc_id)).json()['drawing']
    fields = dict(revision_id=str(drawing['id']), document_id=str(doc_id), page='1', x='0', y='100')
    data = dict(project_id=pid, title='Check wall', task_type='drawing_pin', type_fields=fields)
    for invalid in [dict(document_id='9999'), dict(x='101'), dict(page='2'), dict(y='NaN')]:
        assert write(admin, 'post', '/api/tasks', dict(data, type_fields={**fields, **invalid})).status_code == 400
    tid = approved_form(admin, 'post', '/api/tasks', data).json()['id']
    assert admin.get(f'/api/tasks/{tid}').json()['type_fields'] == fields


def test_bound_task_proof_and_access_are_rechecked(admin):
    from tests.test_v018_time_app import staff
    p, _ = project_with_tasks(admin, 0)
    save(admin, 'work_workflow_publish', dict(key='site_check', name='Site check', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['site_engineer']}]}))
    tid = approved_form(admin, 'post', '/api/tasks', dict(
        title='Inspect site', project_id=p['id'], workflow_key='site_check', workflow_version=1)).json()['id']
    site, uid = staff(admin, 'fictional.sitecheck', 'site_engineer')
    members = f"/api/projects/{p['id']}/members"
    move = dict(target='task', target_id=tid, workflow_key='site_check', expected_revision=1, transition='verify')
    try:
        assert propose(site, 'work_transition', move).status_code == 404
        assert write(admin, 'put', members, {'user_ids': [uid]}).status_code == 200
        assert admin.get(f'/api/tasks/{tid}').json()['automation']['actions'] == []
        assert propose(admin, 'work_transition', move).status_code == 400
        ticket = propose(site, 'work_transition', move).json()['ticket_id']
        pending = site.get(f'/api/tasks/{tid}').json()['automation']
        assert pending['pending'] and pending['actions'] == []
        assert write(admin, 'put', members, {'user_ids': []}).status_code == 200
        refused = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {'confirmed': [], 'note': 'Recheck'})
        assert 400 <= refused.status_code < 500
        assert admin.get(f'/api/tasks/{tid}').json()['automation']['step'] == 'ready'
    finally:
        site.close()


def test_simulation_covers_rework_and_normal_paths(admin):
    from tests.test_v017_work_rules_core import good_workflow
    definition = good_workflow()
    result = write(admin, 'post', '/api/work/workflows/dry-run',
                   {'definition': definition, 'path': [], 'simulate_branches': True}).json()
    paths = {step['action']: step['visited'] for step in result['branches']}
    assert paths['send_back'] == ['reported', 'assigned', 'fixed', 'assigned']
    assert paths['close'] == ['reported', 'assigned', 'fixed', 'verified', 'closed']
    assert len(paths) == len(definition['transitions'])


def test_project_widget_defaults_are_scoped_and_reviewed(admin):
    p, _ = project_with_tasks(admin, 0)
    url = f"/api/projects/{p['id']}/page"
    endpoint = '/api/projects/controls'
    before = admin.get(url).json()['widgets']
    assert 'money' in [w['key'] for w in before]
    invalid = dict(dashboard_layouts={'site_engineer': [{'key': 'money', 'wide': False}]})
    assert write(admin, 'post', endpoint, invalid).status_code == 400
    layout = [{'key': 'tasks', 'wide': True}, {'key': 'site', 'wide': False}]
    response = write(admin, 'post', endpoint, dict(dashboard_layouts={'admin': layout}))
    assert response.status_code == 200, response.text
    assert admin.get(url).json()['widgets'] == before
    saved = write(admin, 'post', f"/api/tickets/{response.json()['ticket_id']}/approve-and-save",
                  {'confirmed': [], 'note': 'Approve test layout'})
    assert saved.status_code == 200, saved.text
    assert admin.get(url).json()['widgets'] == layout
    assert admin.get(url + '?as_role=accounts').json()['widgets'] == [{'key': 'money', 'wide': False}]


def test_accounts_staff_take_the_step_a_workflow_gives_them(admin):
    """Accounts can be named on a step, ask to take that step, and ask for no other kind of work change."""
    from tests.test_v018_time_app import staff
    project, _ = project_with_tasks(admin, 0)
    save(admin, 'work_workflow_publish', dict(key='pay_check', name='Payment check', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='checked', label='Checked', **{'class': 'open'}),
                     dict(key='closed', label='Closed', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'checked', 'name': 'check_bill', 'roles': ['accounts'], 'requires': []},
                        {'from': 'checked', 'to': 'closed', 'name': 'close', 'roles': ['admin'], 'requires': []}]}))
    mine = approved_form(admin, 'post', '/api/tasks', dict(title='Check the bill', project_id=project['id'], workflow_key='pay_check', workflow_version=1)).json()['id']
    accounts, _ = staff(admin, 'fictional.accounts', 'accounts')
    move = dict(target='task', target_id=mine, workflow_key='pay_check', expected_revision=1, transition='check_bill')
    assert [a['name'] for a in accounts.get(f'/api/tasks/{mine}').json()['automation']['actions']] == ['check_bill']
    assert len(admin.get(f'/api/tasks/{mine}').json()['automation']['next'][0]['people']) == 1   # and the panel names who can take it
    assert propose(admin, 'work_transition', move).status_code == 400                      # the step belongs to accounts
    asked = propose(accounts, 'work_transition', move)
    assert asked.status_code == 200, asked.text
    ticket = asked.json()['ticket_id']
    assert write(accounts, 'post', f'/api/tickets/{ticket}/approve-and-save', {'confirmed': [], 'note': ''}).status_code == 403
    saved = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {'confirmed': [], 'note': 'fictional test'})
    assert saved.status_code == 200, saved.text
    assert admin.get(f'/api/tasks/{mine}').json()['automation']['step'] == 'checked'
    assert propose(accounts, 'work_transition', dict(move, expected_revision=2, transition='close')).status_code == 400
    for kind, data in (('work_reschedule', {'project_id': project['id']}), ('work_apply_template', {'project_id': project['id']}),
                       ('work_workflow_publish', {'key': 'x'})):
        assert propose(accounts, kind, data).status_code == 403
