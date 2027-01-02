"""Round 17: GST return layout in Books. Fictional data only."""
from sqlalchemy import select

from studioos.db import Party, SalesInvoice, SessionLocal
from tests.conftest import write
from tests.test_books_round14 import _approve
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _unregistered_client():
    with SessionLocal() as db:
        p = Party(kind='client', name='Fictional Home Owner', phone='9876500077', gstin='')
        db.add(p)
        db.commit()
        return p.id


def _invoice(admin, entity_id, sa, proj_id, client_id, number, rate, supply='intra'):
    tax = {'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id']} if supply == 'intra' else {
        'igst_account_id': sa['igst_id']}
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': client_id, 'project_id': proj_id if client_id == sa['client_id'] else None,
        'invoice_number': number, 'invoice_date': '2026-11-10', 'due_date': '2026-12-31',
        'place_of_supply': 'Karnataka (29)' if supply == 'intra' else 'Maharashtra (27)', 'supply_type': supply,
        'ar_account_id': sa['ar_id'], 'rounding_account_id': sa['rnd_id'], **tax,
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': rate, 'tax_rate_bps': 1800}]}))
    with SessionLocal() as db:
        return db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number))


def test_gstr1_splits_sales_the_way_the_return_is_filed(admin):
    """GSTR-1 lumped every sale to an unregistered client into one B2C list and every credit note into one list, but
    the return files a big inter-state B2C invoice on its own (B2C Large) and credit notes by whether the client is
    registered (CDNR / CDNUR). The HSN summary also ignored credit notes, so it did not match the return's totals."""
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    big = _invoice(admin, entity_id, sa, proj_id, sa['client_id'], 'FICT-R17-B2B', 10_000)
    home = _unregistered_client()
    _invoice(admin, entity_id, sa, proj_id, home, 'FICT-R17-L', 2_00_000_00, 'inter')
    small = _invoice(admin, entity_id, sa, proj_id, home, 'FICT-R17-S', 50_000_00, 'inter')
    for client, project, inv, number in ((sa['client_id'], proj_id, big, 'FICT-R17-CN'), (home, None, small, 'FICT-R17-CNU')):
        _approve(admin, write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_credit_note', 'evidence': 'Fictional', 'data': {
            'entity_id': entity_id, 'client_id': client, 'project_id': project, 'invoice_id': inv,
            'note_number': number, 'note_date': '2026-11-20', 'ar_account_id': sa['ar_id'],
            'income_account_id': sa['rev_id'], 'taxable_paise': 1_000, 'tax_paise': 180, 'reason': 'Fictional discount'}}))

    g1 = admin.get(f'/api/books/reports/gstr1?entity_id={entity_id}').json()
    assert [r['invoice_number'] for r in g1['b2b']] == ['FICT-R17-B2B']
    assert [r['invoice_number'] for r in g1['b2cl']] == ['FICT-R17-L']
    assert [r['invoice_number'] for r in g1['b2cs']] == ['FICT-R17-S']
    assert len(g1['b2c']) == 2
    assert sorted(r['section'] for r in g1['credit_notes']) == ['B2CS', 'CDNR']        # CDNUR is only for notes on a large sale to another state
    assert [r['note_number'] for r in g1['cdnr']] == ['FICT-R17-CN']
    assert g1['cdnur'] == [] and [r['note_number'] for r in g1['b2cs_notes']] == ['FICT-R17-CNU']
    row = next(r for r in g1['hsn_summary'] if r['sac_hsn'] == '998391')
    assert row['taxable_paise'] == 10_000 + 2_00_000_00 + 50_000_00 - 2_000
    assert row['cgst_paise'] == 900 - 90 and row['sgst_paise'] == 900 - 90
    assert row['igst_paise'] == 36_000_00 + 9_000_00 - 180
    assert g1['credit_notes_without_hsn'] == 0

    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity_id}&kind=gstr1').text
    assert 'B2CL,FICT-R17-L' in csv and 'B2CS,FICT-R17-S' in csv and 'Credit note (CDNR),FICT-R17-CN,' in csv and 'Credit note (B2CS),FICT-R17-CNU' in csv


def test_gstr3b_csv_shows_gst_paid_by_journal(admin):
    from studioos.db import RegisteredBank
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_gl = db.scalar(select(RegisteredBank.gl_account_id).where(RegisteredBank.entity_id == entity_id))
    _invoice(admin, entity_id, sa, proj_id, sa['client_id'], 'FICT-R17-3B', 10_000)
    _approve(admin, write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': '2026-12-05', 'reference': 'GST-R17', 'narration': 'Fictional GST payment',
        'lines': [{'account_id': sa['cgst_id'], 'side': 'debit', 'amount_paise': 900},
                  {'account_id': sa['sgst_id'], 'side': 'debit', 'amount_paise': 900},
                  {'account_id': bank_gl, 'side': 'credit', 'amount_paise': 1_800}]}))
    csv = admin.get(f'/api/books/reports/export.csv?entity_id={entity_id}&kind=gstr3b').text
    assert 'GST paid or set off by journal (not in the figures above),,,,18.00' in csv


def test_bill_pdf_calls_an_applied_supplier_credit_a_credit(admin):
    """A supplier credit applied to a bill showed on the bill PDF as "Advances applied", with the reference
    "vendor_credit #3". It is a credit note, so it belongs on the credit notes line, under its own number."""
    from studioos.db import FinanceVendorCredit
    from studioos.pdf_branding import bill_payment_history
    from studioos.pdf_designs import _settled
    from tests.test_books_balance_consistency import BILL_PAYABLE, _vendor_credit
    from tests.test_integrity_direct_bills import _bill
    from tests.test_v098_universal_accounting import save
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'DN-R17-1', 500_000).json())
    with SessionLocal() as db:
        credit = db.scalar(select(FinanceVendorCredit.id).where(FinanceVendorCredit.note_number == 'DN-R17-1'))
        amount = int(db.get(FinanceVendorCredit, credit).total_paise)
    r = write(admin, 'post', '/api/books/bills/allocate', {
        'bill_id': bill, 'source_kind': 'vendor_credit', 'source_id': credit,
        'amount_paise': amount, 'allocation_date': '2026-04-14'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    with SessionLocal() as db:
        history = bill_payment_history(db, bill)
    row = next(x for x in history['rows'] if x.get('source_kind') == 'vendor_credit')
    assert row['reference'] == 'DN-R17-1'
    lines = dict(_settled(history, BILL_PAYABLE, BILL_PAYABLE - amount))
    assert 'Advances applied' not in lines
    assert lines['Credit notes applied'].replace(',', '').lstrip('-').startswith(str(amount // 100))
