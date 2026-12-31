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
    assert int_ok.json()['applied'] is True  # F6: the owner's approval is the approval; no second request
    d2 = admin.get(f'/api/tasks/{parent["id"]}').json()
    assert d2['review_stage'] == 'client_pending'
    assert d2['status'] == 'in_review'

    # Owner decision (Finding 34): the open checklist item and the two child tasks hold the task back.
    held = write(admin, 'post', f'/api/tasks/{parent["id"]}/review-decision', {'decision': 'approve', 'stage': 'client'})
    assert held.status_code == 400 and 'checklist' in held.text.lower()
    for child in admin.get(f'/api/tasks/{parent["id"]}').json()['subtasks']:
        _approve_and_commit(admin, write(admin, 'patch', f'/api/tasks/{child["id"]}/complete').json()['ticket_id'])
    ticked = write(admin, 'patch', f'/api/tasks/{parent["id"]}', {
        'checklist': [{'text': 'Verify scale 1:25', 'done': True}], 'direct_save': True, 'request_key': 'fictional-34-tick-all'})
    assert ticked.status_code == 200, ticked.text

    cli_ok = write(admin, 'post', f'/api/tasks/{parent["id"]}/review-decision', {'decision': 'approve', 'stage': 'client'})
    assert cli_ok.status_code == 200, cli_ok.text
    assert cli_ok.json()['applied'] is True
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


