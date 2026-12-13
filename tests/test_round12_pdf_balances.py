"""Round 12: credit note and receipt PDFs show the invoice balance on their own date (fictional data only).

Before, both used what the invoice owes today: once the client paid the rest, a credit note said the balance before
it was only its own amount, and the receipt for a first part-payment said nothing was left to pay.
"""
from studioos.db import GLAccount, SalesCreditNote, SalesInvoice, SalesReceipt, SessionLocal
from studioos.sales_routes import credit_note_balances, receipt_balance_after
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

OK = {'confirmed': [], 'note': 'ok'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", OK).status_code == 200


def test_credit_note_balances_are_as_of_the_note_date(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'INV-CNB-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}))
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    _approve(admin, write(admin, 'post', '/api/sales/credit-notes', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_id': inv_id,
        'note_number': 'CN-CNB-1', 'note_date': '2026-11-12',
        'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'], 'tax_account_id': sa['cgst_id'],
        'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Agreed scope discount'}))
    # The client pays the rest a week later.
    _approve(admin, write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': 118_000 - 11_800,
        'receipt_date': '2026-11-19', 'reference': 'NEFT-CNB'}))
    with SessionLocal() as db:
        note = db.query(SalesCreditNote).filter_by(note_number='CN-CNB-1').one()
        got = credit_note_balances(db, note, db.get(SalesInvoice, inv_id))
    assert got == {'balance_before_paise': 118_000, 'balance_after_paise': 106_200}
    pdf = admin.get(f'/api/sales/credit-notes/{note.id}/pdf')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')


def test_receipt_shows_the_balance_left_after_it(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'INV-RCB-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}))
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    for amount, day, ref in ((50_000, '2026-11-12', 'NEFT-1'), (30_000, '2026-11-12', 'NEFT-2'), (38_000, '2026-11-20', 'NEFT-3')):
        _approve(admin, write(admin, 'post', '/api/sales/receipts', {
            'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': amount,
            'receipt_date': day, 'reference': ref}))
    with SessionLocal() as db:
        inv = db.get(SalesInvoice, inv_id)
        recs = db.query(SalesReceipt).filter_by(invoice_id=inv_id).order_by(SalesReceipt.id).all()
        assert [receipt_balance_after(db, r, inv) for r in recs] == [68_000, 38_000, 0]
    pdf = admin.get(f'/api/sales/receipts/{recs[0].id}/pdf')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')


def test_supplier_payment_voucher_shows_the_balance_left_after_it(admin):
    from studioos.books_routes import _today
    from studioos.db import FinanceDirectBill, FinanceDirectBillPayment
    from studioos.purchase_pdfs import _balance_after_payment
    from tests.test_m2_pay_bills import _create_approved_bill
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    today = _today().isoformat()
    _create_approved_bill(admin, entity_id, vendor_id, acc1, proj_id, 'FICT-VB-1', today, today, 0, 100_000)
    due = admin.get('/api/books/bills-due').json()
    bill = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]
    paying_id = due['paying_accounts'][str(entity_id)][0]['id']
    for amount, ref in ((40_000, 'FICT-UTR-1'), (60_000, 'FICT-UTR-2')):
        _approve(admin, write(admin, 'post', '/api/books/pay-selected', {
            'entity_id': entity_id, 'paid_through_id': paying_id, 'payment_date': today, 'payment_reference': ref,
            'items': [{'kind': 'direct_bill', 'bill_id': bill['bill_id'], 'amount_paise': amount}]}))
    with SessionLocal() as db:
        b = db.get(FinanceDirectBill, bill['bill_id'])
        pays = db.query(FinanceDirectBillPayment).filter_by(bill_id=b.id).order_by(FinanceDirectBillPayment.id).all()
        assert [_balance_after_payment(db, b, p.id) for p in pays] == [60_000, 0]
    pdf = admin.get(f'/api/books/payments/{pays[0].id}/pdf?kind=direct')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
