from tests.test_project_delivery import page
from tests.test_v017_work_rules_app import project_with_tasks, propose, save
from tests.conftest import write


def test_bulk_and_weights(admin):
    p, (a, b) = project_with_tasks(admin, 2)
    pid = p['id']
    save(admin, 'work_area', dict(project_id=pid, kind='room', name='Kitchen'))
    room = page(admin, pid)['areas'][0]['id']
    rows = [dict(source='task', source_id=t['id'], revision=0) for t in (a, b)]
    bulk = dict(project_id=pid, records=rows, room_id=room)
    assert propose(admin, 'work_bulk', dict(bulk, records=rows * 2)).status_code == 400
    save(admin, 'work_bulk', bulk)
    assert propose(admin, 'work_bulk', bulk).status_code == 400
    assert page(admin, pid)['completion']['rooms']['Kitchen']['total'] == 2
    plan = dict(project_id=pid, revision=0, weights={str(a['id']): 6000, str(b['id']): 4000})
    assert propose(admin, 'work_weights', dict(plan, weights={str(b['id']): 5000})).status_code == 400
    save(admin, 'work_weights', plan)
    assert propose(admin, 'work_weights', plan).status_code == 400
    write(admin, 'patch', f"/api/tasks/{a['id']}", dict(status='done', direct_save=True))
    assert page(admin, pid)['weighted']['percent'] == 60


def test_rule_requires_all_conditions_and_runs_once(admin):
    p, (a, b) = project_with_tasks(admin, 2)
    other, (foreign,) = project_with_tasks(admin, 1, 'Other')
    pid = p['id']
    rule = dict(project_id=pid, action='create', tasks=[a['id'], b['id']], title='Order samples', days=2)
    assert propose(admin, 'work_rule', dict(rule, tasks=[foreign['id']])).status_code == 400
    save(admin, 'work_rule', rule)
    key = page(admin, pid)['rules'][0]['id']
    run = dict(project_id=pid, action='run', id=key, revision=1)
    assert propose(admin, 'work_rule', run).status_code == 400
    save(admin, 'work_rule', dict(run, action='pause'))
    for t in (a, b):
        write(admin, 'patch', f"/api/tasks/{t['id']}", dict(status='done', direct_save=True))
    assert propose(admin, 'work_rule', dict(run, revision=2)).status_code == 400
    save(admin, 'work_rule', dict(run, action='resume', revision=2))
    save(admin, 'work_rule', dict(run, revision=3))
    assert propose(admin, 'work_rule', dict(run, revision=4)).status_code == 400
    assert page(admin, pid)['rules'][0]['child']
    assert not page(admin, other['id'])['rules']


def test_offline_upload_replay_is_scoped(admin):
    from tests.test_snag_photos import snag, png, b64

    pid, rid = snag(admin)
    payload = dict(filename='a.png', base64=b64(png()), slot='before', expected_project_id=pid)
    url = f'/api/snags/{rid}/photos'
    assert write(admin, 'post', url, dict(payload, expected_project_id=pid + 1)).status_code == 409
    first = write(admin, 'post', url, payload).json()
    assert write(admin, 'post', url, payload).json()['id'] == first['id']
    assert write(admin, 'post', url, dict(payload, slot='after')).json()['id'] != first['id']


from tests.test_client_portal_decisions import portal_client, portal_env, pack  # noqa: F401


def test_handover_requires_explicit_current_evidence(admin, portal_client, pack):
    from tests.test_client_portal_decisions import _setup, _item, _doc, _sign_in, _decide

    pid, _ = _setup(admin)
    rid = _item(admin, pid, _doc(pid))
    ref = f'{rid}:1'
    data = dict(project_id=pid, revision=0, documents=[ref])
    assert propose(admin, 'work_handover', data).status_code == 400
    _sign_in(portal_client, 'villa-one')
    assert _decide(portal_client, 'villa-one', rid, 'approved').status_code == 200
    save(admin, 'work_handover', data)
    mark = dict(project_id=pid, version=1, kind='handover', anchor=0, references=[ref])
    assert propose(admin, 'work_accept', dict(mark, references=[])).status_code == 400
    save(admin, 'work_accept', mark)
    assert page(admin, pid)['packs'][0]['acceptance']['current']
    assert propose(admin, 'work_accept', mark).status_code == 400
    assert _decide(portal_client, 'villa-one', rid, 'changes_requested', 'Use another timber').status_code == 200
    assert not page(admin, pid)['packs'][0]['acceptance']['current']