def test_project_page_tasks_and_list_kanban_card_views(admin):
    import shutil
    import subprocess
    from pathlib import Path

    pid = _create_project(admin, 'Fictional Terrace Studio')
    # Create an open task and a completed task on the project.
    r1 = write(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Draft terrace pergola', 'task_type': 'design',
        'start_date': '2026-12-03', 'due_date': '2026-12-08', 'priority': 'High', 'tags': ['exterior'],
    })
    assert r1.status_code == 200, r1.text
    _approve_and_commit(admin, r1.json()['ticket_id'])

    r2 = write(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Site measurement completed', 'status': 'done',
        'start_date': '2026-12-01', 'due_date': '2026-12-02', 'priority': 'Medium',
    })
    assert r2.status_code == 200, r2.text
    _approve_and_commit(admin, r2.json()['ticket_id'])

    page = admin.get(f'/api/projects/{pid}/page')
    assert page.status_code == 200, page.text
    tdata = page.json()['data']['tasks']
    assert tdata['open'] == 1 and tdata['done'] == 1
    assert len(tdata['all_items']) == 2
    open_item = next(x for x in tdata['all_items'] if x['title'] == 'Draft terrace pergola')
    assert open_item['start_date'] == '2026-12-03'
    assert open_item['priority'] == 'High'
    assert open_item['task_type_label'] == 'Design'
    assert open_item['tags'] == ['exterior']

    # Verify JS view renderer produces List, Kanban (5 columns), and Card views cleanly.
    if shutil.which('node'):
        js_path = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'taskpanel.js'
        script = r"""
const fs = require('fs');
const vm = require('vm');
const ctx = {
  state: { user: { role: 'admin', display_name: 'Owner', username: 'admin' }, projects: [{ id: 1, name: 'Fictional Terrace Studio' }], tasks: [] },
  document: { addEventListener: () => {} },
  esc: s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])),
  pill: (l, v) => `<span class="tag ${v||''}">${l}</span>`,
  statusWords: s => ({open:'Open', in_progress:'In progress', in_review:'In review', blocked:'Blocked', done:'Done'}[s] || s),
  dayText: s => String(s ?? ''),   // app.js turns ISO dates into 10 Nov 2026; the views only need it to exist
  empty: (i, t) => `<div class="empty">${t}</div>`,
  taskActions: (t) => `<button data-id="${t.id}">Act</button>`,
  localTodayIso: () => '2026-12-05',
  taskPriorities: () => ['Low', 'Medium', 'High', 'Critical'],   // app.js serves the server's TASK_PRIORITIES
};
vm.createContext(ctx);
require(require('path').join(process.argv[1], '..', '..', '..', 'tests', 'format_loader.cjs'))(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const sample = [
  { id: 1, project_id: 1, project: 'Fictional Terrace Studio', is_personal: false, title: 'Draft terrace pergola', status: 'open', priority: 'High', start_date: '2026-12-03', due_date: '2026-12-08', tags: ['exterior'] },
  { id: 2, project_id: null, project: 'Personal', is_personal: true, title: 'Visit client site', status: 'done', priority: 'Medium', start_date: '2026-12-02', due_date: '2026-12-02', tags: ['personal'] },
];
const listHtml = ctx.tpRenderTaskViews(sample, { context: 'global', view: 'list', canAct: true, canDelete: true });
const kanbanHtml = ctx.tpRenderTaskViews(sample, { context: 'global', view: 'kanban', canAct: true, canDelete: true });
const cardHtml = ctx.tpRenderTaskViews(sample, { context: 'global', view: 'card', canAct: true, canDelete: true });
const timelineHtml = ctx.tpRenderTaskViews(sample, { context: 'global', view: 'timeline', canAct: true, canDelete: true });
const ppKanban = ctx.tpRenderTaskViews([sample[0]], { context: 'project', projectId: 1, view: 'kanban', canAct: true, canDelete: true });
const ppTimeline = ctx.tpRenderTaskViews([sample[0]], { context: 'project', projectId: 1, view: 'timeline', canAct: true, canDelete: true });
if (!listHtml.includes('<table class="data-table">')) throw new Error('missing list table');
if (!kanbanHtml.includes('data-kanban-col="open"') || !kanbanHtml.includes('data-kanban-col="done"')) throw new Error('missing kanban cols');
if (!cardHtml.includes('class="tp-card-grid"') || !cardHtml.includes('Draft terrace pergola')) throw new Error('missing cards');
// Task lists open on pending work: finished tasks wait behind a button, except on the board and in a search.
for (const [name, html] of [['list', listHtml], ['card', cardHtml], ['timeline', timelineHtml]]) {
  if (html.includes('Visit client site') || !html.includes('Show completed (1)')) throw new Error('finished task not tucked away in ' + name);
}
if (!kanbanHtml.includes('Visit client site') || kanbanHtml.includes('data-tp-done')) throw new Error('board must keep finished tasks');
vm.runInContext('tpViewPrefs.filters.global.showDone = true', ctx);
const shown = ctx.tpRenderTaskViews(sample, { context: 'global', view: 'card' });
if (!shown.includes('Visit client site') || !shown.includes('Hide completed')) throw new Error('show completed failed');
vm.runInContext("tpViewPrefs.filters.global.showDone = false; tpViewPrefs.filters.global.q = 'client site'", ctx);
if (!ctx.tpRenderTaskViews(sample, { context: 'global', view: 'list' }).includes('Visit client site')) throw new Error('search must find finished tasks');
vm.runInContext("tpViewPrefs.filters.global.q = ''; tpViewPrefs.filters.global.status = 'done'", ctx);
if (!ctx.tpRenderTaskViews(sample, { context: 'global', view: 'list' }).includes('Visit client site')) throw new Error('status filter must show finished tasks');
vm.runInContext("tpViewPrefs.filters.global.status = 'all'", ctx);
if (!ctx.tpRenderTaskViews([sample[1]], { context: 'global', view: 'list' }).includes('Nothing pending')) throw new Error('all-finished message missing');
if (!timelineHtml.includes('class="tp-timeline-table"') || !timelineHtml.includes('tp-tl-bar')) throw new Error('missing timeline');
if (!ppKanban.includes('data-tp-new-for-project="1"')) throw new Error('missing project new task button');
if (!ppTimeline.includes('class="tp-timeline-table"')) throw new Error('missing project timeline');
if ([listHtml, kanbanHtml, cardHtml, timelineHtml, ppKanban, ppTimeline].some(h => /\bstyle\s*=/i.test(h))) throw new Error('inline style found');
console.log('OK');
"""
        res = subprocess.run(['node', '-e', script, str(js_path)], capture_output=True, text=True, check=True)
        assert 'OK' in res.stdout


