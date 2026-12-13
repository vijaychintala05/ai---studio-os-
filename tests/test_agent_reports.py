"""The agent's Books report tool: the same governed reports chat already runs, for roles that may read them.
Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from studioos import agent_reports as ar
from studioos import providers
from studioos.db import ApprovalTicket, SessionLocal, User
from tests.conftest import write
from tests.test_chat_action_dispatch import _seed_invoice
from tests.test_v018_time_app import staff


def _user(username):
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == username))


def test_only_roles_with_books_reports_get_the_tool():
    admin_tool = ar.tool_for(SimpleNamespace(role='admin'))
    assert admin_tool and admin_tool['name'] == 'books_report'
    properties = admin_tool['parameters']['properties']
    assert 'trial_balance' in properties['report']['enum']
    assert properties['action']['enum'] and 'company' in properties
    for role in ('site_engineer', 'viewer', 'architect'):
        assert ar.tool_for(SimpleNamespace(role=role)) is None, role


def test_reports_and_actions_follow_the_capability_table():
    from studioos.chat_capabilities import CAPABILITIES
    tool = ar.tool_for(SimpleNamespace(role='accounts'))
    offered = set(tool['parameters']['properties']['report']['enum'])
    known = {report for (action, report), cap in CAPABILITIES.items()
             if action in ar.ACTIONS and 'accounts' in cap['roles'] and cap['status'] in ('chat', 'page')}
    assert offered == known


def test_a_report_equals_what_the_chat_dispatcher_returns(admin):
    from studioos.chat_actions import run_ai_action
    _seed_invoice(admin, invoice_no='INV-AGENT-REPORT')
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        direct = run_ai_action(db, user, 'ledger_reports', {'report': 'trial_balance'}, 1)
        mine = ar.run(db, user, {'action': 'ledger_reports', 'report': 'trial_balance'}, 1)
    assert 'error' not in mine
    assert mine['text'] == direct['text'][:ar.MAX_TEXT] and mine['text']


def test_a_role_without_access_and_a_non_report_action_are_refused(admin):
    staff(admin, 'site.rep', 'site_engineer')
    with SessionLocal() as db:
        site = db.scalar(select(User).where(User.username == 'site.rep'))
        assert 'error' in ar.run(db, site, {'action': 'ledger_reports', 'report': 'trial_balance'}, 1)
        boss = db.scalar(select(User).where(User.username == 'admin'))
        assert 'error' in ar.run(db, boss, {'action': 'open_pdf', 'report': 'x'}, 1)
        assert 'error' in ar.run(db, boss, {'action': 'supplier_bill_draft', 'report': 'x'}, 1)


@pytest.fixture
def scripted(monkeypatch):
    replies, bodies = [], []

    def fake_post(url, headers, body):
        bodies.append(json.dumps(body))
        return replies.pop(0)

    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider, db=None: ('fictional-key', 'claude-haiku-5-5', ''))
    monkeypatch.setattr(providers, '_post_json', fake_post)
    monkeypatch.setattr(providers, '_metered_live_request', lambda name, model, body, call: call()[0])
    return replies, bodies


def test_the_agent_uses_the_report_tool_in_a_chat_turn_and_changes_nothing(admin, scripted):
    replies, bodies = scripted
    _seed_invoice(admin, invoice_no='INV-AGENT-CHAT')
    replies.append({'content': [{'type': 'tool_use', 'id': 't1', 'name': 'books_report', 'input': {
        'action': 'ledger_reports', 'report': 'trial_balance'}}]})
    replies.append({'content': [{'type': 'text', 'text': 'The trial balance is ready above.'}]})
    with SessionLocal() as db:
        before = db.query(ApprovalTicket).count()
    r = write(admin, 'post', '/api/chat', {'message': 'What does our trial balance say about cash?'})
    assert r.status_code == 200, r.text
    assert 'trial balance is ready' in r.json()['reply']
    assert '"books_report"' in bodies[0]                        # the tool was offered
    assert 'untrusted_records' in bodies[1]                     # and its result went back as data
    with SessionLocal() as db:
        assert db.query(ApprovalTicket).count() == before
