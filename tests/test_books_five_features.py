"""Five Books features that needed new tables (database version 87), checked end to end through approvals.

1. Switch off a bank matching rule.
2. Stop a recurring template.
3. Refunds: money paid back to a client from a retainer or a credit note, and money a supplier pays back from an
   advance or an unused credit.
4. Apply a credit note that is not tied to an invoice to an invoice later.
5. Undo a supplier credit applied to a bill (before, it had no undo at all).

Zoho Books has each of these. Every change goes through an approval request, posts nothing until approved, and is
undone by a new row, never by deleting one. Fictional data only."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from studioos.accounting_kernel import trial_balance
from studioos.db import (FinanceAllocationUndo, FinanceBankRuleStop, FinanceDirectBillAllocation, FinanceVendorCredit,
                         GLJournal, RegisteredBank, SalesCreditNote, SalesInvoice, SessionLocal)
from studioos.direct_bills import direct_bill_outstanding
from tests.conftest import write
from tests.test_books_balance_consistency import BILL_PAYABLE, _vendor_credit
from tests.test_integrity_direct_bills import _assert_clean, _bill
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_undo_client_retainer import retainer  # noqa: F401  (pytest fixture)
from tests.test_v098_universal_accounting import propose, save
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

TODAY = datetime.now(timezone.utc).strftime('%Y-%m-%d')


def _propose(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _approve(admin, r):
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text
    return ok.json()


def _balanced(entity_id):
    with SessionLocal() as db:
        tb = trial_balance(db, entity_id)
    assert tb['total_debit_paise'] == tb['total_credit_paise']


def _journals():
    with SessionLocal() as db:
        return db.scalar(select(func.count(GLJournal.id)))


# 1. Bank rules ------------------------------------------------------------------------------------------------------

def _rule(admin):
    entity_id, vendor_id, acc1, _, _ = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    r = write(admin, 'post', '/api/books/bank-rules', {
        'entity_id': entity_id, 'bank_id': bank_id, 'match_text': 'FICT-RENT', 'direction': 'outflow',
        'suggested_account_id': acc1, 'suggested_party_id': vendor_id, 'note': 'Fictional rent rule'})
    _approve(admin, r)
    rules = admin.get(f'/api/books/bank-feed/{bank_id}').json()['rules']
    assert [x['match_text'] for x in rules] == ['FICT-RENT']
    return entity_id, vendor_id, acc1, bank_id, rules[0]['id']


def test_a_bank_rule_can_be_switched_off_and_then_suggests_nothing(admin):
    entity_id, vendor_id, acc1, bank_id, rule_id = _rule(admin)
    r = _propose(admin, 'finance_stop_bank_rule', {'rule_id': rule_id, 'reason': 'Fictional landlord changed'})
    assert r.status_code == 200, r.text
    # Nothing changes until it is approved.
    assert len(admin.get(f'/api/books/bank-feed/{bank_id}').json()['rules']) == 1
    _approve(admin, r)
    assert admin.get(f'/api/books/bank-feed/{bank_id}').json()['rules'] == []
    with SessionLocal() as db:
        assert db.scalar(select(FinanceBankRuleStop.rule_id)) == rule_id      # kept on record, not deleted

    again = _propose(admin, 'finance_stop_bank_rule', {'rule_id': rule_id, 'reason': ''})
    assert again.status_code == 422 and 'already switched off' in again.text

    # A new rule for the same words can be made once the old one is off.
    r = write(admin, 'post', '/api/books/bank-rules', {
        'entity_id': entity_id, 'bank_id': bank_id, 'match_text': 'FICT-RENT', 'direction': 'outflow',
        'suggested_account_id': acc1, 'suggested_party_id': vendor_id, 'note': 'Fictional new rent rule'})
    assert r.status_code == 200, r.text


# 2. Recurring templates -------------------------------------------------------------------------------------------

def test_a_stopped_recurring_template_makes_no_more_drafts(admin):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    tpl = write(admin, 'post', '/api/books/recurring', {
        'entity_id': entity_id, 'entry_kind': 'direct_bill', 'title': 'Fictional Studio Rent', 'cadence': 'monthly',
        'next_run_date': TODAY, 'payload_json': {
            'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-RENT-REC', 'bill_date': TODAY,
            'due_date': TODAY, 'payment_terms_days': 0, 'amount_paise': 30_000,
            'lines': [{'account_id': exp_id, 'project_id': proj_id, 'description': 'Studio rent', 'amount_paise': 30_000}]}})
    _approve(admin, tpl)
    entry_id = admin.get(f'/api/books/recurring?entity_id={entity_id}').json()['entries'][0]['id']

    _approve(admin, _propose(admin, 'finance_stop_recurring_entry', {'recurring_entry_id': entry_id,
                                                                    'reason': 'Fictional lease ended'}))
    assert admin.get(f'/api/books/recurring?entity_id={entity_id}').json()['entries'] == []
    gen = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert gen.status_code == 409 and 'stopped' in gen.text
    month_end = admin.get(f'/api/books/month-end?entity_id={entity_id}&year_month={TODAY[:7]}')
    assert month_end.status_code == 200, month_end.text
    due = next(i for i in month_end.json()['items'] if i['key'] == 'recurring_due')
    assert due['status'] == 'ok'
    again = _propose(admin, 'finance_stop_recurring_entry', {'recurring_entry_id': entry_id, 'reason': ''})
    assert again.status_code == 422 and 'already stopped' in again.text


# 3a. Client refunds -----------------------------------------------------------------------------------------------

def _client_refund(admin, b, kind, source_id, amount, key, date='2026-11-20'):
    return _propose(admin, 'sales_client_refund', {
        'source_kind': kind, 'source_id': source_id, 'paid_from_account_id': b['bank_id'], 'amount_paise': amount,
        'refund_date': date, 'reference': f'FICT-REF-{key}', 'idempotency_key': f'fict-ref-{key}'})


def _statement(admin, b):
    return admin.get(f'/api/sales/clients/{b["client_id"]}/statement').json()


def test_part_of_a_retainer_can_be_refunded_to_the_client_and_the_refund_undone(admin, retainer):
    b = retainer
    too_much = _client_refund(admin, b, 'advance', b['advance_id'], 50_001, 'big')
    assert too_much.status_code == 422, too_much.text

    r = _client_refund(admin, b, 'advance', b['advance_id'], 20_000, 'r1')
    assert r.status_code == 200, r.text
    assert _statement(admin, b)['advances'][0]['remaining_paise'] == 50_000     # nothing until approved
    _approve(admin, r)
    st = _statement(admin, b)
    assert st['advances'][0]['remaining_paise'] == 30_000
    assert st['unallocated_advance_paise'] == 30_000
    assert [x['amount_paise'] for x in st['refunds']] == [20_000]
    _balanced(b['entity_id'])

    # A refunded retainer cannot be undone until the refund is undone.
    undo_ret = _propose(admin, 'sales_reverse_advance', {'advance_id': b['advance_id'], 'reason': 'Fictional mistake'})
    assert undo_ret.status_code == 422 and 'refund' in undo_ret.text.lower()

    dup = _client_refund(admin, b, 'advance', b['advance_id'], 1_000, 'r1')
    assert dup.status_code == 422, dup.text                                    # same idempotency key

    _approve(admin, _propose(admin, 'sales_reverse_client_refund', {'refund_id': st['refunds'][0]['id'],
                                                                   'reason': 'Fictional refund bounced'}))
    st = _statement(admin, b)
    assert st['advances'][0]['remaining_paise'] == 50_000 and st['refunds'] == []
    _balanced(b['entity_id'])


def _loose_credit_note(admin, b, number='FICT-CN-LOOSE', amount=40_000, date='2026-11-16'):
    _approve(admin, _propose(admin, 'sales_credit_note', {
        'entity_id': b['entity_id'], 'client_id': b['client_id'], 'project_id': b['project_id'], 'note_number': number,
        'note_date': date, 'ar_account_id': b['ar_id'], 'income_account_id': b['rev_id'],
        'taxable_paise': amount, 'tax_paise': 0, 'reason': 'Fictional goodwill credit'}))
    with SessionLocal() as db:
        return db.scalar(select(SalesCreditNote.id).where(SalesCreditNote.note_number == number))


def _invoice(admin, b, number='FICT-INV-CN', rate=100_000):
    _approve(admin, _propose(admin, 'sales_invoice', {
        'entity_id': b['entity_id'], 'client_id': b['client_id'], 'project_id': b['project_id'],
        'invoice_number': number, 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'supply_type': 'intra', 'ar_account_id': b['ar_id'], 'cgst_account_id': b['cgst_id'], 'sgst_account_id': b['sgst_id'],
        'lines': [{'income_account_id': b['rev_id'], 'description': 'Fictional design milestone',
                   'quantity': 1, 'rate_paise': rate, 'tax_rate_bps': 1800}]}))
    with SessionLocal() as db:
        return db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number))


def test_a_credit_note_not_on_an_invoice_can_be_refunded_and_shows_on_the_statement(admin, retainer):
    b = retainer
    cn = _loose_credit_note(admin, b)
    st = _statement(admin, b)
    assert st['unapplied_credit_paise'] == 40_000 and st['credit_notes'][0]['remaining_paise'] == 40_000
    closing = st['account']['closing_balance_paise']

    _approve(admin, _client_refund(admin, b, 'credit_note', cn, 15_000, 'cn'))
    st = _statement(admin, b)
    assert st['credit_notes'][0]['remaining_paise'] == 25_000 and st['unapplied_credit_paise'] == 25_000
    # The money paid back puts that much back on the client's account.
    assert st['account']['closing_balance_paise'] == closing + 15_000
    assert any(row['kind'] == 'refund' for row in st['account']['activity'])
    _balanced(b['entity_id'])

    # A credit note with a refund on it cannot be reversed until the refund is undone.
    rev = _propose(admin, 'sales_reverse_credit_note', {'credit_note_id': cn, 'reason': 'Fictional mistake'})
    assert rev.status_code == 422 and 'refund' in rev.text.lower()


# 4. Apply a loose credit note to an invoice ------------------------------------------------------------------------

def test_a_loose_credit_note_can_be_applied_to_an_invoice_later_and_undone(admin, retainer):
    b = retainer
    inv = _invoice(admin, b)
    cn = _loose_credit_note(admin, b)
    before = _statement(admin, b)
    owed = before['invoices'][0]['owed_paise']
    journals = _journals()

    too_much = _propose(admin, 'sales_apply_credit_note', {'credit_note_id': cn, 'invoice_id': inv, 'amount_paise': 40_001,
                                                           'allocation_date': '2026-11-17', 'idempotency_key': 'fict-cn-big'})
    assert too_much.status_code == 422, too_much.text
    r = _propose(admin, 'sales_apply_credit_note', {'credit_note_id': cn, 'invoice_id': inv, 'amount_paise': 30_000,
                                                    'allocation_date': '2026-11-17', 'idempotency_key': 'fict-cn-1'})
    _approve(admin, r)
    st = _statement(admin, b)
    assert st['invoices'][0]['owed_paise'] == owed - 30_000
    assert st['credit_notes'][0]['remaining_paise'] == 10_000
    # The client's total balance does not move: the note already lowered it when it posted.
    assert st['balance_due_paise'] == before['balance_due_paise']
    assert _journals() == journals                                             # no new ledger entry
    _balanced(b['entity_id'])

    history = admin.get(f'/api/sales/invoices/{inv}/payment-history')
    assert history.status_code == 200, history.text
    rows = [x for x in history.json()['rows'] if x['kind'] == 'credit_applied']
    assert [x['amount_paise'] for x in rows] == [30_000] and not rows[0]['reversed']

    # The credit note cannot be reversed while it is applied.
    rev = _propose(admin, 'sales_reverse_credit_note', {'credit_note_id': cn, 'reason': 'Fictional mistake'})
    assert rev.status_code == 422, rev.text

    from studioos.db import SalesCreditNoteAllocation
    with SessionLocal() as db:
        alloc = db.scalar(select(SalesCreditNoteAllocation.id))
    _approve(admin, _propose(admin, 'sales_reverse_credit_note_allocation', {'allocation_id': alloc,
                                                                            'reason': 'Fictional wrong invoice'}))
    st = _statement(admin, b)
    assert st['invoices'][0]['owed_paise'] == owed and st['credit_notes'][0]['remaining_paise'] == 40_000
    again = _propose(admin, 'sales_reverse_credit_note_allocation', {'allocation_id': alloc, 'reason': 'Fictional again'})
    assert again.status_code == 422, again.text


def test_a_credit_note_tied_to_an_invoice_cannot_be_applied_again(admin, retainer):
    b = retainer
    inv = _invoice(admin, b)
    _approve(admin, _propose(admin, 'sales_credit_note', {
        'entity_id': b['entity_id'], 'client_id': b['client_id'], 'project_id': b['project_id'], 'invoice_id': inv,
        'note_number': 'FICT-CN-TIED', 'note_date': '2026-11-16', 'ar_account_id': b['ar_id'], 'income_account_id': b['rev_id'],
        'taxable_paise': 10_000, 'tax_paise': 0, 'reason': 'Fictional discount'}))
    with SessionLocal() as db:
        cn = db.scalar(select(SalesCreditNote.id).where(SalesCreditNote.note_number == 'FICT-CN-TIED'))
    r = _propose(admin, 'sales_apply_credit_note', {'credit_note_id': cn, 'invoice_id': inv, 'amount_paise': 1_000,
                                                    'allocation_date': '2026-11-17', 'idempotency_key': 'fict-cn-tied'})
    assert r.status_code == 422, r.text


# 3b and 5. Supplier refunds and undoing an applied supplier credit -----------------------------------------------------

def _supplier(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank).where(RegisteredBank.entity_id == entity))
        bank_id, bank_gl = bank.id, bank.gl_account_id
    return entity, pid, vid, cement, ap, bank_id, bank_gl


def test_a_supplier_credit_applied_to_a_bill_can_be_undone(admin):
    entity, pid, vid, cement, ap, _, _ = _supplier(admin)
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'FICT-DN-UNDO', 1_000_000).json())
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'FICT-DN-UNDO'))
    r = write(admin, 'post', '/api/books/bills/allocate', {'bill_id': bill, 'source_kind': 'vendor_credit',
                                                           'source_id': credit, 'amount_paise': 600_000,
                                                           'allocation_date': '2026-04-14'})
    save(admin, r.json())
    with SessionLocal() as db:
        alloc = db.scalar(select(FinanceDirectBillAllocation.id))
        assert direct_bill_outstanding(db, bill) == BILL_PAYABLE - 600_000

    _approve(admin, _propose(admin, 'finance_reverse_direct_bill_allocation', {'allocation_id': alloc,
                                                                              'reason': 'Fictional wrong bill'}))
    with SessionLocal() as db:
        assert direct_bill_outstanding(db, bill) == BILL_PAYABLE
        assert db.scalar(select(FinanceAllocationUndo.allocation_id)) == alloc
    party = admin.get(f'/api/books/parties/{vid}').json()
    credit_row = next(c for c in party['credits'] if c['id'] == credit)
    assert credit_row['unused_paise'] == 1_000_000 and credit_row['applied_to'] == []
    assert party['owed_paise'] == BILL_PAYABLE
    _assert_clean(admin, entity, BILL_PAYABLE - 1_000_000)
    history = admin.get(f'/api/books/bills/{bill}/payment-history')
    assert history.status_code == 200, history.text
    applied = [x for x in history.json()['rows'] if x.get('source_kind') == 'vendor_credit']
    assert len(applied) == 1 and applied[0]['reversed'] is True

    again = _propose(admin, 'finance_reverse_direct_bill_allocation', {'allocation_id': alloc, 'reason': 'Fictional again'})
    assert again.status_code == 422 and 'already been undone' in again.text

    # With the credit free again, it can now be reversed.
    rev = _propose(admin, 'finance_reverse_vendor_credit', {'vendor_credit_id': credit, 'reason': 'Fictional mistake'})
    assert rev.status_code == 200, rev.text


def test_a_supplier_refund_of_an_unused_credit_comes_into_the_bank(admin):
    entity, pid, vid, cement, ap, _, bank_gl = _supplier(admin)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'FICT-DN-REF', 500_000).json())
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'FICT-DN-REF'))
    r = _propose(admin, 'finance_supplier_refund', {
        'source_kind': 'vendor_credit', 'source_id': credit, 'received_into_account_id': bank_gl, 'amount_paise': 200_000,
        'refund_date': TODAY, 'reference': 'FICT-UTR-REF', 'idempotency_key': 'fict-sup-ref-1'})
    _approve(admin, r)
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert next(c for c in party['credits'] if c['id'] == credit)['unused_paise'] == 300_000
    assert [x['amount_paise'] for x in party['supplier_refunds']] == [200_000]
    assert party['supplier_refunds'][0]['can_undo'] is True
    _balanced(entity)
    # A refunded credit says why it cannot be reversed.
    row = next(c for c in party['credits'] if c['id'] == credit)
    assert row['can_reverse'] is False and 'refund' in row['blocked_reason'].lower()

    too_much = _propose(admin, 'finance_supplier_refund', {
        'source_kind': 'vendor_credit', 'source_id': credit, 'received_into_account_id': bank_gl, 'amount_paise': 300_001,
        'refund_date': TODAY, 'reference': 'FICT-UTR-REF2', 'idempotency_key': 'fict-sup-ref-2'})
    assert too_much.status_code == 422, too_much.text

    _approve(admin, _propose(admin, 'finance_reverse_supplier_refund', {'refund_id': party['supplier_refunds'][0]['id'],
                                                                       'reason': 'Fictional bounced'}))
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['supplier_refunds'] == []
    assert next(c for c in party['credits'] if c['id'] == credit)['unused_paise'] == 500_000
    _balanced(entity)


def test_a_supplier_refund_of_an_advance_lowers_what_is_left_to_apply(admin):
    entity, pid, vid, _, _, bank_id, bank_gl = _supplier(admin)
    save(admin, propose(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': 'FICT_ADV'}))
    advance = save(admin, propose(admin, 'finance_advance', {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'bank_id': bank_id, 'amount_paise': 1_000_000,
        'payment_reference': 'FICT-ADV-REF', 'idempotency_key': 'fict-adv-ref'}))
    _approve(admin, _propose(admin, 'finance_supplier_refund', {
        'source_kind': 'advance', 'source_id': advance['id'], 'received_into_account_id': bank_gl, 'amount_paise': 250_000,
        'refund_date': TODAY, 'reference': 'FICT-UTR-ADV', 'idempotency_key': 'fict-sup-ref-adv'}))
    party = admin.get(f'/api/books/parties/{vid}').json()
    assert party['unallocated_advance_paise'] == 750_000
    assert party['unallocated_advances'][0]['remaining_paise'] == 750_000
    _balanced(entity)
    undo = _propose(admin, 'finance_reverse_advance', {'advance_id': advance['id'], 'reason': 'Fictional mistake'})
    assert undo.status_code == 422 and 'refund' in undo.text.lower()


def test_the_new_kinds_need_a_second_approver_and_have_plain_titles():
    from studioos.books_extras import BOOKS_EXTRA_TYPES
    from studioos.chat_ux import ITEM_TITLES
    from studioos.security import MONEY_ITEM_TYPES
    assert BOOKS_EXTRA_TYPES <= set(MONEY_ITEM_TYPES)
    assert all(ITEM_TITLES.get(kind) for kind in BOOKS_EXTRA_TYPES)