def test_architect_selects_evidence_for_each_review(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_UPLOAD_DIR', str(tmp_path))
    architect = _make_logged_in_user(admin, 'fern_arch', 'architect', 'Fern Architect')
    pid = _create_project(admin, 'Fictional Fern Pavilion')
    uid = architect.get('/api/auth/me').json()['user']['id']
    members = write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]})
    assert members.status_code == 200, members.text
    created = write(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional pavilion plan', 'task_type': 'working_drawing',
        'assignee': 'Fern Architect', 'review_requirement': 'internal', 'reviewer': 'Studio Admin',
        'status': 'in_progress',
    })
    assert created.status_code == 200, created.text
    saved = _approve_and_commit(admin, created.json()['ticket_id'])
    path = f"/api/tasks/{saved['committed_records'][0]['id']}"
    note = {'note': 'Submitted for review'}
    r1 = {'label': 'Review evidence', 'url': 'https://example.org/fern-r1.pdf'}

    def commit_action(actor, endpoint, payload):
        response = write(actor, 'post', path + endpoint, payload)
        assert response.status_code == 200, response.text
        if not response.json().get('applied'):
            _approve_and_commit(admin, response.json()['ticket_id'])

    assert write(architect, 'post', path + '/submit-review', note).status_code == 400
    commit_action(architect, '/submit-review', {**note, 'links': [r1]})
    for selection in ('same link', 'upload', 'existing file'):
        commit_action(admin, '/review-decision', {'decision': 'request_changes', 'note': 'Check dimensions'})
        detail = architect.get(path).json()
        assert detail['review_stage'] == 'changes_requested'
        missing = write(architect, 'post', path + '/submit-review', note)
        assert missing.status_code == 400, missing.text
        assert 'evidence' in missing.text.lower()
        assert write(architect, 'post', path + '/transition', {'status': 'in_review'}).status_code == 400
        if selection == 'upload':
            uploaded = write(architect, 'post', path + '/evidence-upload', {
                'filename': 'fern.pdf', 'base64': 'JVBERi0xLjQK',
            })
            assert uploaded.status_code == 200, uploaded.text
            file_link = {'label': 'Review evidence', 'url': 'http://testserver' + uploaded.json()['url']}
        chosen = r1 if selection == 'same link' else file_link
        commit_action(architect, '/submit-review', {**note, 'links': [chosen]})
        reviewed = architect.get(path).json()
        assert reviewed['review_stage'] == 'internal_pending'
        assert len(reviewed['review_history']) == len(detail['review_history']) + 1
        assert reviewed['review_history'][-1]['evidence'] == {'links': [chosen], 'attachments': []}
        assert reviewed['links'] == ([r1] if selection == 'same link' else [r1, file_link])

    controls = write(admin, 'post', '/api/tasks/controls', {
        'evidence_required_for_review': False, 'evidence_required_types': [],
    })
    _approve_and_commit(admin, controls.json()['ticket_id'])
    commit_action(admin, '/review-decision', {'decision': 'request_changes'})
    commit_action(architect, '/submit-review', note)
    optional = architect.get(path).json()
    assert optional['review_history'][-1]['evidence'] == {'links': [], 'attachments': []}
    assert optional['links'] == [r1, file_link]


def test_a_task_with_open_checklist_items_or_child_tasks_cannot_be_completed(admin):
    """Owner decision (Finding 34): unfinished checklist items or child tasks block completion."""
    project_id = _create_project(admin, 'Fictional Checklist House')
    made = write(admin, 'post', '/api/tasks', {
        'project_id': project_id, 'title': 'Fictional snag walk', 'assignee': 'Fictional Lead', 'direct_save': True,
        'request_key': 'fictional-34-checklist', 'checklist': [{'text': 'Check doors', 'done': False}],
        'subtasks': [{'title': 'Fictional paint touch-up'}]})
    assert made.status_code == 200, made.text
    with SessionLocal() as db:
        from studioos.db import Task
        parent = db.query(Task).filter_by(title='Fictional snag walk').one().id
    refused = write(admin, 'patch', f'/api/tasks/{parent}/complete')
    assert refused.status_code == 400
    assert 'checklist' in refused.text.lower() or 'sub' in refused.text.lower()
