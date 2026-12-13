"""Round 11: importing the same bank statement twice before the first import is approved adds no duplicate lines.

Before, the second import only skipped lines already approved, so both drafts held the same lines and the second
failed at approval with a database error about a duplicate statement reference. Fictional data only."""
from tests.conftest import write
from tests.test_m2_bank_feed import _setup_company_and_vendor, evidence_doc

CSV = 'Date,Reference,Debit,Credit\n2026-11-12,UTR-TWICE-A,250.00,\n2026-11-13,UTR-TWICE-B,,400.00\n'


def _import(admin, bank_id, doc_id, text=CSV):
    return write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv',
                 {'csv_text': text, 'evidence_document_id': doc_id})


def test_a_second_import_skips_lines_waiting_for_approval(admin, tmp_path, monkeypatch):
    _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    doc_id = evidence_doc(tmp_path, monkeypatch)
    first = _import(admin, bank_id, doc_id)
    assert first.status_code == 200, first.text
    again = _import(admin, bank_id, doc_id)
    assert again.status_code == 422, again.text
    assert again.json()['detail'] == ('All CSV rows are already imported for this bank account, or are waiting '
                                      'for approval in the Inbox.')
    more = _import(admin, bank_id, doc_id, CSV + '2026-11-14,UTR-TWICE-C,100.00,\n')
    assert more.status_code == 200, more.text
    assert more.json()['imported_count'] == 1 and more.json()['skipped_count'] == 2
    for r in (first, more):
        ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
        assert ok.status_code == 200, ok.text
    assert len(admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised']) == 3
