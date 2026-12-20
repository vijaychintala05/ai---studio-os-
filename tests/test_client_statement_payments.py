"""The client statement shows the payments received and marks a reversed invoice (fictional data only).

Before this, the Receipts and retainers screen listed a client's invoices and retainers but never the payments the client
made, so there was nowhere to see them or open a receipt PDF. A reversed invoice also showed with nothing owed, which
read as an invoice the client had paid."""
from __future__ import annotations

import pathlib

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_pdf_templates import approve

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _invoice(admin, entity_id, proj_id, sa, number):
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': number,
        'invoice_date': '2026-11-10', 'due_date': '2026-11-20', 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    rows = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']
    return next(i['id'] for i in rows if i['invoice_number'] == number)


def _receipt(admin, inv_id, bank_id, reference, amount):
    r = write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': amount, 'tds_paise': 0,
        'receipt_date': '2026-11-12', 'reference': reference})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])


def _propose(admin, kind, data):
    r = write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'evidence': 'Fictional test', 'data': data})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])


def test_the_statement_lists_payments_received_and_marks_a_reversed_invoice(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    paid = _invoice(admin, entity_id, proj_id, sa, 'INV-ST-PAID')
    wrong = _invoice(admin, entity_id, proj_id, sa, 'INV-ST-WRONG')
    _receipt(admin, paid, bank_id, 'NEFT-ST-1', 50_000)
    _receipt(admin, paid, bank_id, 'NEFT-ST-TWICE', 10_000)
    payments = admin.get(f'/api/sales/invoices/{paid}/payment-history').json()['rows']
    twice = next(x['id'] for x in payments if x['kind'] == 'payment' and x['reference'] == 'NEFT-ST-TWICE')
    _propose(admin, 'sales_reverse_receipt', {'receipt_id': twice, 'reason': 'Fictional receipt entered twice'})
    _propose(admin, 'sales_reverse_invoice', {'invoice_id': wrong, 'reason': 'Fictional wrong client'})

    st = admin.get(f'/api/sales/clients/{sa["client_id"]}/statement?entity_id={entity_id}').json()
    invoices = {i['invoice_number']: i for i in st['invoices']}
    assert invoices['INV-ST-WRONG']['reversed'] is True and invoices['INV-ST-WRONG']['owed_paise'] == 0
    assert invoices['INV-ST-PAID']['reversed'] is False and invoices['INV-ST-PAID']['owed_paise'] == 68_000
    assert [p['reference'] for p in st['payments']] == ['NEFT-ST-1']        # the reversed receipt is left out
    assert st['payments'][0]['invoice_number'] == 'INV-ST-PAID' and st['payments'][0]['amount_paise'] == 50_000
    assert st['received_paise'] == 50_000 and st['receivable_paise'] == 68_000
    pdf = admin.get(f"/api/sales/receipts/{st['payments'][0]['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'


def test_the_statement_screen_shows_payments_received_with_receipt_pdfs():
    js = (STATIC / 'sales.js').read_text()
    assert 'Payments received' in js and '/api/sales/receipts/${Number(row.id)}/pdf' in js
    assert "pill('Reversed', 'gray')" in js