def test_personal_layout_is_role_scoped(admin):
    p, _ = project_with_tasks(admin, 0)
    url = f"/api/projects/{p['id']}/page"
    pref = '/api/projects/preferences/widget-order'
    original = [x['key'] for x in admin.get(url).json()['widgets']]
    assert write(admin, 'put', pref, ['foreign']).status_code == 409
    assert write(admin, 'put', pref, original[::-1]).status_code == 200
    assert [x['key'] for x in admin.get(url).json()['widgets']] == original[::-1]
    assert [x['key'] for x in admin.get(url + '?as_role=admin').json()['widgets']] == original


def test_widget_order_upgrade(tmp_path, monkeypatch):
    from sqlalchemy import text
    from studioos.db import Base
    from studioos.migrations import apply_migrations
    from tests.test_v72_task_panel_schema import isolated_engine, table_shape

    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    name = 'project_widget_order'
    with isolated_engine(tmp_path, 'order') as engine:
        apply_migrations(engine)
        with engine.begin() as c:
            expected = table_shape(c, name)
            Base.metadata.tables[name].drop(c)
            c.execute(Base.metadata.tables['projects'].insert().values(name='Existing'))
            c.execute(text('DELETE FROM schema_migrations WHERE version>=106'))
        apply_migrations(engine)
        apply_migrations(engine)
        with engine.connect() as c:
            assert table_shape(c, name) == expected
            assert c.scalar(text('SELECT name FROM projects')) == 'Existing'
            assert c.scalar(text('SELECT count(*) FROM schema_migrations WHERE version=106')) == 1


def test_rule_event_and_version_migration(admin):
    from tests.conftest import approved_form

    p, _ = project_with_tasks(admin, 0)
    pid = p['id']
    flow = dict(
        key='inspect',
        name='Inspect',
        applies_to={'target': 'task'},
        definition={
            'statuses': [
                dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                dict(key='verified', label='Verified', **{'class': 'closed'}),
            ],
            'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin']}],
        },
    )
    save(admin, 'work_workflow_publish', flow)
    tid = approved_form(
        admin,
        'post',
        '/api/tasks',
        dict(title='Finish', project_id=pid, workflow_key='inspect', workflow_version=1),
    ).json()['id']
    save(admin, 'work_workflow_publish', dict(flow, name='Inspect again'))
    migration = dict(task_id=tid, revision=1, version=2, step='ready')
    assert propose(admin, 'work_upgrade', dict(migration, step='verified')).status_code == 400
    save(admin, 'work_upgrade', migration)
    assert propose(admin, 'work_upgrade', migration).status_code == 400
    save(
        admin,
        'work_rule',
        dict(project_id=pid, action='create', tasks=[tid], automatic=True, title='Photograph joinery', days=1),
    )
    save(
        admin,
        'work_transition',
        dict(target='task', target_id=tid, workflow_key='inspect', expected_revision=2, transition='verify'),
    )
    result = page(admin, pid)['rules'][0]
    assert result['child'] and result['state'] == 'done'
    run = admin.get(f'/api/tasks/{tid}').json()['automation']
    assert run['version'] == 2 and run['review_minutes'] >= 0 and run['outside_review_minutes'] >= 0


def test_material_matches_only_approved_project_order(admin, portal_client, pack):
    from tests.test_client_portal_decisions import _setup, _doc, _sign_in, _decide
    from tests.test_po_boq_link import (
        L,
        _supplier,
        finance_setup,
        propose as draft,
        save as keep,
        PoLine,
        SessionLocal,
        select,
    )
    from tests.conftest import approved_form

    pid, _ = _setup(admin)
    fields = dict(
        title='Plywood',
        kind='Material selection',
        file=_doc(pid),
        release='Final',
        shared_with_client=True,
        needs_client_approval=True,
    )
    rid = keep(
        admin, draft(admin, 'metadata_record', dict(type_key='client_deliverable', project_id=pid, values=fields))
    )['id']
    ref = f'{rid}:1'
    tid = approved_form(
        admin,
        'post',
        '/api/tasks',
        dict(
            project_id=pid,
            title='Cabinet',
            task_type='selection',
            type_fields=dict(material='Plywood', release_key=ref),
        ),
    ).json()['id']
    entity = finance_setup(admin)
    supplier = _supplier(admin, 'Test timber')
    keep(
        admin,
        draft(
            admin,
            'finance_po',
            dict(
                entity_id=entity,
                supplier_id=supplier,
                project_id=pid,
                po_number='PLY-1',
                amount_paise=150000,
                lines=[L('Plywood', 1, 150000)],
            ),
        ),
    )
    with SessionLocal() as db:
        line = db.scalar(select(PoLine.id))
    request = dict(project_id=pid, task_id=tid, line=line, reference=ref, revision=0)
    assert propose(admin, 'work_match', request).status_code == 400
    _sign_in(portal_client, 'villa-one')
    assert _decide(portal_client, 'villa-one', rid, 'approved').status_code == 200
    assert propose(admin, 'work_match', dict(request, line=99999)).status_code == 400
    save(admin, 'work_match', request)
    assert page(admin, pid)['matches'][str(tid)]['line'] == line


