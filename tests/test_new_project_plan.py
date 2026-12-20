"""An optional plan travels with the project through review. Fictional data only."""
from sqlalchemy import select

from studioos.db import Project, SessionLocal, Task
from tests.conftest import write
from tests.test_v017_work_rules_app import save


def publish_plan(admin):
    definition = dict(stages=[dict(key='survey', name='Site survey')], tasks=[
        dict(key='measure', stage='survey', title='Measure kitchen', duration_days=2),
        dict(key='draw', stage='survey', title='Draw layout', offset_days=3)],
        links=[dict(pred='measure', succ='draw', kind='hard')])
    save(admin, 'work_template_publish', dict(name='Kitchen fitout', key='kitchen', definition=definition))
    return dict(name='Fictional Mango Residence', start_date='2026-11-03',
                project_plan=dict(template_key='kitchen', template_version=1, owners={}))


def approve(admin, tid):
    return write(admin, 'post', f'/api/tickets/{tid}/approve-and-save', dict(confirmed=[], note='Reviewed plan'))


def test_project_plan_one_approval_and_retry(admin):
    data = publish_plan(admin)
    data['request_key'] = 'fictional-project-with-plan'
    data['project_plan']['owners']['measure'] = admin.get('/api/auth/me').json()['user']['id']
    tid = write(admin, 'post', '/api/projects', data).json()['ticket_id']
    assert write(admin, 'post', '/api/projects', data).json()['ticket_id'] == tid
    with SessionLocal() as db:
        assert not db.scalar(select(Project).where(Project.name == data['name']))
    review = admin.get(f'/api/tickets/{tid}').json()['items'][0]['display_values']['project_plan']
    assert 'Kitchen fitout' in review and 'Draw layout' in review and '2026-11-06' in review
    saved = approve(admin, tid)
    assert saved.status_code == 200, saved.text
    approve(admin, tid)
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.name == data['name']))
        tasks = db.scalars(select(Task).where(Task.project_id == pid).order_by(Task.id)).all()
        assert len(tasks) == 2 and tasks[0].assignee and tasks[0].due_date == '2026-11-05'
    structure = admin.get(f'/api/work/projects/{pid}/structure').json()
    assert len(structure['stages']) == len(structure['links']) == 1


def test_changed_plan_blocks_whole_project(admin):
    data = publish_plan(admin)
    tid = write(admin, 'post', '/api/projects', data).json()['ticket_id']
    publish_plan(admin)
    response = approve(admin, tid)
    assert response.status_code == 422 and 'changed' in response.text, response.text
    with SessionLocal() as db:
        assert not db.scalar(select(Project).where(Project.name == data['name']))


def test_plan_requires_start_version_and_eligible_owners(admin):
    data = publish_plan(admin)
    assert write(admin, 'post', '/api/projects', dict(data, start_date=None)).status_code == 400
    for overrides in [dict(template_version=True), dict(template_version=2), dict(owners={'measure': -1}),
                      dict(owners={'unknown': 1}), dict(project_id=1)]:
        bad = dict(data, project_plan={**data['project_plan'], **overrides})
        assert write(admin, 'post', '/api/projects', bad).status_code == 400


def test_combined_review_requires_both_existing_policies(monkeypatch):
    from studioos import tickets
    item = {'after': {'project_plan': {'template_key': 'kitchen', 'template_version': 1}}}
    with SessionLocal() as db:
        rules = {'create_project': ['manager'], 'work_apply_template': ['admin']}
        monkeypatch.setattr(tickets, 'policy', lambda db: rules)
        assert tickets.can_review(db, 'manager', 'create_project', {'after': {}})
        assert not tickets.can_review(db, 'manager', 'create_project', item)
        rules['work_apply_template'].append('manager')
        assert tickets.can_review(db, 'manager', 'create_project', item)
        rules['create_project'].clear()
        assert not tickets.can_review(db, 'manager', 'create_project', item)


def test_saved_review_keeps_original_version(admin):
    data = publish_plan(admin)
    tid = write(admin, 'post', '/api/projects', data).json()['ticket_id']
    assert approve(admin, tid).status_code == 200
    publish_plan(admin)
    review = admin.get(f'/api/tickets/{tid}').json()['items'][0]['display_values']['project_plan']
    assert 'Kitchen fitout v1' in review and 'Measure kitchen' in review
