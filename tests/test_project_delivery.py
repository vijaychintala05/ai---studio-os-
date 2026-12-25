"""Fictional projects. Exercise proposals, revalidation, and cross-project isolation."""
from tests.conftest import approved_form, write
from tests.test_v017_work_rules_app import project_with_tasks, propose, save


def page(admin, pid):
    return admin.get(f'/api/projects/{pid}/page').json()['data']['tasks']


def test_directory_keeps_links_and_refuses_stale_writes(admin):
    a, (t,) = project_with_tasks(admin, 1, 'Fictional Alder')
    b, (other,) = project_with_tasks(admin, 1, 'Fictional Willow')
    pid = a['id']
    data = dict(project_id=pid, kind='room', name='Kitchen', zone='First')
    save(admin, 'work_area', data)
    assert propose(admin, 'work_area', dict(data, name=' kitchen ')).status_code == 400
    save(admin, 'work_area', dict(data, zone='Second'))
    row = page(admin, pid)['areas'][0]
    assert not page(admin, b['id'])['areas']
    link = dict(project_id=pid, source='task', source_id=t['id'], rooms=[row['id']], revision=0)
    assert propose(admin, 'work_classify', dict(link, source_id=other['id'])).status_code == 400
    save(admin, 'work_classify', link)
    assert propose(admin, 'work_classify', link).status_code == 400
    edit = dict(data, id=row['id'], revision=1, name='Pantry')
    save(admin, 'work_area', edit)
    assert propose(admin, 'work_area', edit).status_code == 400
    assert page(admin, pid)['completion']['rooms']['First / Pantry']['total'] == 1
    assert propose(admin, 'work_area', dict(edit, revision=2, archived=True)).status_code == 400


def test_warranty_service_requires_same_project(admin):
    a, _ = project_with_tasks(admin, 0, 'Fictional House')
    b, _ = project_with_tasks(admin, 0, 'Fictional Cottage')
    warranty = approved_form(admin, 'post', '/api/tasks', dict(project_id=a['id'], title='Floor cover',
        task_type='warranty', type_fields=dict(product='Floor', begins='2026-01-01', expires='2027-01-01'))).json()
    case = dict(project_id=b['id'], title='Investigate lifting', task_type='service_case',
                type_fields=dict(warranty_id=str(warranty['id']), reported='2026-07-14', symptom='Lifting'))
    assert write(admin, 'post', '/api/tasks', case).status_code == 400
    case['project_id'] = a['id']
    approved_form(admin, 'post', '/api/tasks', case)
    assert len(page(admin, a['id'])['register']) == 2


def test_drawing_raster_only_returns_existing_pdf_pages(admin, tmp_path, monkeypatch):
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    from tests.test_intake_document_files import _up, propose as intake, save as keep
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'approved'))
    p, _ = project_with_tasks(admin, 0)
    pdf = BytesIO()
    c = Canvas(pdf)
    for label in ['Kitchen', 'Bedroom']:
        c.drawString(30, 40, label)
        c.showPage()
    c.save()
    upload = _up(admin, 'layout.pdf', pdf.getvalue()).json()
    doc = keep(admin, intake(admin, 'intake_file_accept', dict(intake_id=upload['id'], name='layout.pdf',
                                                            project_id=p['id'])))['id']
    url = f'/api/documents/{doc}/file'
    assert admin.get(url).content == pdf.getvalue()
    img = admin.get(url + '?drawing_page=2')
    assert img.headers['content-type'] == 'image/png'
    assert img.content.startswith(b'\x89PNG')
    assert admin.get(url + '?drawing_page=3').status_code == 422
    person = admin.get('/api/work-mgmt/options').json()['people'][0]['id']
    drawing = write(admin, 'post', '/api/work-mgmt/drawings', dict(
        project_id=p['id'], drawing_no='A-01', title='Layout', send_for_revision=True,
        revision_assignee_id=person, document_id=doc)).json()['drawing']
    fields = dict(revision_id=str(drawing['id']), document_id=str(doc), page='3', x='0', y='100')
    data = dict(project_id=p['id'], title='Check wall', task_type='drawing_pin', type_fields=fields)
    assert write(admin, 'post', '/api/tasks', data).status_code == 400
    fields['page'] = '2'
    approved_form(admin, 'post', '/api/tasks', data)


