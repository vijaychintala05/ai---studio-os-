"""Books screens must show the same balance that the posting rules use (fictional data only).

What a supplier is owed on a direct bill is reduced by supplier credits tied to the bill and by advances or
supplier credits applied to it. The Books home, the supplier page and the bills-due list read `bill_rows`; the
payment and allocation checks read `direct_bill_outstanding`. Both must agree, or a bill that is settled keeps
showing as owed and its pay button offers money the server then refuses.

Credits must also never be larger than what is still owed, and a supplier credit that has been applied to a bill
cannot be reversed while it is applied (the bill would still count it after the ledger stopped counting it)."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import FinanceVendorCredit, RegisteredBank, SalesInvoice, SessionLocal
from studioos.direct_bills import direct_bill_outstanding

from .conftest import write
from .test_integrity_direct_bills import _assert_clean, _bill
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart

BILL_PAYABLE = 2_340_000   # ₹20,000 + 18% GST − ₹200 TDS, see _bill


def _vendor_credit(admin, entity, vid, pid, ap, cement, number, taxable, bill=None):
    data = {'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': number,
            'note_date': '2026-04-12', 'ap_account_id': ap.id, 'expense_account_id': cement.id,
            'taxable_paise': taxable, 'tax_paise': 0, 'reason': 'Fictional return'}
    if bill is not None:
        data['bill_id'] = bill
    return write(admin, 'post', '/api/universal/proposals',
                 {'kind': 'finance_vendor_credit', 'data': data, 'evidence': 'Fictional supplier credit'})


def _due_row(admin, bill_id):
    body = admin.get('/api/books/bills-due').json()
    rows = body['overdue'] + body['due_this_week'] + body['due_later']
    return next((r for r in rows if r['kind'] == 'direct_bill' and r['bill_id'] == bill_id), None)


def _home_payable(admin, entity):
    company = next(c for c in admin.get('/api/books/home').json()['companies'] if c['entity_id'] == entity)
    return company['payable_paise'], sum(company['ageing'].values())


def test_a_credit_tied_to_a_bill_lowers_what_every_books_screen_says_is_owed(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-CON-1', 500_000, bill=bill).json())
    owed = BILL_PAYABLE - 500_000
    with SessionLocal() as db:
        assert direct_bill_outstanding(db, bill) == owed
    assert _due_row(admin, bill)['owed_paise'] == owed
    assert _home_payable(admin, entity) == (owed, owed)
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['owed_paise'] == owed
    assert next(b for b in party['bills'] if b['id'] == bill)['owed_paise'] == owed
    _assert_clean(admin, entity, owed)


def test_a_bill_settled_by_an_applied_supplier_credit_leaves_the_bills_due_list(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-CON-2', BILL_PAYABLE).json())
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'DN-CON-2'))
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'vendor_credit', 'source_id': credit,
        'amount_paise': BILL_PAYABLE, 'allocation_date': '2026-04-14'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    assert _due_row(admin, bill) is None
    assert _home_payable(admin, entity) == (0, 0)
    assert admin.get(f'/api/books/parties/{vid}').json()['owed_paise'] == 0
    _assert_clean(admin, entity, 0)

    # The applied credit cannot now be reversed: the bill would stay settled while the ledger owes the supplier again.
    reverse = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_vendor_credit', 'data': {'vendor_credit_id': credit, 'reason': 'Fictional mistake'},
        'evidence': 'Fictional reversal'})
    assert reverse.status_code == 422, reverse.text
    assert 'applied' in reverse.text.lower()


def test_a_credit_tied_to_a_bill_cannot_be_more_than_the_bill_still_owes(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    too_big = _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-CON-3', BILL_PAYABLE + 100, bill=bill)
    assert too_big.status_code == 422, too_big.text
    assert 'still owed' in too_big.text.lower()
    exact = _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-CON-4', BILL_PAYABLE, bill=bill)
    assert exact.status_code == 200, exact.text


def test_an_advance_applied_to_a_direct_bill_is_no_longer_shown_as_unused(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank.id).where(RegisteredBank.entity_id == entity))
    save(admin, propose(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': 'FICT_ADV'}))
    advance = save(admin, propose(admin, 'finance_advance', {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'bank_id': bank, 'amount_paise': 1_000_000,
        'payment_reference': 'FICT-ADV-CON-1', 'idempotency_key': 'fict-adv-con-1'}))
    assert admin.get(f'/api/books/parties/{vid}').json()['unallocated_advance_paise'] == 1_000_000
    bill = _bill(admin, entity, vid, pid, cement)
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'advance', 'source_id': advance['id'],
        'amount_paise': 600_000, 'allocation_date': '2026-04-14'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['unallocated_advance_paise'] == 400_000
    assert party['owed_paise'] == BILL_PAYABLE - 600_000


def _invoice(admin, entity, pid, cid, number):
    ar, rev = _acc_by_code(entity, 'TDS_RECEIVABLE'), _acc_by_code(entity, 'TURNKEY_REVENUE')
    cgst, sgst, rnd = (_acc_by_code(entity, c) for c in ('OUTPUT_CGST', 'OUTPUT_SGST', 'MISC_EXPENSES'))
    save(admin, propose(admin, 'sales_invoice', {
        'entity_id': entity, 'client_id': cid, 'project_id': pid, 'invoice_number': number,
        'invoice_date': '2026-03-01', 'due_date': '2026-03-15', 'place_of_supply': 'Karnataka (29)',
        'supply_type': 'intra', 'ar_account_id': ar.id, 'cgst_account_id': cgst.id, 'sgst_account_id': sgst.id,
        'rounding_account_id': rnd.id,
        'lines': [{'income_account_id': rev.id, 'description': 'Fictional milestone', 'quantity': 1,
                   'rate_paise': 1_000_000, 'tax_rate_bps': 1800}]}))
    with SessionLocal() as db:
        return db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number)), ar, rev, cgst


def test_a_client_credit_note_tied_to_an_invoice_cannot_be_more_than_the_invoice_still_owes(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    inv, ar, rev, cgst = _invoice(admin, entity, pid, cid, 'INV-CON-1')

    def note(number, taxable, tax):
        return write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_credit_note', 'evidence': 'Fictional', 'data': {
            'entity_id': entity, 'client_id': cid, 'invoice_id': inv, 'project_id': pid, 'note_number': number,
            'note_date': '2026-03-20', 'ar_account_id': ar.id, 'income_account_id': rev.id,
            'taxable_paise': taxable, 'tax_paise': tax, 'reason': 'Fictional scope change'}})

    too_big = note('CN-CON-1', 1_000_000, 180_100)     # ₹11,801 against an ₹11,800 invoice
    assert too_big.status_code == 422, too_big.text
    assert 'still owed' in too_big.text.lower()
    assert note('CN-CON-2', 1_000_000, 180_000).status_code == 200


def test_available_supplier_credit_is_shown_until_a_partial_allocation_is_approved(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-AVAILABLE', 500_000).json())

    def balances(owed, available):
        party = admin.get(f'/api/books/parties/{vid}').json()
        assert party['owed_paise'] == owed
        assert party['available_supplier_credit_paise'] == available
        due = _due_row(admin, bill)
        assert due['owed_paise'] == owed
        assert [(c['note_number'], c['unused_paise']) for c in due['supplier_credits']] == [('DN-AVAILABLE', available)]
        company = next(c for c in admin.get('/api/books/home').json()['companies'] if c['entity_id'] == entity)
        assert company['available_supplier_credit_paise'] == available
        report = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()
        assert report['available_supplier_credit_paise'] == available
        assert report['total_payable_paise'] == owed
        for view, total_field in ((party, 'owed_paise'), (company, 'payable_paise'), (report, 'total_payable_paise')):
            assert view[total_field] - view['available_supplier_credit_paise'] == BILL_PAYABLE - 500_000
        return due['supplier_credits'][0]['id']

    credit = balances(BILL_PAYABLE, 500_000)
    before_credit = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}&as_of=2026-04-11').json()
    assert before_credit['available_supplier_credit_paise'] == 0
    proposal = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'vendor_credit', 'source_id': credit,
        'amount_paise': 200_000, 'allocation_date': '2026-04-14'})
    assert proposal.status_code == 200, proposal.text
    balances(BILL_PAYABLE, 500_000)
    save(admin, proposal.json())
    balances(BILL_PAYABLE - 200_000, 300_000)
    before_application = admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}&as_of=2026-04-13').json()
    assert before_application['available_supplier_credit_paise'] == 500_000
    _assert_clean(admin, entity, BILL_PAYABLE - 500_000)
