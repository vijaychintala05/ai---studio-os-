"""PR C acceptance probes: an AI-prepared expense must never post before approval, and repeated, retried or
simultaneous approvals must never create a second transaction. Scripted model, fictional data only."""
from __future__ import annotations

import threading

import pytest
from sqlalchemy import func, select

from studioos.db import ApprovalTicketItem, FinanceExpense, GLJournal, SessionLocal
from tests.conftest import write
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
