"""Tests for personal (non-project) tasks, start dates, dynamic task types, reviews, and Level 4 system fields."""
from __future__ import annotations

from fastapi.testclient import TestClient

from studioos.db import SessionLocal
from studioos.demo_extractor import interpret
from studioos.main import app
from studioos.time_models import TaskEstimate
from studioos.work_models import TaskStructure
from tests.conftest import write


def _approve_and_commit(client, ticket_id: int):
    r = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text
    return r.json()


def _make_logged_in_user(admin, username: str, role: str, display_name: str):
    password = 'fictional-test-password-123!'
    r = write(admin, 'post', '/api/users', {
        'username': username, 'display_name': display_name, 'role': role, 'password': password,
    })
    assert r.status_code == 200, r.text
    c = TestClient(app)
    login = c.post('/api/auth/login', json={'username': username, 'password': password})
    assert login.status_code == 200, login.text
    return c


def _create_project(admin, name: str = 'Fictional Courtyard House') -> int:
    # Ensure a company exists for project creation if required.
    opts = admin.get('/api/projects/form-options').json()
    companies = opts.get('companies') or []
    if not companies:
        setup = write(admin, 'post', '/api/books/setup', {'entity_name': 'Fictional Sense Studio LLP'})
        if setup.status_code == 200 and setup.json().get('ticket_id'):
            _approve_and_commit(admin, setup.json()['ticket_id'])
        opts = admin.get('/api/projects/form-options').json()
        companies = opts.get('companies') or []
    payload = {'name': name, 'client': 'Fictional Client Rao', 'stage': 'Design', 'budget': '2500000'}
    if companies:
        payload['company_id'] = companies[0]['id']
    r = write(admin, 'post', '/api/projects', payload)
    assert r.status_code == 200, r.text
    _approve_and_commit(admin, r.json()['ticket_id'])
    projs = admin.get('/api/projects').json()
    return next(p['id'] for p in projs if p['name'] == name)


def test_personal_task_creation_self_approval_and_privacy(admin):
    eng = _make_logged_in_user(admin, 'fictional_site_eng', 'site_engineer', 'Kiran Site')
    other = _make_logged_in_user(admin, 'fictional_other_arch', 'architect', 'Meera Arch')

    # Site engineer creates a personal (non-project) task with start_date and due_date.
    r = write(eng, 'post', '/api/tasks', {
        'project_id': None,
        'task_type': 'personal',
        'title': 'Visit new fictional client place',
        'description': 'Initial walkthrough before proposal',
        'start_date': '2026-12-03',
        'due_date': '2026-12-04',
        'priority': 'High',
        'visibility': 'private',
    })
    assert r.status_code == 200, r.text
    tid = r.json()['ticket_id']

    # Creator can approve and commit their own personal task ticket.
    _approve_and_commit(eng, tid)

    # Creator sees the personal task with #personal tag, start_date, and Personal scope.
    eng_tasks = eng.get('/api/tasks').json()
    mine = next((t for t in eng_tasks if t['title'] == 'Visit new fictional client place'), None)
    assert mine is not None
    assert mine['is_personal'] is True
    assert mine['project_id'] is None
    assert mine['project'] == 'Personal'
    assert mine['start_date'] == '2026-12-03'
    assert mine['due_date'] == '2026-12-04'
    assert 'personal' in [x.lower() for x in mine['tags']]
    assert mine['assignee'] == 'Kiran Site'

    # Another unrelated staff member cannot see a private personal task.
    other_tasks = other.get('/api/tasks').json()
    assert not any(t['id'] == mine['id'] for t in other_tasks)
    assert other.get(f'/api/tasks/{mine["id"]}').status_code == 404

    # Team-visible personal task IS visible to other staff.
    r2 = write(admin, 'post', '/api/tasks', {
        'project_id': None,
        'task_type': 'personal',
        'title': 'Fictional studio townhall prep',
        'start_date': '2026-12-05',
        'due_date': '2026-12-06',
        'visibility': 'team',
    })
    assert r2.status_code == 200, r2.text
    _approve_and_commit(admin, r2.json()['ticket_id'])
    other_tasks2 = other.get('/api/tasks').json()
    assert any(t['title'] == 'Fictional studio townhall prep' for t in other_tasks2)

    # Non-personal project tasks are still blocked for site_engineer.
    r3 = write(eng, 'post', '/api/tasks', {'project_id': None, 'task_type': 'design', 'title': 'Should fail'})
    assert r3.status_code == 403


