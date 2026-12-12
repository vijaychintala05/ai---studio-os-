"""The voucher and remittance advice on the supplier page open the payment they belong to (fictional data only).

Direct-bill payments, purchase-order bank payments and purchase-order cash payments are numbered separately. Before
this, the supplier page linked every payment's PDFs without saying its kind, so a purchase-order payment opened the
direct-bill payment with the same number (another supplier's, or nothing), and a cash payment could never be opened
because the server looked for a bank payment first. Payments on purchase-order bills also had no Reverse button."""
from __future__ import annotations

import pytest
from reportlab import rl_config

from .test_money_document_dates import bill_data, draft
from .test_v0913_finance_assurance import _start
from .test_v098_universal_accounting import save


@pytest.fixture(autouse=True)
def _readable_pdfs(monkeypatch):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)


def _pay(admin, entity, bill, kind, reference):
    source = next(row for row in admin.get(f'/api/finance-ledger/paid-through/{entity}').json() if row['kind'] == kind)
    r = draft(admin, 'finance_payment', {
        'bill_id': bill, 'paid_through_id': source['id'], 'amount_paise': 100_000, 'payment_date': '2026-08-31',
        'idempotency_key': f'fict-{reference}', 'payment_reference': reference})
    assert r.status_code == 200, r.text
    return save(admin, r.json())['id']


def _text(response):
    assert response.status_code == 200, response.text
    return response.content.decode('latin-1')


def test_bank_and_cash_payments_on_a_purchase_order_bill_open_their_own_pdfs(admin):
    _, supplier, entity, po, _, _ = _start(admin)
    bill = save(admin, draft(admin, 'finance_bill', bill_data(po)).json())['id']
    bank_id = _pay(admin, entity, bill, 'bank', 'FICT-KIND-BANK')
    cash_id = _pay(admin, entity, bill, 'cash', 'FICT-KIND-CASH')

    rows = {p['reference']: p for p in admin.get(f'/api/books/parties/{supplier}').json()['payments']}
    assert rows['FICT-KIND-BANK']['pdf_kind'] == 'po' and rows['FICT-KIND-BANK']['id'] == bank_id
    assert rows['FICT-KIND-CASH']['pdf_kind'] == 'po_cash' and rows['FICT-KIND-CASH']['id'] == cash_id

    bank_pdf = _text(admin.get(f'/api/books/payments/{bank_id}/pdf?kind=po'))
    cash_pdf = _text(admin.get(f'/api/books/payments/{cash_id}/pdf?kind=po_cash'))
    letter = _text(admin.get(f'/api/books/payments/{cash_id}/remittance.pdf?kind=po_cash'))
    assert 'FICT-KIND-BANK' in bank_pdf and 'FICT-KIND-CASH' not in bank_pdf
    assert 'FICT-KIND-CASH' in cash_pdf and 'FICT-KIND-BANK' not in cash_pdf
    assert 'FICT-KIND-CASH' in letter
    # There is no direct-bill payment, so the old link (no kind, read as direct) finds nothing.
    assert admin.get(f'/api/books/payments/{bank_id}/pdf').status_code == 404
    assert admin.get(f'/api/books/payments/{bank_id}/pdf?kind=other').status_code == 422


def test_a_cash_payment_on_a_purchase_order_bill_can_be_reversed_as_the_page_drafts_it(admin):
    _, supplier, entity, po, _, _ = _start(admin)
    bill = save(admin, draft(admin, 'finance_bill', bill_data(po)).json())['id']
    cash_id = _pay(admin, entity, bill, 'cash', 'FICT-KIND-REV')
    r = draft(admin, 'finance_reverse_payment', {'cash_payment_id': cash_id, 'reason': 'Fictional wrong cash box'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    after = admin.get(f'/api/books/parties/{supplier}').json()
    assert all(p['reference'] != 'FICT-KIND-REV' for p in after['payments'])
    assert after['owed_paise'] == 5_000_000
