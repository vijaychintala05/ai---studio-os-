"""PR C acceptance probes: an AI-prepared expense must never post before approval, and repeated, retried or
simultaneous approvals must never create a second transaction. Scripted model, fictional data only."""
from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from studioos.main import app

import pytest
from sqlalchemy import func, select

from studioos.db import ApprovalTicketItem, FinanceExpense, GLJournal, SessionLocal
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets  # noqa: F401
from tests.test_agent_work_notes import _lake_house, _login, _text, drafts, model  # noqa: F401
from tests.test_chat_v2_pilot_flows import (  # noqa: F401
    _ask, _call, _chat_v2_on, _expense_args, one_company, world,
)


def _money_rows():
    with SessionLocal() as db:
        return (db.scalar(select(func.count()).select_from(FinanceExpense)),
                db.scalar(select(func.count()).select_from(GLJournal)))


def _site_draft(admin, model):
    project_id, _ = _lake_house()
    replies, _ = model
    site = _login('site.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    out = _ask(site, 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    return out


def test_expense_does_not_post_before_approval_and_repeated_approval_posts_once(admin, one_company, model, drafts):  # noqa: F811
    before = _money_rows()
    out = _site_draft(admin, model)
    assert _money_rows() == before                                   # a draft posts nothing
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, out['item_id']).ticket_id
    results = [write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {}) for _ in range(3)]
    after_first = _money_rows()
    assert after_first[0] == before[0] + 1, [r.text for r in results]
    assert after_first[1] >= before[1] + 1
    # Retrying (button pressed again, refresh, dropped connection) must not post again.
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert _money_rows() == after_first, again.text


def test_simultaneous_approvals_post_once(admin, one_company, model, drafts):  # noqa: F811
    before = _money_rows()
    out = _site_draft(admin, model)
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, out['item_id']).ticket_id
    codes = []

    def go():
        codes.append(write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {}).status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert _money_rows()[0] == before[0] + 1, codes


def test_rejected_draft_cannot_be_approved_later_and_posts_nothing(admin, one_company, model, drafts):  # noqa: F811
    before = _money_rows()
    out = _site_draft(admin, model)
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, out['item_id']).ticket_id
    r = write(admin, 'post', f"/api/tickets/items/{out['item_id']}/reject", {'reason': 'Fictional: wrong amount'})
    assert r.status_code == 200, r.text
    late = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert _money_rows() == before, late.text


