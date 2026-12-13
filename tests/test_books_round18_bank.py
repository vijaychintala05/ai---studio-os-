"""Round 18: the bank's book list (Money -> Bank feed -> Book) tells the truth after an un-match (fictional data only).

It joined every match ever made, so an entry that was un-matched still read "Matched". Entries also showed only
as "Book entry #12", and match suggestions named them by code (SUPPLIER_PAYMENT_POSTED)."""
from __future__ import annotations

from studioos.db import FinanceBankReconciliation, SessionLocal

from .conftest import write
from .test_m2_bank_feed import evidence_doc
from .test_m2_bill_form import _setup_company_and_vendor


def _ok(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200


def test_bank_book_after_an_unmatch(admin, tmp_path, monkeypatch):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    _ok(admin, write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-R18-1', 'bill_date': '2026-11-10',
        'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': 50_000,
        'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional item', 'amount_paise': 50_000}]}))
    due = admin.get('/api/books/bills-due').json()
    bill_id = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]['bill_id']
    bank_acc = next(a['id'] for a in due['paying_accounts'][str(entity_id)] if a['bank_id'] == bank_id)
    _ok(admin, write(admin, 'post', '/api/books/pay-selected', {
        'entity_id': entity_id, 'paid_through_id': bank_acc, 'payment_date': '2026-11-12',
        'payment_reference': 'UTR-R18-1', 'items': [{'kind': 'direct_bill', 'bill_id': bill_id, 'amount_paise': 50_000}]}))
    _ok(admin, write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv', {
        'csv_text': 'Date,Reference,Debit,Credit\n2026-11-12,UTR-R18-1,500.00,\n',
        'evidence_document_id': evidence_doc(tmp_path, monkeypatch)}))

    line = admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised'][0]
    suggestion = line['match_suggestions'][0]
    assert suggestion['memo'] == 'Supplier bill payment'

    def match():
        _ok(admin, write(admin, 'post', '/api/universal/proposals', {
            'kind': 'finance_reconcile_bank', 'evidence': 'Fictional bank match',
            'data': {'statement_line_id': line['id'], 'journal_id': suggestion['journal_id']}}))

    def book():
        return admin.get(f'/api/finance-ledger/bank-book/{bank_id}').json()

    match()
    before = book()
    with SessionLocal() as db:
        rec_id = db.query(FinanceBankReconciliation).order_by(FinanceBankReconciliation.id.desc()).first().id
    _ok(admin, write(admin, 'post', '/api/books/bank-unreconcile', {'reconciliation_id': rec_id, 'reason': 'Fictional wrong match'}))
    after_unmatch = book()
    paid = [m for m in after_unmatch['movements'] if m['journal_id'] == suggestion['journal_id']]
    assert len(paid) == 1 and paid[0]['bank_reconciled'] is False
    assert paid[0]['what'] == 'Supplier bill payment' and paid[0]['date'] == '2026-11-12'

    assert after_unmatch['book_net_paise'] == before['book_net_paise']
    assert [m['bank_reconciled'] for m in before['movements'] if m['journal_id'] == suggestion['journal_id']] == [True]