def test_task_panel_dynamic_types_subtasks_dates_and_reviews(admin):
    _make_logged_in_user(admin, 'fictional_jr_arch', 'architect', 'Riya Architect')
    pid = _create_project(admin, 'Fictional Palm Residence')

    # Add a milestone/stage on the project.
    sr = write(admin, 'post', '/api/work/propose', {
        'kind': 'work_stage',
        'data': {'project_id': pid, 'name': 'Design development', 'position': 1, 'client_visible': True},
    })
    assert sr.status_code == 200, sr.text
    _approve_and_commit(admin, sr.json()['ticket_id'])

    # Form options with project_id returns all 11 task types, milestones, members, client approvers.
    opts = admin.get(f'/api/tasks/form-options?project_id={pid}').json()
    type_keys = {t['key'] for t in opts['task_types']}
    assert {'design', 'working_drawing', 'visualization_3d', 'site_execution', 'site_inspection',
            'procurement', 'client_coordination', 'site_snag', 'administrative', 'personal', 'general'} <= type_keys
    ctx = opts['project_context']
    assert ctx is not None
    assert len(ctx['milestones']) >= 1
    stage_id = ctx['milestones'][0]['id']
    assert ctx['milestones'][0]['suggested_due_date']
    assert len(ctx['client_approvers']) >= 1

    # Reject due_date before start_date.
    bad_date = write(admin, 'post', '/api/tasks', {
        'project_id': pid,
        'title': 'Invalid dates task',
        'start_date': '2026-12-15',
        'due_date': '2026-12-10',
    })
    assert bad_date.status_code == 400
    assert 'before start date' in bad_date.text.lower()

    # Reject internal review without reviewer.
    bad_rev = write(admin, 'post', '/api/tasks', {
        'project_id': pid,
        'title': 'Missing reviewer task',
        'review_requirement': 'internal_and_client',
    })
    assert bad_rev.status_code == 400
    assert 'reviewer' in bad_rev.text.lower()

    # Create a full Working drawing task with subtasks, checklist, effort, dual review, tags, recurrence, reminders.
    create = write(admin, 'post', '/api/tasks', {
        'project_id': pid,
        'title': 'Issue flooring working drawing',
        'description': 'Final stone inlay layout for living area',
        'task_type': 'working_drawing',
        'stage_id': stage_id,
        'assignee': 'Riya Architect',
        'collaborators': ['admin'],
        'start_date': '2026-12-03',
        'due_date': '2026-12-12',
        'estimated_minutes': 240,
        'priority': 'Critical',
        'subtasks': [{'title': 'Check tile joint dimensions'}, {'title': 'Add skirting notes'}],
        'checklist': [{'text': 'Verify scale 1:25', 'done': False}],
        'review_requirement': 'internal_and_client',
        'reviewer': 'Studio Admin',
        'client_reviewer': 'Fictional Client Rao',
        'tags': ['flooring', 'gfc'],
        'recurrence': {'frequency': 'weekly', 'interval': 1, 'until': '2027-01-31'},
        'reminders': [{'when': '1 day before', 'note': 'Send PDF to site'}],
        'type_fields': {'drawing_category': 'Interior', 'drawing_number': 'ID-204', 'revision': 'R1'},
    })
    assert create.status_code == 200, create.text
    _approve_and_commit(admin, create.json()['ticket_id'])

    all_tasks = admin.get('/api/tasks').json()
    parent = next(t for t in all_tasks if t['title'] == 'Issue flooring working drawing')
    assert parent['start_date'] == '2026-12-03'
    assert parent['priority'] == 'Critical'
    assert parent['subtask_count'] == 2
    assert parent['type_fields'] == {'drawing_category': 'Interior', 'drawing_number': 'ID-204', 'revision': 'R1'}

    # Verify TaskStructure & TaskEstimate synced in DB.
    with SessionLocal() as db:
        ts = db.get(TaskStructure, parent['id'])
        assert ts is not None and ts.stage_id == stage_id and ts.start_date == '2026-12-03'
        est = db.get(TaskEstimate, parent['id'])
        assert est is not None and est.minutes == 240

    # Level 4 system-generated fields returned on GET /api/tasks/{id}.
    detail = admin.get(f'/api/tasks/{parent["id"]}').json()
    assert detail['task_code'] == f'TSK-{parent["id"]:04d}'
    assert detail['revision_no'] == 1
    assert detail['created_by']
    assert len(detail['subtasks']) == 2
    assert 'performance' in detail

    # Submit for review WITHOUT evidence fails.
    no_ev = write(admin, 'post', f'/api/tasks/{parent["id"]}/submit-review', {'note': 'Ready'})
    assert no_ev.status_code == 400
    assert 'evidence' in no_ev.text.lower()

    # Submit for review WITH evidence link succeeds -> moves to internal_pending.
    with_ev = write(admin, 'post', f'/api/tasks/{parent["id"]}/submit-review', {
        'note': 'Uploaded drawing PDF',
        'links': [{'label': 'ID-204 R1 PDF', 'url': 'https://example.com/id-204-r1.pdf'}],
    })
    assert with_ev.status_code == 200, with_ev.text
    _approve_and_commit(admin, with_ev.json()['ticket_id'])
    d1 = admin.get(f'/api/tasks/{parent["id"]}').json()
    assert d1['status'] == 'in_review'
    assert d1['review_stage'] == 'internal_pending'
    assert len(d1['review_history']) == 1

    # Enforces internal review before client approval.
    skip_internal = write(admin, 'post', f'/api/tasks/{parent["id"]}/review-decision', {
        'decision': 'approve', 'stage': 'client',
    })
    assert skip_internal.status_code == 400
    assert 'internal review' in skip_internal.text.lower()

    # Internal approval -> client_pending, then client approval -> approved & done!
    int_ok = write(admin, 'post', f'/api/tasks/{parent["id"]}/review-decision', {'decision': 'approve', 'stage': 'internal'})
    assert int_ok.status_code == 200, int_ok.text
    _approve_and_commit(admin, int_ok.json()['ticket_id'])
    d2 = admin.get(f'/api/tasks/{parent["id"]}').json()
    assert d2['review_stage'] == 'client_pending'
    assert d2['status'] == 'in_review'

    cli_ok = write(admin, 'post', f'/api/tasks/{parent["id"]}/review-decision', {'decision': 'approve', 'stage': 'client'})
    assert cli_ok.status_code == 200, cli_ok.text
    _approve_and_commit(admin, cli_ok.json()['ticket_id'])
    d3 = admin.get(f'/api/tasks/{parent["id"]}').json()
    assert d3['review_stage'] == 'approved'
    assert d3['status'] == 'done'
    assert d3['completed_at']
    assert d3['revision_no'] >= 4


def test_demo_extractor_personal_task_and_start_date():
    out = interpret(
        'Personal task: visit new client place starting 2026-12-03 due 2026-12-04',
        projects=[{'name': 'Fictional Villa'}],
        parties=[],
    )
    assert out['intent'] == 'create_task'
    data = out['data']
    assert data['project'] is None
    assert data['task_type'] == 'personal'
    assert 'personal' in data['tags']
    assert data['start_date'] == '2026-12-03'
    assert data['due_date'] == '2026-12-04'