def test_revision_pin_keeps_original(admin):
    from tests.test_intake_document_files import _up, PNG, save as keep, propose as draft
    from tests.conftest import approved_form

    p, _ = project_with_tasks(admin, 0)
    pid = p['id']
    upload = _up(admin, 'work.png', PNG).json()
    doc = keep(
        admin, draft(admin, 'intake_file_accept', dict(intake_id=upload['id'], name='work.png', project_id=pid))
    )['id']

    def drawing(version):
        return write(
            admin,
            'post',
            '/api/work-mgmt/drawings',
            dict(project_id=pid, drawing_no='A01', title='Kitchen', revision=version, document_id=doc),
        ).json()['drawing']['id']

    values = dict(revision_id=str(drawing('R1')), document_id=str(doc), page='1', x='50', y='50')
    data = dict(project_id=pid, title='Check', task_type='drawing_pin', type_fields=values)
    parent = approved_form(admin, 'post', '/api/tasks', data).json()['id']
    values['original_pin'] = str(parent)
    assert write(admin, 'post', '/api/tasks', data).status_code == 400
    values.update(revision_id=str(drawing('R2')), x='25')
    child = approved_form(admin, 'post', '/api/tasks', data).json()['id']
    assert admin.get(f'/api/tasks/{child}').json()['type_fields']['original_pin'] == str(parent)
    assert admin.get(f'/api/tasks/{parent}').json()['type_fields']['x'] == '50'


def test_service_decline_and_reopen(admin):
    from tests.conftest import approved_form

    p, _ = project_with_tasks(admin, 0)
    pid = p['id']

    def task(kind, fields):
        return approved_form(
            admin, 'post', '/api/tasks', dict(project_id=pid, title=kind, task_type=kind, type_fields=fields)
        ).json()['id']

    wid = task('warranty', dict(product='hinge'))
    tid = task('service_case', dict(warranty_id=str(wid), reported='2026-01-01', symptom='stiff hinge'))
    d = dict(project_id=pid, task_id=tid, note='Supplier visit', revision=0)
    assert propose(admin, 'work_service', dict(d, stage='resolved')).status_code == 400
    for i, stage in enumerate(['assessing', 'declined', 'assessing']):
        save(admin, 'work_service', dict(d, revision=i, stage=stage))
    assert len(page(admin, pid)['service']['history'][str(tid)]) == 3


def test_rules_respect_assignment_and_role(admin):
    from tests.test_v018_time_app import staff

    p, (a,) = project_with_tasks(admin, 1)
    pid = p['id']
    spec = dict(project_id=pid, action='create', tasks=[a['id']], title='Measure cabinets', days=1)
    save(admin, 'work_rule', spec)
    for role in ('manager', 'site_engineer', 'architect', 'accounts', 'viewer'):
        client, uid = staff(admin, 'rules.' + role, role)
        try:
            if role not in ('manager', 'accounts'):
                assert client.get(f'/api/projects/{pid}/page').status_code == 404
                assert write(admin, 'put', f'/api/projects/{pid}/members', dict(user_ids=[uid])).status_code == 200
            data = client.get(f'/api/projects/{pid}/page').json()['data']
            assert ('rules' in data.get('tasks', {})) == (role == 'manager')
            if role != 'manager':
                assert propose(client, 'work_rule', spec).status_code == 403
        finally:
            client.close()


def test_workflow_internal_thresholds(admin):
    from datetime import timedelta
    from studioos.db import SessionLocal
    from studioos.task_notices import workflow_notices
    from studioos.chart_of_accounts import local_today
    from tests.conftest import approved_form

    p, _ = project_with_tasks(admin, 0)
    user = admin.get('/api/auth/me').json()['user']
    flow = dict(
        key='measure',
        name='Measure',
        applies_to={'target': 'task'},
        definition={
            'statuses': [
                dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                dict(key='verified', label='Verified', **{'class': 'closed'}),
            ],
            'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin']}],
        },
    )
    save(admin, 'work_workflow_publish', flow)
    approved_form(
        admin,
        'post',
        '/api/tasks',
        dict(
            title='Measure',
            project_id=p['id'],
            assignee=user['display_name'] or user['username'],
            workflow_key='measure',
            workflow_version=1,
        ),
    )
    with SessionLocal() as db:
        totals = [workflow_notices(db, local_today() + timedelta(days=i)) for i in range(14)]
        assert totals[0] == 0 and sum(totals) == 2
