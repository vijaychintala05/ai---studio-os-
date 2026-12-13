"""The client statement gives an opening balance, each item with the balance after it, and a closing balance for a
period, like Zoho's statement of account (fictional data only).

Before this, the From and To dates on the Customer statement only hid rows. The figures at the top stayed the
all-time totals, nothing said what the client owed when the period began, and no row showed the running balance, so
the statement could not be sent to a client for one month."""
from __future__ import annotations

import pathlib

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_pdf_templates import approve

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _invoice(admin, entity_id, proj_id, sa, number, day):
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': number,
        'invoice_date': day, 'due_date': day, 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    rows = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']
    return next(i['id'] for i in rows if i['invoice_number'] == number)


def _receipt(admin, inv_id, bank_id, reference, amount, day):
    r = write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': amount, 'tds_paise': 0,
        'receipt_date': day, 'reference': reference})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])


def _setup(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    first = _invoice(admin, entity_id, proj_id, sa, 'INV-AC-1', '2026-11-01')
    _receipt(admin, first, bank_id, 'NEFT-AC-1', 50_000, '2026-11-05')
    second = _invoice(admin, entity_id, proj_id, sa, 'INV-AC-2', '2026-11-20')
    _receipt(admin, second, bank_id, 'NEFT-AC-2', 20_000, '2026-11-22')
    wrong = _invoice(admin, entity_id, proj_id, sa, 'INV-AC-WRONG', '2026-11-18')
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_reverse_invoice', 'evidence': 'Fictional test',
                                                         'data': {'invoice_id': wrong, 'reason': 'Fictional wrong client'}})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    return entity_id, sa['client_id']


def test_a_period_gives_the_opening_balance_running_balance_and_closing_balance(admin):
    entity_id, client_id = _setup(admin)
    url = f'/api/sales/clients/{client_id}/statement?entity_id={entity_id}'

    whole = admin.get(url).json()
    account = whole['account']
    assert account['opening_balance_paise'] == 0
    assert [(r['kind'], r['reference'], r['balance_paise']) for r in account['activity']] == [
        ('invoice', 'INV-AC-1', 118_000), ('payment', 'NEFT-AC-1', 68_000),
        ('invoice', 'INV-AC-2', 186_000), ('payment', 'NEFT-AC-2', 166_000)]     # the reversed invoice is left out
    assert account['closing_balance_paise'] == whole['balance_due_paise'] == 166_000

    period = admin.get(url + '&date_from=2026-11-15&date_to=2026-11-21').json()['account']
    assert period['opening_balance_paise'] == 68_000                              # owed when the period began
    assert [(r['reference'], r['balance_paise']) for r in period['activity']] == [('INV-AC-2', 186_000)]
    assert period['invoiced_paise'] == 118_000 and period['credited_paise'] == 0
    assert period['closing_balance_paise'] == 186_000

    quiet = admin.get(url + '&date_from=2026-12-01').json()['account']
    assert quiet['activity'] == [] and quiet['opening_balance_paise'] == quiet['closing_balance_paise'] == 166_000


def test_a_bad_period_is_refused_in_plain_words(admin):
    entity_id, client_id = _setup(admin)
    url = f'/api/sales/clients/{client_id}/statement?entity_id={entity_id}'
    bad = admin.get(url + '&date_from=2026-11-31')
    assert bad.status_code == 422 and 'From date must be a real day' in bad.json()['detail']
    backwards = admin.get(url + '&date_from=2026-11-20&date_to=2026-11-01')
    assert backwards.status_code == 422 and 'on or before the To date' in backwards.json()['detail']


def test_the_statement_screen_loads_the_period_and_shows_the_running_balance():
    js = (STATIC / 'sales.js').read_text()
    assert "params.set('date_from'" in js and "params.set('date_to'" in js and 'salesStatementUrl(book, clientId)' in js
    assert 'Opening balance' in js and 'Closing balance' in js and 'balance_paise' in js


def test_the_statement_pdf_for_a_period_lists_the_account(admin, monkeypatch):
    entity_id, client_id = _setup(admin)
    seen = {}
    import studioos.pdf_designs as designs
    real = designs._cs_account

    def spy(d, look):
        seen['account'] = d.get('account')
        return real(d, look)
    monkeypatch.setattr(designs, '_cs_account', spy)
    pdf = admin.get(f'/api/sales/clients/{client_id}/statement.pdf?entity_id={entity_id}&date_from=2026-11-15')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'
    assert seen['account']['opening_balance_paise'] == 68_000 and seen['account']['closing_balance_paise'] == 166_000
    assert admin.get(f'/api/sales/clients/{client_id}/statement.pdf?entity_id={entity_id}&date_to=nope').status_code == 422
