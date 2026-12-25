"""Plan step 21: GSTR-2B reconciliation and TDS receivable. Fictional data."""
import json
import pytest
from studioos import gst_recon as g
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared


def test_parsers_read_the_portal_json_and_a_csv():
    doc = {'data': {'docdata': {'b2b': [{'ctin': '27AAAAA0000A1Z2', 'inv': [{'inum': 'INV-001', 'dt': '01-04-2026', 'txval': 1000.5, 'cgst': 90, 'sgst': 90, 'igst': 0}]}]}}}
    r = g.parse_2b(json.dumps(doc))
    assert r[0]['taxable_paise'] == 100050 and r[0]['cgst_paise'] == 9000
    c = g.parse_2b('gstin,invoice_number,invoice_date,taxable,cgst,sgst,igst\n27AAAAA0000A1Z2,INV-2,2026-04-02,"1,000.00",0,0,180\n')
    assert c[0]['igst_paise'] == 18000
    with pytest.raises(ValueError):
        g.parse_2b('a,b\n1,2\n')
    with pytest.raises(ValueError):
        g.parse_2b('')


def test_invoice_numbers_compare_loosely():
    assert g.norm_invoice('inv/0012') == g.norm_invoice('INV-12') == 'INV12' or g.norm_invoice('inv/0012') == 'INV0012'
    assert g.norm_invoice(' 007 ') == '7'


def test_routes_work_and_reject_bad_files(admin, tmp_path, monkeypatch):
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json()
               if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    r = write(admin, 'post', '/api/books/reports/gstr2b-reconcile', {'entity_id': ent, 'file_text': 'gstin,invoice_number,invoice_date,taxable,cgst,sgst,igst\nX1,A1,2026-04-01,100,9,9,0\n'})
    assert r.status_code == 200, r.text
    assert r.json()['totals']['in_2b_only'] == 1 and r.json()['totals']['tolerance_paise_per_head'] == 100
    assert write(admin, 'post', '/api/books/reports/gstr2b-reconcile', {'entity_id': ent, 'file_text': 'nonsense'}).status_code == 422
    assert admin.get(f'/api/books/reports/tds-receivable?entity_id={ent}').json()['total_tds_paise'] == 0


def test_matches_mismatches_and_missing_against_real_bills(admin):
    from studioos.db import Party, SessionLocal
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    entity, pid, vid = _setup_with_chart(admin)
    with SessionLocal() as db:
        db.get(Party, vid).gstin = '27AAAAA0000A1Z2'; db.commit()
    cement = _acc_by_code(entity, 'CEMENT')
    for number, rate in (('B-001', 100_000), ('B-002', 200_000)):
        r = write(admin, 'post', '/api/books/bills', {'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'bill_date': '2026-10-01',
                  'due_date': '2026-10-31', 'payment_terms_days': 30, 'supply_type': 'inter', 'amount_paise': rate * 118 // 100,
                  'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement', 'amount_paise': rate, 'tax_rate_bps': 1800}]})
        assert r.status_code == 200, r.text
        assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'ok'}).status_code == 200
    csv = ('gstin,invoice_number,invoice_date,taxable,cgst,sgst,igst\n'
           '27AAAAA0000A1Z2,b 001,2026-10-01,1000,0,0,180.50\n'      # within ₹1 of the books
           '27AAAAA0000A1Z2,B-002,2026-10-01,2000,0,0,300\n'          # IGST is ₹60 short
           '27AAAAA0000A1Z2,B-999,2026-10-01,500,0,0,90\n')         # only in the portal file
    r = write(admin, 'post', '/api/books/reports/gstr2b-reconcile', {'entity_id': entity, 'file_text': csv})
    assert r.status_code == 200, r.text
    t = r.json()['totals']
    assert (t['matched'], t['mismatch'], t['in_2b_only'], t['in_books_only']) == (1, 1, 1, 0)
    assert r.json()['mismatch'][0]['difference']['igst_paise'] == -6000
