"""Work Management Suite tests: milestones, capacity board, drawing revisions (send_for_revision +
person selector validation), RFIs & submittals, BOQ quantity progress (integer paise), task due-date
filter & CSV export, leave/holiday requests, and ontology/taxonomy exposure. Fictional data only."""
from __future__ import annotations

from datetime import date, timedelta

from studioos.db import Project, SessionLocal, Task, User
from studioos.ontology_context import build_ai_context
from tests.conftest import write
from tests.test_v018_time_app import staff


def _make_project(name='Fictional Villa WorkMgmt'):
    with SessionLocal() as db:
        p = Project(name=name, client='Fictional Client', location='Hyderabad', stage='design')
        db.add(p)
        db.commit()
        db.refresh(p)
        return p.id


def test_options_and_ontology_taxonomy(admin):
    r = admin.get('/api/work-mgmt/options')
    assert r.status_code == 200, r.text
    body = r.json()
    assert 'people' in body and len(body['people']) >= 1
    tax = body['taxonomy']
    assert 'Architecture' in tax['drawing_disciplines']
    assert 'revision_requested' in tax['drawing_statuses']
    assert 'sqft' in tax['boq_units']

    with SessionLocal() as db:
        boss = db.query(User).filter_by(username='admin').one()
        ctx = build_ai_context(db, boss)
        for key in ('drawing_disciplines', 'drawing_statuses', 'milestone_statuses', 'rfi_kinds', 'boq_units', 'leave_kinds'):
            assert ctx.get(key), key


def test_drawing_send_for_revision_requires_assignee_and_saves_person(admin):
    pid = _make_project('Fictional Drawing Project')
    arch, _ = staff(admin, 'arch.wm_drw', 'architect')
    viewer, _ = staff(admin, 'viewer.wm_drw', 'viewer')
    try:
        with SessionLocal() as db:
            arch_id = db.query(User).filter_by(username='arch.wm_drw').one().id

        # 1. Ticking send_for_revision without selecting a person -> 422
        bad = write(admin, 'post', '/api/work-mgmt/drawings', {
            'project_id': pid, 'drawing_no': 'A-101', 'title': 'Ground Floor Plan',
            'discipline': 'Architecture', 'revision': 'R0', 'send_for_revision': True,
        })
        assert bad.status_code == 422
        assert 'select a person' in bad.text.lower()

        # 2. Ticking send_for_revision with a valid person -> 200, status='revision_requested'
        ok = write(admin, 'post', '/api/work-mgmt/drawings', {
            'project_id': pid, 'drawing_no': 'A-101', 'title': 'Ground Floor Plan',
            'discipline': 'Architecture', 'revision': 'R0',
            'send_for_revision': True, 'revision_assignee_id': arch_id,
            'notes': 'Update kitchen window width',
        })
        assert ok.status_code == 200, ok.text
        drw = ok.json()['drawing']
        assert drw['send_for_revision'] is True
        assert drw['status'] == 'revision_requested'
        assert drw['revision_assignee_id'] == arch_id
        assert drw['revision_assignee_name']

        # 3. Viewer cannot create drawings
        forb = write(viewer, 'post', '/api/work-mgmt/drawings', {
            'project_id': pid, 'drawing_no': 'A-102', 'title': 'Section',
        })
        assert forb.status_code == 403
    finally:
        arch.close()
        viewer.close()


def test_milestones_capacity_rfi_boq_tasks_and_leave(admin):
    pid = _make_project('Fictional Schedule Project')
    # Milestone
    ms = write(admin, 'post', '/api/work-mgmt/milestones', {
        'project_id': pid, 'title': 'Schematic Design Sign-off', 'phase': 'Design',
        'start_date': '2026-12-01', 'target_date': '2026-12-15', 'status': 'in_progress', 'progress_pct': 40,
    })
    assert ms.status_code == 200, ms.text
    assert ms.json()['milestone']['progress_pct'] == 40
    assert len(admin.get(f'/api/work-mgmt/milestones?project_id={pid}').json()['milestones']) == 1

    # Capacity board
    cap = admin.get('/api/work-mgmt/capacity')
    assert cap.status_code == 200 and len(cap.json()['capacity']) >= 1

    # RFI & BOQ (integer paise)
    rfi = write(admin, 'post', '/api/work-mgmt/rfis', {
        'project_id': pid, 'rfi_no': 'RFI-001', 'kind': 'rfi', 'title': 'Confirm lintel level',
    })
    assert rfi.status_code == 200, rfi.text
    boq = write(admin, 'post', '/api/work-mgmt/boq', {
        'project_id': pid, 'item_code': 'FLR-01', 'description': 'Marble flooring',
        'unit': 'sqft', 'planned_qty': 1000, 'completed_qty': 250, 'rate_paise': 45000,
    })
    assert boq.status_code == 200, boq.text
    assert boq.json()['boq_item']['rate_paise'] == 45000

    # Tasks due-within-7-days + CSV export
    due_soon = (date.today() + timedelta(days=3)).isoformat()
    due_far = (date.today() + timedelta(days=30)).isoformat()
    with SessionLocal() as db:
        db.add(Task(project_id=pid, title='Soon task', assignee='admin', due_date=due_soon, status='open'))
        db.add(Task(project_id=pid, title='Far task', assignee='admin', due_date=due_far, status='open'))
        db.commit()
    t7 = admin.get('/api/work-mgmt/tasks?due_within_days=7').json()['tasks']
    assert any(t['title'] == 'Soon task' for t in t7)
    assert not any(t['title'] == 'Far task' for t in t7)
    csv_r = admin.get('/api/work-mgmt/tasks/export.csv?due_within_days=7')
    assert csv_r.status_code == 200 and 'Soon task' in csv_r.text

    # Leave request + approval
    lv = write(admin, 'post', '/api/work-mgmt/leave', {
        'kind': 'leave', 'from_date': '2026-12-20', 'to_date': '2026-12-22', 'reason': 'Family event',
    })
    assert lv.status_code == 200, lv.text
    lid = lv.json()['leave']['id']
    rev = write(admin, 'patch', f'/api/work-mgmt/leave/{lid}', {'status': 'approved'})
    assert rev.status_code == 200 and rev.json()['leave']['status'] == 'approved'