def test_variation_versions_hold_contract_fixed(admin):
    p, (t,) = project_with_tasks(admin, 1)
    pid = p['id']
    data = dict(project_id=pid, task_id=t['id'], revision=0, delta_paise=-101, cost_paise=45, base_paise=None)
    assert propose(admin, 'work_variation', data).status_code == 400
    change = approved_form(admin, 'post', '/api/tasks', dict(project_id=pid, title='Remove pelmet',
        task_type='scope_change', type_fields={'reason':'Client request'})).json()
    data['task_id'] = change['id']
    save(admin, 'work_variation', data)
    assert propose(admin, 'work_variation', data).status_code == 400
    save(admin, 'work_variation', dict(data, revision=1, delta_paise=114))
    url = f'/api/projects/{pid}/page'
    view = admin.get(url).json()
    assert [v['delta_paise'] for v in view['data']['money']['variations']] == [114, -101]
    assert view['project']['contract_value_paise'] is None
    assert 'delta_paise' not in admin.get(url + '?as_role=site_engineer').text


def test_upgrade_project_delivery(tmp_path, monkeypatch):
    from sqlalchemy import text
    from studioos.db import Base
    from studioos.migrations import apply_migrations
    from tests.test_v72_task_panel_schema import isolated_engine, table_shape
    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    added = ['project_areas', 'project_classifications', 'project_delivery_versions']
    with isolated_engine(tmp_path, 'delivery') as engine:
        apply_migrations(engine)
        with engine.begin() as c:
            shapes = {name: table_shape(c, name) for name in added}
            pid = c.execute(Base.metadata.tables['projects'].insert().values(name='Fictional upgrade')).inserted_primary_key[0]
            c.execute(Base.metadata.tables['tasks'].insert().values(project_id=pid, title='Old task', room='Study'))
            for name in ['site_report_lines', 'site_report_workers']:  # newer tables that point at project_areas
                Base.metadata.tables[name].drop(c)
            for name in reversed(added):
                Base.metadata.tables[name].drop(c)
            c.execute(text('DELETE FROM schema_migrations WHERE version>=105'))
        apply_migrations(engine)
        apply_migrations(engine)
        with engine.connect() as c:
            assert shapes == {name: table_shape(c, name) for name in added}
            assert c.scalar(text('SELECT room FROM tasks')) == 'Study'
            assert c.scalar(text('SELECT count(*) FROM schema_migrations WHERE version=105')) == 1


def test_first_close_creates_one_followup(admin):
    from studioos.db import SessionLocal, Task, User
    from sqlalchemy import select
    p, _ = project_with_tasks(admin, 0)
    save(admin, 'work_workflow_publish', dict(key='inspect', name='Inspection', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin']},
                        {'from': 'verified', 'to': 'ready', 'name': 'reopen', 'roles': ['admin']}]}))
    definition = dict(stages=[dict(key='design', name='Design')], tasks=[
        dict(key='check', stage='design', title='Inspect', workflow_key='inspect', workflow_version=1,
             followup=dict(title='Review finish', days=2))])
    save(admin, 'work_template_publish', dict(name='Layout review', key='review', definition=definition))
    apply = dict(template_key='review', project_id=p['id'], start_date='2026-08-01')
    assert propose(admin, 'work_apply_template', dict(apply, owners={'check':999999})).status_code == 400
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).where(User.role == 'admin'))
    save(admin, 'work_apply_template', dict(apply, owners={'check':uid}))
    with SessionLocal() as db:
        first = db.scalars(select(Task).where(Task.project_id == p['id'])).one()
        assert first.assignee
        tid = first.id
    for revision, transition in enumerate(['verify', 'reopen', 'verify'], 1):
        save(admin, 'work_transition', dict(target='task', target_id=tid, workflow_key='inspect',
                                            expected_revision=revision, transition=transition))
    with SessionLocal() as db:
        child = db.scalars(select(Task).where(Task.project_id == p['id'], Task.title == 'Review finish')).one()
        assert child.due_date and not child.workflow_id


def test_manifest_only_accepts_current_shared_final_files(admin):
    from tests.test_client_portal_content import _deliverable, _doc, install
    install(admin, 'client_portal')
    p, _ = project_with_tasks(admin, 0)
    pid = p['id']
    public = _deliverable(admin, pid, _doc(pid))
    private = _deliverable(admin, pid, _doc(pid, n=2), shared=False)
    data = dict(project_id=pid, revision=0, documents=[f'{public}:1'])
    for invalid in [f'{private}:1', f'{public}:2']:
        assert propose(admin, 'work_handover', dict(data, documents=[invalid])).status_code == 400
    save(admin, 'work_handover', data)
    assert propose(admin, 'work_handover', data).status_code == 400
    assert page(admin, pid)['packs'][0]['documents'] == [
        dict(reference=f'{public}:1', title='Living room render', kind='Render', version=1)]
