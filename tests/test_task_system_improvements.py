"""End-to-end tests for Phases 1-3: task comments, checklist/time log, recurrence, evidence upload, task settings, stage templates, and chat context."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos.db import SessionLocal, Task, TaskComment
from .conftest import write


def _approve(client, ticket_id: int):
    r = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text
    return r.json()


def test_task_comments_checklist_time_log_recurrence_and_evidence(admin, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_UPLOAD_DIR', str(tmp_path / 'uploads'))

    # 1. Create a fictional project and a recurring task with checklist
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Lotus Villa'})
    assert pr.status_code == 200, pr.text
    _approve(admin, pr.json()['ticket_id'])
    proj_id = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Lotus Villa')

    tr = write(admin, 'post', '/api/tasks', {
        'project_id': proj_id,
        'title': 'Weekly fictional site check',
        'task_type': 'site_inspection',
        'due_date': '2026-12-05',
        'checklist': [{'text': 'Check masonry', 'done': False}, {'text': 'Upload photos', 'done': False}],
        'recurrence': {'frequency': 'weekly', 'interval': 1, 'until': '2027-01-31'},
    })
    assert tr.status_code == 200, tr.text
    _approve(admin, tr.json()['ticket_id'])
    task_id = next(t['id'] for t in admin.get('/api/tasks').json() if t['title'] == 'Weekly fictional site check')

    # 2. Post an append-only task comment with @mention
    cm = write(admin, 'post', f'/api/tasks/{task_id}/comments', {'body': 'Please check skirting detail @riya before issuing.'})
    assert cm.status_code == 200, cm.text
    c_data = cm.json()['comment']
    assert 'riya' in c_data['mentions']

    detail = admin.get(f'/api/tasks/{task_id}').json()
    assert len(detail['comments']) == 1

    # Verify TaskComment is immutable at the DB guard level
    with SessionLocal() as db:
        row = db.scalar(select(TaskComment).where(TaskComment.task_id == task_id))
        assert row and row.chain_hash
        row.body = 'Tampered'
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()

    # 3. Toggle checklist item & log 60 minutes via PATCH /api/tasks/{id}
    up = write(admin, 'patch', f'/api/tasks/{task_id}', {
        'checklist': [{'text': 'Check masonry', 'done': True}, {'text': 'Upload photos', 'done': False}],
        'add_time_minutes': 60,
    })
    assert up.status_code == 200, up.text
    _approve(admin, up.json()['ticket_id'])
    detail2 = admin.get(f'/api/tasks/{task_id}').json()
    assert detail2['time_spent_minutes'] == 60
    assert detail2['checklist'][0]['done'] is True

    # 4. Direct evidence file upload (base64 JSON matching StudioOS upload pattern)
    import base64 as _b64
    up_file = write(admin, 'post', f'/api/tasks/{task_id}/evidence-upload', {
        'filename': 'fictional_site.png',
        'base64': _b64.b64encode(b'\x89PNG\r\n\x1a\nfakedata').decode('ascii'),
    })
    assert up_file.status_code == 200, up_file.text
    ev_url = up_file.json()['url']
    dl = admin.get(ev_url)
    assert dl.status_code == 200
    assert dl.content.startswith(b'\x89PNG')

    # 5. Marking a recurring task done spawns the next occurrence automatically
    # (Owner decision: a task with an open checklist item cannot be finished, so the last item is ticked in the same change.)
    held = write(admin, 'patch', f'/api/tasks/{task_id}', {'status': 'done', 'progress': 100})
    assert held.status_code == 400 and 'checklist' in held.text.lower()
    done_res = write(admin, 'patch', f'/api/tasks/{task_id}', {
        'status': 'done', 'progress': 100,
        'checklist': [{'text': 'Check masonry', 'done': True}, {'text': 'Upload photos', 'done': True}]})
    assert done_res.status_code == 200, done_res.text
    _approve(admin, done_res.json()['ticket_id'])
    all_matching = [t for t in admin.get('/api/tasks').json() if t['title'] == 'Weekly fictional site check']
    assert len(all_matching) == 2
    assert any(t['status'] == 'open' and t['due_date'] == '2026-12-12' for t in all_matching)


def test_task_controls_stage_templates_reminders_and_chat_context(admin):
    # 1. Owner updates studio task controls via approval ticket
    ctl = write(admin, 'post', '/api/tasks/controls', {
        'task_code_prefix': 'SEN',
        'default_view': 'kanban',
        'working_days': ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
        'evidence_required_for_review': False,
    })
    assert ctl.status_code == 200, ctl.text
    _approve(admin, ctl.json()['ticket_id'])

    got = admin.get('/api/tasks/controls').json()['controls']
    assert got['task_code_prefix'] == 'SEN'
    assert got['default_view'] == 'kanban'
    assert got['evidence_required_for_review'] is False

    # 2. Create a custom stage task template and apply it to a project
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Cedar Studio', 'stage': 'Design and planning'})
    assert pr.status_code == 200, pr.text
    _approve(admin, pr.json()['ticket_id'])
    proj_id = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Cedar Studio')

    tpl = write(admin, 'post', '/api/tasks/templates', {
        'name': 'Fictional Lighting Layout',
        'stage': 'Design and planning',
        'task_type': 'working_drawing',
        'title': 'Prepare reflected ceiling & lighting layout',
        'priority': 'High',
        'checklist': ['Switchboard heights verified', 'Fixture schedule attached'],
        'due_offset_days': 5,
    })
    assert tpl.status_code == 200, tpl.text
    _approve(admin, tpl.json()['ticket_id'])

    applied = write(admin, 'post', f'/api/projects/{proj_id}/apply-stage-templates', {'stage': 'Design and planning'})
    assert applied.status_code == 200, applied.text
    assert applied.json()['count'] >= 1
    _approve(admin, applied.json()['ticket_id'])

    tasks = admin.get('/api/tasks').json()
    created = next(t for t in tasks if t['title'] == 'Prepare reflected ceiling & lighting layout')
    detail = admin.get(f'/api/tasks/{created["id"]}').json()
    assert detail['task_code'].startswith('SEN-')

    # 3. Reminders endpoint returns structured counts
    rem = admin.get('/api/tasks/reminders')
    assert rem.status_code == 200
    assert 'overdue_count' in rem.json() and 'waiting_review_count' in rem.json()

    # 4. Chat accepts active_task_id context cleanly
    chat_res = write(admin, 'post', '/api/chat', {
        'message': 'Show pending tasks',
        'active_task_id': created['id'],
    })
    assert chat_res.status_code == 200, chat_res.text


def test_task_workflow_transitions_open_to_done(admin):
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Oak Villa'})
    assert pr.status_code == 200, pr.text
    _approve(admin, pr.json()['ticket_id'])
    proj_id = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Oak Villa')

    tr = write(admin, 'post', '/api/tasks', {
        'project_id': proj_id,
        'title': 'Finalize staircase railing detail',
        'task_type': 'working_drawing',
    })
    assert tr.status_code == 200, tr.text
    _approve(admin, tr.json()['ticket_id'])
    tid = next(t['id'] for t in admin.get('/api/tasks').json() if t['title'] == 'Finalize staircase railing detail')

    # 1. Open -> In progress (applied immediately via approved ticket)
    r1 = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'in_progress'})
    assert r1.status_code == 200, r1.text
    assert r1.json()['applied'] is True
    assert admin.get(f'/api/tasks/{tid}').json()['status'] == 'in_progress'

    # 2. In progress -> In review without evidence is rejected clearly
    r2_fail = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'in_review'})
    assert r2_fail.status_code == 400
    assert 'evidence' in r2_fail.text.lower()

    # 3. In progress -> In review WITH evidence URL succeeds
    r2 = write(admin, 'post', f'/api/tasks/{tid}/transition', {
        'status': 'in_review',
        'evidence_url': 'https://example.com/fictional-stair-detail.pdf',
    })
    assert r2.status_code == 200, r2.text
    assert r2.json()['applied'] is True
    assert admin.get(f'/api/tasks/{tid}').json()['status'] == 'in_review'

    # 4. In review -> Done succeeds
    r3 = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'})
    assert r3.status_code == 200, r3.text
    assert r3.json()['applied'] is True
    assert admin.get(f'/api/tasks/{tid}').json()['status'] == 'done'
