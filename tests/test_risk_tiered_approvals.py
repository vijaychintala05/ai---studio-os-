"""Tests for risk-tiered operational direct save and batch approval of clean tickets (fictional data only)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from studioos.db import ApprovalTicket, ApprovalTicketItem, Audit, ProjectMember, SessionLocal, User
from studioos.main import app
from .conftest import approved_form, write


def _login_as(username: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post('/api/auth/login', json={'username': username, 'password': password})
    assert r.status_code == 200, r.text
    return c


def _make_user_and_project(admin):
    p = approved_form(admin, 'post', '/api/projects', {
        'name': 'Maple Courtyard',
        'client': 'Kiran Rao',
        'stage': 'Execution',
        'location': 'Bengaluru',
    })
    assert p.status_code == 200, p.text
    pid = p.json()['id']

    for uname, role, dname in (
        ('arch_riya', 'architect', 'Riya Architect'),
        ('eng_kabir', 'site_engineer', 'Kabir Site'),
        ('mgr_meera', 'manager', 'Meera Manager'),
    ):
        u = write(admin, 'post', '/api/users', {
            'username': uname,
            'password': 'Fictional-Password-123!',
            'display_name': dname,
            'role': role,
        })
        assert u.status_code == 200, u.text

    with SessionLocal() as db:
        for uname in ('arch_riya', 'eng_kabir', 'mgr_meera'):
            uid = db.query(User).filter_by(username=uname).one().id
            db.add(ProjectMember(project_id=pid, user_id=uid))
        db.commit()
    return pid


def test_direct_save_operational_work_skips_inbox_and_keeps_audit(admin):
    pid = _make_user_and_project(admin)
    arch = _login_as('arch_riya', 'Fictional-Password-123!')
    eng = _login_as('eng_kabir', 'Fictional-Password-123!')
    try:
        # 1. Architect creates a project task with direct_save=True -> committed immediately, no waiting ticket
        created = write(arch, 'post', '/api/tasks', {
            'project_id': pid,
            'title': 'Issue lobby lighting layout',
            'priority': 'High',
            'direct_save': True,
        })
        assert created.status_code == 200, created.text
        body = created.json()
        assert body['direct_saved'] is True
        assert body['state'] == 'committed'
        assert body['applied'] is True
        task_id = body['committed_records'][0]['id']

        # 2. Site engineer updates that task with direct_save=True -> committed immediately
        updated = write(eng, 'patch', f'/api/tasks/{task_id}', {
            'progress': 40,
            'add_time_minutes': 30,
            'direct_save': True,
        })
        assert updated.status_code == 200, updated.text
        assert updated.json()['direct_saved'] is True
        assert updated.json()['state'] == 'committed'

        # 3. Site engineer logs a site report with direct_save=True -> committed immediately
        site = write(eng, 'post', '/api/site-reports', {
            'project_id': pid,
            'note': 'Plastering completed in west wing; curing started.',
            'direct_save': True,
        })
        assert site.status_code == 200, site.text
        assert site.json()['direct_saved'] is True
        assert site.json()['state'] == 'committed'

        # 4. Zero pending tickets left waiting in the Inbox
        waiting = admin.get('/api/tickets?waiting=true').json()
        assert waiting == []

        # 5. Audit trail and ticket records still exist (DB guard was never bypassed)
        with SessionLocal() as db:
            audits = db.query(Audit).filter(Audit.action == 'approve_ticket_item').all()
            assert len(audits) >= 3
            tickets = db.query(ApprovalTicket).filter(ApprovalTicket.id.in_([
                body['ticket_id'], updated.json()['ticket_id'], site.json()['ticket_id']
            ])).all()
            assert all(t.status == 'committed' for t in tickets)

        # 6. Default without direct_save still drafts a pending ticket (backward compatible)
        draft_only = write(arch, 'post', '/api/tasks', {
            'project_id': pid,
            'title': 'Draft-only task for review',
        })
        assert draft_only.status_code == 200, draft_only.text
        assert draft_only.json()['state'] == 'pending'
        assert draft_only.json().get('direct_saved') is None

        # 7. Site engineer still cannot create a project task even with direct_save=True
        forbidden = write(eng, 'post', '/api/tasks', {
            'project_id': pid,
            'title': 'Should not be allowed',
            'direct_save': True,
        })
        assert forbidden.status_code == 403
    finally:
        arch.close()
        eng.close()


def test_batch_approve_commits_clean_tickets_and_skips_flagged_or_edited(admin):
    pid = _make_user_and_project(admin)
    arch = _login_as('arch_riya', 'Fictional-Password-123!')
    try:
        # Create two clean pending task tickets and one flagged ticket
        t1 = write(arch, 'post', '/api/tasks', {'project_id': pid, 'title': 'Clean task alpha'}).json()['ticket_id']
        t2 = write(arch, 'post', '/api/tasks', {'project_id': pid, 'title': 'Clean task beta'}).json()['ticket_id']
        t3 = write(arch, 'post', '/api/tasks', {'project_id': pid, 'title': 'Flagged task gamma'}).json()['ticket_id']

        # Mark t3 with a blocking duplicate warning flag
        with SessionLocal() as db:
            item3 = db.query(ApprovalTicketItem).filter_by(ticket_id=t3).one()
            item3.flags = ['possible_duplicate']
            db.commit()

        # Non-approver (architect) cannot batch-approve project tasks
        denied = write(arch, 'post', '/api/tickets/batch-approve-and-save', {'ticket_ids': [t1, t2]})
        assert denied.status_code == 200, denied.text
        assert denied.json()['approved_count'] == 0
        assert denied.json()['skipped_count'] == 2

        # Admin batch-approves [t1, t2, t3] -> t1 and t2 commit, t3 is skipped for individual review
        res = write(admin, 'post', '/api/tickets/batch-approve-and-save', {
            'ticket_ids': [t1, t2, t3],
            'note': 'Morning clean batch',
        })
        assert res.status_code == 200, res.text
        out = res.json()
        assert out['approved_count'] == 2
        assert [x['ticket_id'] for x in out['approved']] == [t1, t2]
        assert out['skipped_count'] == 1
        assert out['skipped'][0]['ticket_id'] == t3
        assert 'flagged' in out['skipped'][0]['reason'].lower()

        # Only t3 remains waiting in the Inbox
        waiting_ids = [t['id'] for t in admin.get('/api/tickets?waiting=true').json()]
        assert waiting_ids == [t3]
    finally:
        arch.close()
