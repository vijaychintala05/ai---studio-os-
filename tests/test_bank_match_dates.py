"""Bank feed match suggestions use the payment's own date and put the closest date first (fictional data only).

Before: each book entry was dated by the day it was approved, not the day it was paid. A payment made on 12 November
and approved later showed the approval day, its day gap to the statement line was wrong, and a near match could be
missed. Equal amounts were listed newest entry first, so with several payments of the same amount the one paid on the
statement's day could sit below others or drop out of the five shown.
"""
from tests.conftest import write
from tests.test_m2_bank_feed import _setup_company_and_vendor, evidence_doc


def _ok(admin, response):
    assert response.status_code == 200, response.text
    done = write(admin, 'post', f'/api/tickets/{response.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert done.status_code == 200, done.text
    return response.json()


def test_suggestions_use_the_payment_date_and_closest_first(admin, tmp_path, monkeypatch):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    doc_id = evidence_doc(tmp_path, monkeypatch)
    _ok(admin, write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-BMD-1',
        'bill_date': '2026-10-20', 'due_date': '2026-11-19', 'payment_terms_days': 30, 'amount_paise': 50_000,
        'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional item', 'amount_paise': 50_000}]}))
    due = admin.get('/api/books/bills-due').json()
    bill_id = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]['bill_id']
    bank_acc = next(a['id'] for a in due['paying_accounts'][str(entity_id)] if a['bank_id'] == bank_id)
    # The payment made on the statement's day is entered first, the older one second.
    for day, ref in (('2026-11-12', 'UTR-BMD-A'), ('2026-11-01', 'UTR-BMD-B')):
        _ok(admin, write(admin, 'post', '/api/books/pay-selected', {
            'entity_id': entity_id, 'paid_through_id': bank_acc, 'payment_date': day, 'payment_reference': ref,
            'items': [{'kind': 'direct_bill', 'bill_id': bill_id, 'amount_paise': 25_000}]}))
    _ok(admin, write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv', {
        'csv_text': 'Date,Reference,Debit,Credit\n2026-11-12,UTR-BMD-A,250.00,\n', 'evidence_document_id': doc_id}))
    [line] = admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised']
    first, second = line['match_suggestions'][:2]
    assert first['posted_date'] == '2026-11-12' and first['day_gap'] == 0
    assert second['posted_date'] == '2026-11-01' and second['day_gap'] == 11
