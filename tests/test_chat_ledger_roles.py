"""Chat actions whose roles are decided inside the handler (the route only says "signed in"): a person outside finance must
not get a draft, an approval request, or any amount back. Fictional data only."""
import pytest

from studioos.db import ApprovalTicket, SessionLocal
from tests.conftest import write
from tests.test_chat_actions import say
from tests.test_v018_time_app import staff

LEDGER_ASKS = (
    'show the trial balance',
    'show payables for the company',
    'draft a bank reconciliation match',
    'draft a ledger entry for 5000 from the bank',
)


@pytest.mark.parametrize('role', ('viewer', 'site_engineer', 'architect'))
def test_roles_outside_finance_get_no_ledger_draft_or_numbers(admin, role):
    person, _ = staff(admin, f'ledger.{role}.guard', role)
    try:
        with SessionLocal() as db:
            tickets_before = db.query(ApprovalTicket).count()
        for text in LEDGER_ASKS:
            reply = say(person, text)
            assert reply.get('preview') is None, f'{role} got a draft for: {text}'
            assert 'ticket' not in reply['reply'].lower(), (role, text, reply['reply'])
            assert 'balance' not in reply['reply'].lower() and 'owed' not in reply['reply'].lower(), (role, text, reply['reply'])
        with SessionLocal() as db:
            assert db.query(ApprovalTicket).count() == tickets_before, f'{role} created an approval request'
    finally:
        person.close()


OPEN_READS = (
    'show chart of accounts',
    'show my petty cash and claims',
    'show projects and tasks',
    'show pending approvals',
    'show saved views and dashboards',
    'what is the ledger balance for the bank',
)


@pytest.mark.parametrize('role', ('viewer', 'site_engineer', 'architect'))
def test_open_reads_do_not_leak_money_or_seeded_invoice(admin, role):
    from tests.test_chat_action_dispatch import _seed_invoice
    _, inv_no, _ = _seed_invoice(admin, invoice_no='INV-LEAK-99')
    person, _ = staff(admin, f'read.{role}.guard', role)
    try:
        for text in OPEN_READS:
            r = write(person, 'post', '/api/chat', {'message': text})
            if r.status_code == 403:
                # Known gap: some older intents refuse with a raw error instead of a chat sentence. Still no data.
                assert r.json() == {'detail': 'Financial access required'}, (role, text, r.text)
                continue
            assert r.status_code == 200, (role, text, r.text)
            reply = r.json()
            body = reply['reply']
            assert 'Rs.' not in body and 'INV-LEAK-99' not in body and inv_no not in body, (role, text, body)
            assert reply.get('preview') is None, (role, text)
    finally:
        person.close()
