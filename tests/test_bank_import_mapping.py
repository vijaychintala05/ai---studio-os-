"""Plan 18.2: the CSV column mapping used for a bank is saved on the server and offered for the next file. Fictional data."""
from tests.conftest import write
from tests.test_m2_bank_feed import _setup_company_and_vendor, evidence_doc

ODD = 'Posted,Details,Out,In\n2026-11-12,UTR-MAP-A,250.00,\n2026-11-13,UTR-MAP-B,,400.00\n'
NEXT = 'Posted,Details,Out,In\n2026-11-14,UTR-MAP-C,10.00,\n'


def test_mapping_is_remembered_for_the_next_statement(admin, tmp_path, monkeypatch):
    _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    url = f'/api/books/bank-feed/{bank_id}/import-csv'
    first = write(admin, 'post', url, {'csv_text': ODD, 'inspect_only': True}).json()
    assert first['saved_columns'] is None
    cols = {'date': 'Posted', 'reference': 'Details', 'debit': 'Out', 'credit': 'In'}
    doc = evidence_doc(tmp_path, monkeypatch)
    assert write(admin, 'post', url, {'csv_text': ODD, 'columns': cols, 'evidence_document_id': doc}).status_code == 200
    again = write(admin, 'post', url, {'csv_text': NEXT, 'inspect_only': True}).json()
    assert again['saved_columns'] == cols
    # a file that lacks one of the saved columns does not get the saved mapping
    other = write(admin, 'post', url, {'csv_text': 'Date,Reference,Debit,Credit\n2026-11-15,X,1.00,\n', 'inspect_only': True}).json()
    assert other['saved_columns'] is None
