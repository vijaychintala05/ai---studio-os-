"""A Sales or Purchases lock on a month must stop documents dated in that month (fictional data only).

Sales invoices and client receipts checked a lock area called 'books', which no lock can have, so locking
Sales for a month stopped nothing. Client credit notes and supplier credits checked no area lock at all."""
from tests.conftest import write
from tests.test_books_balance_consistency import _vendor_credit
from tests.test_books_date_order import INVOICE_DATE, _approve, _propose, _receipt, sales  # noqa: F401
from tests.test_v098_universal_accounting import save
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _lock(admin, entity, area, month='2026-11'):
    r = write(admin, 'post', '/api/period/propose', {
        'kind': 'period_area_lock', 'data': {'entity_id': entity, 'year_month': month, 'area': area,
                                              'reason': 'Fictional month end'}})
    assert r.status_code == 200, r.text
    save(admin, r.json())


def _refused(r, month='2026-11'):
    assert r.status_code in (409, 422), r.text
    assert month in r.text and 'locked' in r.text


def _invoice(s, number, day):
    return {'entity_id': s['entity_id'], 'client_id': s['client_id'], 'project_id': s['project_id'],
            'invoice_number': number, 'invoice_date': day, 'due_date': '2026-12-31',
            'supply_type': 'intra', 'ar_account_id': s['ar_id'], 'cgst_account_id': s['cgst_id'], 'sgst_account_id': s['sgst_id'],
            'lines': [{'income_account_id': s['rev_id'], 'description': 'Design milestone',
                       'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}


def _credit_note(s, number):
    return {'entity_id': s['entity_id'], 'client_id': s['client_id'], 'project_id': s['project_id'],
            'note_number': number, 'note_date': '2026-11-20', 'ar_account_id': s['ar_id'],
            'income_account_id': s['rev_id'], 'tax_account_id': s['cgst_id'],
            'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional goodwill credit'}


def _advance(s, key):
    return {'entity_id': s['entity_id'], 'client_id': s['client_id'], 'project_id': s['project_id'],
            'deposit_account_id': s['bank_id'], 'advance_account_id': s['adv_acc_id'], 'amount_paise': 50_000,
            'receipt_date': '2026-11-15', 'reference': 'RET-LOCK', 'idempotency_key': key}


def test_a_sales_lock_stops_invoices_receipts_advances_and_credit_notes_in_that_month(admin, sales):
    pending = _propose(admin, 'sales_receipt', _receipt(sales, '2026-11-20', 'fict-lock-pending'))
    assert pending.status_code == 200, pending.text
    _lock(admin, sales['entity_id'], 'sales')

    _refused(_propose(admin, 'sales_invoice', _invoice(sales, 'INV-LOCK-1', '2026-11-25')))
    _refused(_propose(admin, 'sales_receipt', _receipt(sales, '2026-11-20', 'fict-lock-rcpt')))
    _refused(_propose(admin, 'sales_advance', _advance(sales, 'fict-lock-adv')))
    _refused(_propose(admin, 'sales_credit_note', _credit_note(sales, 'CN-LOCK-1')))
    _refused(_propose(admin, 'sales_reverse_invoice', {'invoice_id': sales['invoice_id'], 'reason': 'Fictional mistake'}))
    # a receipt drafted before the lock cannot be saved into the locked month either
    saved = write(admin, 'post', f'/api/tickets/{pending.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    _refused(saved)

    # the next month is still open
    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, '2026-12-01', 'fict-lock-december')))


def test_a_bank_lock_stops_client_money_paid_into_a_bank_account(admin, sales):
    _lock(admin, sales['entity_id'], 'bank')
    _refused(_propose(admin, 'sales_receipt', _receipt(sales, '2026-11-20', 'fict-bank-rcpt')))
    _refused(_propose(admin, 'sales_advance', _advance(sales, 'fict-bank-adv')))
    # an invoice moves no bank money, so a Bank lock leaves it alone
    _approve(admin, _propose(admin, 'sales_invoice', _invoice(sales, 'INV-BANK-1', '2026-11-25')))


def test_a_purchases_lock_stops_supplier_credits_in_that_month(admin):
    entity, pid, vid = _setup_with_chart(admin)
    ap, cement = _acc_by_code(entity, '2100'), _acc_by_code(entity, 'CEMENT')
    _lock(admin, entity, 'purchases', month='2026-04')
    _refused(_vendor_credit(admin, entity, vid, pid, ap, cement, 'VC-LOCK-1', 10_000), month='2026-04')
