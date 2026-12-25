"""Owner decision D3 (9 Dec 2026): project_milestones and time_entries are the record; the pack types are linked, not copied.

Fictional data only."""
from sqlalchemy import select

from studioos import main as M
from studioos.db import ApprovalTicketItem, SessionLocal, User
from studioos.note_routes import built_duplicate_flag
from studioos.time_models import TimeEntry
from tests.conftest import approved_form, write
from tests.test_v0100_one_graph import install
from tests.test_work_management import _make_project

PROJECT = 'Fictional Linked Villa'


def test_a_pack_milestone_that_repeats_a_built_one_is_flagged(admin):
    pid = _make_project('Fictional Linked Milestone Villa')
    assert write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Frame complete'}).status_code == 200
    with SessionLocal() as db:
        flag = built_duplicate_flag(db, 'milestone', {'project_id': pid, 'values': {'title': '  frame   COMPLETE '}})
        assert flag and 'already on the Work hub' in flag
        assert built_duplicate_flag(db, 'milestone', {'project_id': pid, 'values': {'title': 'Handover'}}) is None
        assert built_duplicate_flag(db, 'milestone', {'project_id': pid, 'values': {'title': 'Frame complete at Fictional Villa'}})   # project name left on by the reader
        assert built_duplicate_flag(db, 'milestone', {'project_id': pid + 999, 'values': {'title': 'Frame complete'}}) is None


def test_a_pack_timesheet_for_a_day_already_logged_is_flagged(admin):
    with SessionLocal() as db:
        who = db.scalar(select(User.id))
        db.add(TimeEntry(user_id=who, activity='Site visit', work_date='2026-12-01', minutes=60, status='draft'))
        db.commit()
        assert 'already logged' in built_duplicate_flag(db, 'timesheet_entry', {'values': {'employee': who, 'work_date': '2026-12-01'}})
        assert built_duplicate_flag(db, 'timesheet_entry', {'values': {'employee': who, 'work_date': '2026-12-02'}}) is None


def test_other_types_are_never_flagged(admin):
    with SessionLocal() as db:
        assert built_duplicate_flag(db, 'work_issue', {'project_id': 1, 'values': {'title': 'Frame complete'}}) is None


def test_a_milestone_drafted_in_chat_carries_the_flag_end_to_end(admin, monkeypatch):
    install(admin, 'work')
    assert approved_form(admin, 'post', '/api/projects', {'name': PROJECT, 'budget': '500000'}).status_code == 200
    pid = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == PROJECT)
    assert write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Frame complete'}).status_code == 200
    monkeypatch.setattr(M, 'extract', lambda message, projects, provider, **o: {
        'intent': 'generic_record', 'data': {'record_type': 'milestone', 'project': PROJECT, 'data': {'title': 'Frame complete'}}})
    r = write(admin, 'post', '/api/chat', {'message': f'Milestone: Frame complete at {PROJECT}', 'session_id': '', 'provider': 'openai'})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        items = [i for i in db.scalars(select(ApprovalTicketItem)) if (i.after_data or {}).get('type_key') == 'milestone']
        assert items, 'no milestone draft was made'
        assert any('already on the Work hub' in f for f in (items[0].flags or []))
