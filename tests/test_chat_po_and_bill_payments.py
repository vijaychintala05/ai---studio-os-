"""Tests for starting and finishing Books Purchase Orders and Supplier Bill Payments from chat."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos.db import FinanceDirectBillPayment, FinancePurchaseOrder, GLAccount, Party, SessionLocal
from tests.conftest import write
from tests.test_v0914_chart_of_accounts import approve, books, chat
from tests.test_v098_universal_accounting import vendor

VENDOR = 'ABC Fictional Suppliers'


@pytest.fixture
def company(admin):
    pid, entity = books(admin)
    vendor(admin)
    return pid, entity


def _fields(reply, index=0):
    return {f['key']: f for f in reply['preview']['items'][index]['fields']}


def _post_direct_bill(admin, entity, pid, amount=500_000):
    with SessionLocal() as db:
        acc = db.scalar(select(GLAccount).where(GLAccount.entity_id == entity, GLAccount.kind == 'expense', GLAccount.posting_allowed.is_(True)))
        vendor_id = db.scalar(select(Party.id).where(Party.name == VENDOR))
        account_id = acc.id
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vendor_id, 'invoice_number': 'FICT-CHAT-INV-9',
        'bill_date': '2026-11-10', 'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': amount,
        'lines': [{'account_id': account_id, 'project_id': pid, 'description': 'Fictional Tiles', 'amount_paise': amount}],
    })
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'ok'}).status_code == 200


def test_purchase_order_from_chat_prefills_form_and_counts_po_numbers(admin, company):
    pid, _entity = company
    r = chat(admin, f'Raise a purchase order for {VENDOR} for Fictional Project A, 21000')
    assert 'started the purchase order' in r['reply']
    item = r['preview']['items'][0]
    assert item['item_type'] == 'finance_po'
    f = _fields(r)
    assert f['supplier_id']['raw'] and f['supplier_id']['display'] == VENDOR
    assert f['project_id']['raw'] == pid
    assert f['po_number']['raw'] == 'PO-0001'
    assert f['amount_paise']['raw'] == 2_100_000
    assert 'entity_id' not in f
    assert not any('MISSING required' in x for x in item['flags'])

    typed = chat(admin, f'New PO number PO-2026-5 for {VENDOR} for Fictional Project A, 1000')
    assert _fields(typed)['po_number']['raw'] == 'PO-2026-5'


def test_unfinished_po_is_completed_by_chat_and_approved(admin, company):
    pid, _entity = company
    r = chat(admin, 'Raise a purchase order for Fictional Project A')
    item = r['preview']['items'][0]
    assert any('MISSING required' in x and 'Vendor' in x and 'Order amount' in x for x in item['flags'])
    assert write(admin, 'post', f"/api/tickets/items/{item['id']}/approve").status_code == 422

    r2 = chat(admin, f'vendor {VENDOR}, po number PO-777 and amount 25000', r['session_id'])
    after = r2['preview']['items'][0]['after']
    assert (after['po_number'], after['amount_paise']) == ('PO-777', 2_500_000) and after['supplier_id']
    done = approve(admin, r2)
    assert done.status_code == 200, done.text
    with SessionLocal() as db:
        po = db.scalar(select(FinancePurchaseOrder).where(FinancePurchaseOrder.po_number == 'PO-777'))
        assert po is not None and po.amount_paise == 2_500_000 and po.project_id == pid


def test_supplier_bill_payment_from_chat_and_followup_completion(admin, company):
    pid, entity = company
    _post_direct_bill(admin, entity, pid)
    r = chat(admin, f'Pay {VENDOR} 2000 reference UTR56')
    assert 'started the payment' in r['reply']
    item = r['preview']['items'][0]
    assert item['item_type'] == 'finance_direct_bill_payment'
    f = _fields(r)
    assert f['bill_id']['raw'] and 'FICT-CHAT-INV-9' in f['bill_id']['display']
    assert f['amount_paise']['raw'] == 200_000 and f['payment_reference']['raw'] == 'UTR56'
    assert 'idempotency_key' not in f
    assert any('Paid Through' in x for x in item['flags'])
    assert write(admin, 'post', f"/api/tickets/items/{item['id']}/approve").status_code == 422

    label = f['paid_through_id']['choices'][0]['label']
    r2 = chat(admin, f'paid through {label}', r['session_id'])
    assert not any('MISSING required' in x for x in r2['preview']['items'][0]['flags'])
    done = approve(admin, r2)
    assert done.status_code == 200, done.text
    with SessionLocal() as db:
        pay = db.scalar(select(FinanceDirectBillPayment))
        assert pay is not None and (pay.amount_paise, pay.payment_reference) == (200_000, 'UTR56')


def test_payment_without_unpaid_bill_does_not_create_bill_payment_draft(admin, company):
    r = chat(admin, f'Paid 3000 to {VENDOR} by cash')
    assert not any(i['item_type'] in ('finance_payment', 'finance_direct_bill_payment') for i in (r.get('preview') or {}).get('items', []))
