"""When chat is missing details it asks for them; it never rejects the message.

Reported case: "Record a payment made by client" came back "Not sent: Use the expense, bill, or payment form in Books."
The AI had picked the retired tracker kind `record_payment`, and the server refused the whole turn with an error.
Fictional data only.
"""
from __future__ import annotations

import pytest

from studioos.db import ApprovalTicket, SalesReceipt, SessionLocal
from tests.conftest import write
from tests.test_chat_action_dispatch import _seed_invoice
from tests.test_v018_time_app import staff

BOOKS_MESSAGE = 'Use the expense, bill, or payment form in Books.'


def _send(client, text):
    r = write(client, 'post', '/api/chat', {'message': text})
    assert r.status_code == 200, r.text          # never "Not sent"
    return r.json()


def _tickets():
    with SessionLocal() as db:
        return db.query(ApprovalTicket).count()


def _ask_ids(reply):
    return {q['id'] for q in (reply.get('ask') or [])}


def _stub(monkeypatch, result):
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: result)


def test_ai_retired_payment_from_a_client_asks_for_the_invoice(admin, monkeypatch):
    _seed_invoice(admin, invoice_no='INV-ASK-01')
    before = _tickets()
    _stub(monkeypatch, {'intent': 'record_payment', 'data': {'amount_paise': 500000}})
    r = _send(admin, 'Please note the money the client sent for the villa')   # a phrase only the AI understands
    assert BOOKS_MESSAGE not in r['reply']
    assert 'which invoice' in r['reply'].lower()
    assert 'invoice_number' in _ask_ids(r)
    assert 'amount_paise' not in _ask_ids(r)        # the amount the AI read is kept, not asked again
    assert r.get('preview') is None
    assert _tickets() == before


def test_ai_retired_payment_with_full_details_drafts_a_client_receipt(admin, monkeypatch):
    _, inv_no, bank_name = _seed_invoice(admin, invoice_no='INV-ASK-02')
    _stub(monkeypatch, {'intent': 'record_payment', 'data': {
        'invoice_number': inv_no, 'amount_paise': 500000, 'deposit_account': bank_name,
        'reference': 'UTR-ASK-2', 'date': '2026-11-28'}})
    r = _send(admin, f'Note the client money for {inv_no}, ref UTR-ASK-2, into {bank_name}')
    item = r['preview']['items'][0]
    assert item['item_type'] == 'sales_receipt' and item['after']['amount_paise'] == 500000
    with SessionLocal() as db:
        assert db.query(SalesReceipt).count() == 0    # nothing posted before approval


def test_ai_retired_payment_to_a_supplier_asks_for_the_bill(admin, monkeypatch):
    before = _tickets()
    _stub(monkeypatch, {'intent': 'record_payment', 'data': {'amount_paise': 200000}})
    r = _send(admin, 'We need to settle what we owe the tile supplier')
    assert BOOKS_MESSAGE not in r['reply']
    assert 'which supplier bill' in r['reply'].lower()
    assert r.get('preview') is None and _tickets() == before


@pytest.mark.parametrize('role', ('architect', 'site_engineer', 'viewer'))
def test_retired_payment_rerouting_keeps_role_rules(admin, monkeypatch, role):
    _seed_invoice(admin, invoice_no=f'INV-ASK-{role[:3].upper()}')
    cli, _ = staff(admin, f'{role}.ask_pay', role)
    try:
        before = _tickets()
        _stub(monkeypatch, {'intent': 'record_payment', 'data': {'amount_paise': 500000}})
        r = _send(cli, 'Please note the money the client sent for the villa')
        assert 'does not include' in r['reply'].lower()
        assert r.get('preview') is None and not r.get('ask') and _tickets() == before
    finally:
        cli.close()


@pytest.mark.parametrize('kind', ('update_cost', 'legacy_money_action'))
def test_other_retired_kinds_ask_what_the_money_was_for(admin, monkeypatch, kind):
    before = _tickets()
    _stub(monkeypatch, {'intent': kind, 'data': {}})
    r = _send(admin, 'Change that payment')
    assert BOOKS_MESSAGE not in r['reply'] and '?' in r['reply']
    assert r.get('preview') is None and _tickets() == before


def test_a_draft_the_server_cannot_build_is_a_reply_not_an_error(admin, monkeypatch):
    before = _tickets()
    _stub(monkeypatch, {'intent': 'create_vendor', 'data': {'name': 'Fictional Tiles', 'bank_password': 'x'}})
    monkeypatch.setattr('studioos.main.sanitize_ai_data', lambda kind, data: dict(data))
    r = _send(admin, 'Add vendor Fictional Tiles')
    assert '?' in r['reply'] and r.get('preview') is None and _tickets() == before


# ---- offline (no AI) phrases ---------------------------------------------------------------------------------

@pytest.mark.parametrize('text', ('Record a payment made by client', 'received 5000 from the client',
                                  'client paid us 5000', 'Record a client payment'))
def test_offline_client_payment_without_invoice_asks(admin, text):
    _seed_invoice(admin, invoice_no='INV-ASK-OFF')
    before = _tickets()
    r = _send(admin, text)
    assert 'which invoice' in r['reply'].lower(), r['reply']
    assert 'INV-ASK-OFF' in r['reply']               # the open invoices are offered to pick from
    assert r.get('preview') is None and _tickets() == before


def test_offline_bare_payment_asks_which_direction(admin):
    r = _send(admin, 'Record a payment')
    low = r['reply'].lower()
    assert 'client' in low and 'supplier' in low and '?' in r['reply']


def test_offline_supplier_payment_without_bill_asks(admin):
    r = _send(admin, 'Pay the supplier bill')
    assert 'which supplier bill' in r['reply'].lower()


def test_offline_loose_payment_phrases_are_refused_for_roles_without_money_access(admin):
    _seed_invoice(admin, invoice_no='INV-ASK-HID')
    cli, _ = staff(admin, 'architect.ask_off', 'architect')
    try:
        for text in ('Record a payment made by client', 'Record a payment', 'Pay the supplier bill'):
            r = _send(cli, text)
            assert 'does not include' in r['reply'].lower(), (text, r['reply'])
            assert 'INV-ASK-HID' not in r['reply']
    finally:
        cli.close()


def test_loose_payment_phrases_go_to_chat_not_reports():
    from studioos.chat_actions import is_action_message
    for text in ('Record a payment made by client', 'Record a payment', 'Pay the supplier bill', 'client paid us 5000'):
        assert is_action_message(text), text


def test_offline_client_payment_with_an_inv_code_keeps_the_whole_number(admin):
    _, inv_no, bank_name = _seed_invoice(admin, invoice_no='INV-ASK-03')
    r = _send(admin, f'Client paid 5000 on {inv_no} ref UTR-ASK-3 into {bank_name}')
    item = r['preview']['items'][0]
    assert item['item_type'] == 'sales_receipt' and item['after']['amount_paise'] == 500000
