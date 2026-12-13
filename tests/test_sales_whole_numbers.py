"""Quantities, rates and paise sent through the chat or the general proposal route must be whole numbers.

Before v88 the Sales forms refused 2.5, but a draft made by the chat or sent to POST /api/universal/proposals skipped
that check: 2.5 was cut to 2 without a word (the invoice came out for less than was asked), 'abc' showed a raw Python
error, and a list crashed the server. Fictional data only."""
import pytest

from studioos.db import GLAccount, Party, SessionLocal
from studioos.number_input import whole_number
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _propose(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _approve(admin, r):
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text


@pytest.fixture
def books(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        adv = GLAccount(entity_id=entity_id, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        db.add(adv)
        db.commit()
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        sa.update(entity_id=entity_id, project_id=proj_id, bank_id=bank.id, adv_acc_id=adv.id)
    return sa


def _invoice(b, number, quantity=1, rate=100_000):
    return {'entity_id': b['entity_id'], 'client_id': b['client_id'], 'project_id': b['project_id'],
            'invoice_number': number, 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
            'supply_type': 'intra', 'ar_account_id': b['ar_id'],
            'cgst_account_id': b['cgst_id'], 'sgst_account_id': b['sgst_id'],
            'lines': [{'income_account_id': b['rev_id'], 'description': 'Design milestone',
                       'quantity': quantity, 'rate_paise': rate, 'tax_rate_bps': 1800}]}


# Since v88 a quantity may have up to three decimals (2.5 sq ft); anything else is still refused in plain words.
@pytest.mark.parametrize('bad,message', [
    (2.5001, 'Line 1: quantity can have at most three digits after the decimal point.'),
    ('abc', 'Line 1: quantity must be a number, such as 3 or 2.5.'),
    ([1], 'Line 1: quantity must be a number, such as 3 or 2.5.'),
    (True, 'Line 1: quantity must be a number, such as 3 or 2.5.'),
])
def test_an_invoice_line_quantity_must_be_a_plain_number(admin, books, bad, message):
    r = _propose(admin, 'sales_invoice', _invoice(books, 'INV-WHOLE-Q', quantity=bad))
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == message


def test_an_invoice_line_rate_must_be_whole_paise(admin, books):
    r = _propose(admin, 'sales_invoice', _invoice(books, 'INV-WHOLE-R', rate=100_000.5))
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'Line 1: rate (paise) must be a whole number.'


def test_whole_numbers_written_as_text_or_3_point_0_still_work(admin, books):
    r = _propose(admin, 'sales_invoice', _invoice(books, 'INV-WHOLE-OK', quantity='2', rate=100_000.0))
    assert r.status_code == 200, r.text
    assert '₹2,360.00' in r.json()['accounting_preview']['summary']      # 2 x ₹1,000 + 18% GST, nothing cut


def test_a_quote_line_quantity_must_be_a_plain_number(admin, books):
    r = _propose(admin, 'sales_quote', {
        'entity_id': books['entity_id'], 'client_id': books['client_id'], 'project_id': books['project_id'],
        'quote_number': 'QT-WHOLE', 'quote_date': '2026-11-10', 'valid_until': '2026-12-10',
        'lines': [{'description': 'Consultancy', 'quantity': 1.5001, 'rate_paise': 500_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'Line 1: quantity can have at most three digits after the decimal point.'


def test_receipt_advance_and_allocation_amounts_must_be_whole_paise(admin, books):
    _approve(admin, _propose(admin, 'sales_invoice', _invoice(books, 'INV-WHOLE-RCPT')))
    inv_id = admin.get(f'/api/sales/invoices?entity_id={books["entity_id"]}').json()['invoices'][0]['id']
    r = _propose(admin, 'sales_receipt', {'invoice_id': inv_id, 'deposit_account_id': books['bank_id'],
                                          'amount_paise': 50_000.7, 'receipt_date': '2026-11-12', 'reference': 'NEFT-1'})
    assert r.status_code == 422 and r.json()['detail'] == 'Amount received (paise) must be a whole number.', r.text
    r = _propose(admin, 'sales_receipt', {'invoice_id': inv_id, 'deposit_account_id': books['bank_id'],
                                          'amount_paise': 50_000, 'tds_paise': 'ten', 'receipt_date': '2026-11-12', 'reference': 'NEFT-1'})
    assert r.status_code == 422 and r.json()['detail'] == 'TDS (paise) must be a whole number.', r.text
    r = _propose(admin, 'sales_advance', {'entity_id': books['entity_id'], 'client_id': books['client_id'],
                                          'project_id': books['project_id'], 'deposit_account_id': books['bank_id'],
                                          'advance_account_id': books['adv_acc_id'], 'amount_paise': 99.9,
                                          'receipt_date': '2026-11-05', 'reference': 'RET-1', 'idempotency_key': 'fictional-adv-1'})
    assert r.status_code == 422 and r.json()['detail'] == 'Advance amount (paise) must be a whole number.', r.text
    _approve(admin, _propose(admin, 'sales_advance', {'entity_id': books['entity_id'], 'client_id': books['client_id'],
                                                      'project_id': books['project_id'], 'deposit_account_id': books['bank_id'],
                                                      'advance_account_id': books['adv_acc_id'], 'amount_paise': 10_000,
                                                      'receipt_date': '2026-11-05', 'reference': 'RET-1', 'idempotency_key': 'fictional-adv-1'}))
    adv_id = admin.get(f'/api/sales/clients/{books["client_id"]}/statement').json()['advances'][0]['id']
    r = _propose(admin, 'sales_allocate_advance', {'advance_id': adv_id, 'invoice_id': inv_id,
                                                   'amount_paise': 5_000.25, 'allocation_date': '2026-11-11'})
    assert r.status_code == 422 and r.json()['detail'] == 'Amount to apply (paise) must be a whole number.', r.text


def test_credit_note_amounts_must_be_whole_paise(admin, books):
    base = {'entity_id': books['entity_id'], 'client_id': books['client_id'], 'project_id': books['project_id'],
            'note_number': 'CN-WHOLE', 'note_date': '2026-11-20', 'ar_account_id': books['ar_id'],
            'income_account_id': books['rev_id'], 'tax_account_id': books['cgst_id'],
            'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional goodwill credit'}
    r = _propose(admin, 'sales_credit_note', {**base, 'taxable_paise': 10_000.5})
    assert r.status_code == 422 and r.json()['detail'] == 'Taxable amount (paise) must be a whole number.', r.text
    r = _propose(admin, 'sales_credit_note', {**base, 'tax_paise': 'abc'})
    assert r.status_code == 422 and r.json()['detail'] == 'Tax (paise) must be a whole number.', r.text


def test_a_supplier_credit_amount_must_be_whole_paise(admin, books):
    with SessionLocal() as db:
        sup = db.query(Party).filter_by(kind='vendor').first()
        exp = db.query(GLAccount).filter_by(entity_id=books['entity_id'], kind='expense').first()
        ap = db.query(GLAccount).filter_by(entity_id=books['entity_id'], code='2000').first() \
            or db.query(GLAccount).filter_by(entity_id=books['entity_id'], kind='liability').first()
        ids = sup.id, exp.id, ap.id
    r = _propose(admin, 'finance_vendor_credit', {
        'entity_id': books['entity_id'], 'supplier_id': ids[0], 'project_id': books['project_id'],
        'note_number': 'VC-WHOLE', 'note_date': '2026-11-20', 'ap_account_id': ids[2], 'expense_account_id': ids[1],
        'taxable_paise': 2_500.5, 'tax_paise': 0, 'reason': 'Fictional return'})
    assert r.status_code == 422 and r.json()['detail'] == 'Taxable amount (paise) must be a whole number.', r.text


@pytest.mark.parametrize('month,amount,message', [
    ('2026-11', 50_000.5, 'Budget amount (paise) must be a whole number.'),
    ('2026-13', 50_000, 'Month must be YYYY-MM.'),
])
def test_an_account_budget_needs_whole_paise_and_a_real_month(admin, books, month, amount, message):
    r = _propose(admin, 'finance_account_budget', {'entity_id': books['entity_id'], 'account_id': books['rev_id'],
                                                   'fiscal_year': '2026-27', 'year_month': month, 'budget_paise': amount})
    assert r.status_code == 422 and r.json()['detail'] == message, r.text


@pytest.mark.parametrize('raw,expected', [(3, 3), (3.0, 3), (' 3 ', 3), ('-4', -4), (None, 0), ('', 0)])
def test_whole_number_accepts_the_same_number_written_differently(raw, expected):
    assert whole_number(raw, 'Quantity') == expected


@pytest.mark.parametrize('raw', [2.5, '2.5', 'two', [2], {'n': 2}, False, float('nan'), float('inf'), 10**15])
def test_whole_number_refuses_fractions_text_and_huge_values(raw):
    with pytest.raises(ValueError):
        whole_number(raw, 'Quantity')
