"""PR C round 3: more screen-versus-chat parity (project and leave), scripted model, fictional data only."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from studioos.db import ApprovalTicketItem, Project, SessionLocal
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.test_agent_work_notes import _text, _tool, drafts, model  # noqa: F401
from tests.test_people_leave import Y, ask, decide, monday, team  # noqa: F401
from tests.test_data_workspace import world  # noqa: F401


def _call(name, args, call_id='c1'):
    return {'content': [{'type': 'tool_use', 'id': call_id, 'name': name, 'input': args}]}


def test_leave_through_the_screen_and_through_chat_saves_the_same_record(admin, team, model, drafts):  # noqa: F811
    site, manager = team['site'], team['manager']
    replies, _ = model
    a, b = monday(Y, 3), monday(Y, 5)

    screen = ask(site, 'Casual', a, a + dt.timedelta(days=1), reason='Fictional family function')
    assert screen.status_code == 200, screen.text

    replies.append(_call('open_form', {'forms': ['people_leave_draft']}, 'o1'))
    replies.append(_call('propose_people_leave_draft', {
        'operation': 'request_leave', 'leave_type': 'Casual', 'from_date': b.isoformat(),
        'to_date': (b + dt.timedelta(days=1)).isoformat(), 'reason': 'Fictional family function'}, 'p1'))
    replies.append(_text('Leave drafted for approval.'))
    r = write(site, 'post', '/api/chat', {'message': 'I need two days casual leave'})
    assert r.status_code == 200, r.text
    item_id = r.json().get('item_id')
    assert item_id, r.json()
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, item_id).ticket_id
        pending_after_draft = db.scalars(select(LeaveRequest).where(LeaveRequest.from_date == b.isoformat())).all()
    for row in pending_after_draft:
        assert row.status != 'approved'                     # a draft never counts as granted leave

    assert decide(manager, screen.json()['ticket_id']).status_code == 200
    assert decide(manager, ticket_id).status_code == 200
    with SessionLocal() as db:
        rows = db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == team['site_id']).order_by(LeaveRequest.from_date)).all()
        assert len(rows) == 2
        shape = [(r.status, r.leave_type, r.kind, r.reviewed_by, r.reason, r.half_day,
                  (dt.date.fromisoformat(r.to_date) - dt.date.fromisoformat(r.from_date)).days) for r in rows]
        assert shape[0] == shape[1], shape
    # Repeating the approval does not add leave.
    decide(manager, ticket_id)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(LeaveRequest).where(LeaveRequest.user_id == team['site_id'])) == 2


def test_project_through_the_screen_and_through_chat_saves_the_same_record(admin, world, model, drafts):  # noqa: F811
    replies, _ = model

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
        assert r.status_code == 200, r.text

    screen = write(admin, 'post', '/api/projects', {'name': 'Fictional Screen Parity House', 'location': 'Fictional Lane 1',
                                                   'stage': ''})
    assert screen.status_code == 200, screen.text
    approve(screen.json()['ticket_id'])

    replies.append(_call('open_form', {'forms': ['project_and_work_manage']}, 'o1'))
    replies.append(_call('propose_project_and_work_manage', {
        'operation': 'create_project', 'name': 'Fictional Chat Parity House', 'location': 'Fictional Lane 1'}, 'p1'))
    replies.append(_text('Project drafted for approval.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Create a project Fictional Chat Parity House at Fictional Lane 1'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id'), r.json()
    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.name == 'Fictional Chat Parity House')) is None   # not before approval
        ticket_id = db.get(ApprovalTicketItem, r.json()['item_id']).ticket_id
    approve(ticket_id)
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
    assert again.status_code == 409, again.text              # a repeated approval is refused: "Already saved"
    cols = ('location', 'stage', 'company_id', 'client_id')
    with SessionLocal() as db:
        a = db.scalar(select(Project).where(Project.name == 'Fictional Screen Parity House'))
        rows = db.scalars(select(Project).where(Project.name == 'Fictional Chat Parity House')).all()
        assert len(rows) == 1
        assert {c: getattr(a, c) for c in cols} == {c: getattr(rows[0], c) for c in cols}