def test_the_person_who_prepared_an_expense_cannot_approve_it_themselves(admin, one_company, model, drafts):  # noqa: F811
    before = _money_rows()
    out = _site_draft(admin, model)
    site = _login('site.dw')
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, out['item_id']).ticket_id
    r = write(site, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert r.status_code in (400, 403, 404, 409), r.text
    draft = write(site, 'post', f"/api/ai/drafts/{out['drafts'][0]['draft_id']}/approve", {'version': 1})
    assert draft.status_code in (400, 403, 404, 409), draft.text
    assert _money_rows() == before


def test_automation_is_off_by_default_and_concurrent_workers_deliver_one_card(admin, monkeypatch):
    """Proactive checks stay disabled until the server gate and the owner's switch are both on. Two workers (or a repeated
    event) handling the same window deliver one marker, and no business table changes."""
    from datetime import datetime

    from studioos import chat_alerts, chat_automations as auto
    from studioos.db import Project, SummaryDelivery, Task

    local = datetime(2027, 1, 14, 9, 5)
    owner = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.delenv('STUDIOOS_CHAT_AUTOMATIONS', raising=False)
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    assert auto.tick(local) == []                                    # server gate off: nothing runs

    for env in ('STUDIOOS_CHAT_AUTOMATIONS', 'STUDIOOS_CHAT_LEAVE_CONFLICTS'):
        monkeypatch.setenv(env, 'true')
    assert write(admin, 'put', '/api/settings/all/chat_brief_owner_id', {'value': owner}).status_code == 200
    assert auto.tick(local) == []                                    # owner's switch still paused by default

    assert write(admin, 'put', '/api/settings/all/chat_auto_leave_paused', {'value': False}).status_code == 200
    monkeypatch.setattr(chat_alerts, '_approved_leave_conflicts', lambda *a: {'key': 'approved_leave_conflicts', 'text': 'Fictional conflict'})

    def counts():
        with SessionLocal() as db:
            return (db.scalar(select(func.count()).select_from(SummaryDelivery)),
                    db.scalar(select(func.count()).select_from(Project)), db.scalar(select(func.count()).select_from(Task)))

    before = counts()
    outcomes = []

    def worker():
        outcomes.extend(r['outcome'] for r in auto.tick(local))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    after = counts()
    assert after[0] == before[0] + 1, outcomes                       # one delivery marker, not four
    assert after[1:] == before[1:]                                   # automation wrote no business record
    assert outcomes.count('ok') == 1, outcomes


# ---------------------------------------------------------------------------------------------------------------------
# Workflow parity: the same fictional site expense through the regular screen route and through Ask Studio.
# ---------------------------------------------------------------------------------------------------------------------

def _posted(expense_id):
    from studioos.db import GLLine
    with SessionLocal() as db:
        e = db.get(FinanceExpense, expense_id)
        lines = db.scalars(select(GLLine).where(GLLine.journal_id == e.journal_id)).all()
        shape = {c: getattr(e, c) for c in ('entity_id', 'date', 'paid_through_id', 'expense_account_id', 'amount_paise',
                                            'project_id', 'category_id', 'billable', 'tax_mode', 'tax_paise', 'submitted_by_id')}
        shape['journal'] = sorted((l.account_id, l.side, l.amount_paise, l.project_id) for l in lines)
        return shape


def test_site_expense_through_the_screen_and_through_chat_saves_the_same_record(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    site = _login('site.dw')

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
        assert r.status_code == 200, r.text
        return r.json()['committed_records'][0]['id']

    screen = write(site, 'post', '/api/site-expenses', {
        'project_id': project_id, 'title': 'Fictional screen cement', 'amount': '2500.00', 'personal_payment': True,
        'suggested_vendor_name': 'Fictional Hardware Shop', 'request_key': 'screen-parity-0001'})
    assert screen.status_code == 200, screen.text
    screen_expense = approve(screen.json()['ticket_id'])

    chat = _site_draft(admin, model)
    with SessionLocal() as db:
        chat_ticket = db.get(ApprovalTicketItem, chat['item_id']).ticket_id
    chat_expense = approve(chat_ticket)

    assert _posted(screen_expense) == _posted(chat_expense)
    # Retrying either approval changes nothing.
    count = _money_rows()
    write(admin, 'post', f'/api/tickets/{chat_ticket}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    write(admin, 'post', f"/api/tickets/{screen.json()['ticket_id']}/approve-and-save", {'confirmed': ['duplicate', 'amount']})
    assert _money_rows() == count


def test_task_through_the_screen_and_through_chat_saves_the_same_record(admin, world, model, drafts):  # noqa: F811
    from studioos.db import Task
    from tests.test_agent_work_notes import _tool

    project_id, _ = _lake_house()
    replies, _bodies = model

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
        assert r.status_code == 200, r.text
        return r.json()['committed_records'][0]['id']

    fields = {'project_id': project_id, 'assignee': 'Ravi Fict', 'due_date': '2027-02-01', 'priority': 'High',
              'description': 'Fictional parity task'}
    screen = write(admin, 'post', '/api/tasks', {**fields, 'title': 'Fictional screen parity task'})
    assert screen.status_code == 200, screen.text
    screen_id = approve(screen.json()['ticket_id'])

    replies.append({'content': [{'type': 'tool_use', 'id': 't0', 'name': 'open_form', 'input': {'forms': ['timer_and_work_propose']}}]})
    replies.append({'content': [_tool({'operation': 'create_task', 'title': 'Fictional chat parity task', **fields})]})
    replies.append(_text('Task drafted for approval.'))
    before = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'Add a high priority task for Ravi Fict on the Lake House due 1 Feb 2027.'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id'), r.json()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Task).where(Task.title == 'Fictional chat parity task')) == 0
        ticket_id = db.get(ApprovalTicketItem, r.json()['item_id']).ticket_id
    chat_id = approve(ticket_id)

    cols = ('project_id', 'assignee', 'due_date', 'priority', 'description', 'status', 'task_type', 'review_requirement')
    with SessionLocal() as db:
        a, b = db.get(Task, screen_id), db.get(Task, chat_id)
        assert {c: getattr(a, c) for c in cols} == {c: getattr(b, c) for c in cols}
    count = _money_rows()
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Task).where(Task.title == 'Fictional chat parity task')) == 1, again.text


def test_expired_session_and_removed_access_cannot_use_chat_or_drafts(admin, one_company, model, drafts):  # noqa: F811
    from studioos.db import User

    out = _site_draft(admin, model)
    draft_id = out['drafts'][0]['draft_id']
    site = _login('site.dw')
    assert site.get(f'/api/ai/drafts/{draft_id}').status_code in (200, 404)
    # Session ends: every chat and draft route refuses, and nothing is saved.
    before = _money_rows()
    anon = TestClient(app)
    for method, url, body in (('post', '/api/chat', {'message': 'add an expense of 100'}),
                              ('post', f'/api/ai/drafts/{draft_id}/approve', {'version': 1}),
                              ('post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {}})):
        r = getattr(anon, method)(url, json=body)
        assert r.status_code in (401, 403), (url, r.status_code)
    # Account switched off after the draft: the old session no longer works.
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == 'site.dw')).active = False
        db.commit()
    r = write(site, 'post', '/api/chat', {'message': 'add an expense of 100'})
    assert r.status_code in (401, 403), r.text
    assert site.get(f'/api/ai/drafts/{draft_id}').status_code in (401, 403, 404)
    assert _money_rows() == before


def test_draft_survives_an_application_restart_and_posts_once_afterwards(admin, one_company, model, drafts):  # noqa: F811
    """A restart drops every connection and in-memory object. The draft lives in the database, so it is still waiting for
    approval afterwards, and approving it twice still posts once."""
    from studioos.db import engine

    before = _money_rows()
    out = _site_draft(admin, model)
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, out['item_id']).ticket_id
    engine.dispose()                                          # connection pool gone, as after a restart
    fresh = TestClient(app)                                   # a new client with no session cookies
    login = fresh.post('/api/auth/login', json={'username': 'admin', 'password': 'stage1-test-password-very-long'})
    assert login.status_code == 200, login.text
    assert fresh.get(f"/api/ai/drafts/{out['drafts'][0]['draft_id']}").status_code in (200, 404)
    assert _money_rows() == before                            # still nothing posted
    first = write(fresh, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert first.status_code == 200, first.text
    posted = _money_rows()
    assert posted[0] == before[0] + 1
    write(fresh, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {})
    assert _money_rows() == posted
