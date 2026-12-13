"""Round 16: money and GST checks in Books. Fictional data only."""
from sqlalchemy import select

from studioos.db import RegisteredBank, SessionLocal
from tests.conftest import write
from tests.test_books_round14 import _approve
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _invoice(admin, entity_id, sa, proj_id, number, day):
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': number, 'invoice_date': day, 'due_date': '2026-12-31',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800}]}))


def test_gst_paid_by_journal_is_not_taken_off_the_months_output_gst(admin):
    """GST is paid with a manual journal that lowers Output GST. GSTR-3B counted that payment as less tax charged, so
    the month it was paid showed Output GST of minus ₹18 and the tax charged that month was hidden."""
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_gl = db.scalar(select(RegisteredBank.gl_account_id).where(RegisteredBank.entity_id == entity_id))
    _invoice(admin, entity_id, sa, proj_id, 'FICT-R16-1', '2026-11-10')
    _approve(admin, write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': '2026-12-05', 'reference': 'GST-NOV',
        'narration': 'Fictional GST payment for November', 'lines': [
            {'account_id': sa['cgst_id'], 'side': 'debit', 'amount_paise': 900},
            {'account_id': sa['sgst_id'], 'side': 'debit', 'amount_paise': 900},
            {'account_id': bank_gl, 'side': 'credit', 'amount_paise': 1_800}]}))
    nov = admin.get(f'/api/books/reports/gstr3b?entity_id={entity_id}&date_from=2026-11-01&date_to=2026-11-30').json()
    assert nov['outward_tax']['total_paise'] == 1_800
    dec = admin.get(f'/api/books/reports/gstr3b?entity_id={entity_id}&date_from=2026-12-01&date_to=2026-12-31').json()
    assert dec['outward_tax'] == {'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0, 'total_paise': 0}
    assert dec['gst_paid_paise'] == 1_800
    every = admin.get(f'/api/books/reports/gstr3b?entity_id={entity_id}').json()
    assert every['outward_tax']['total_paise'] == 1_800 and every['net_payable_paise'] == 1_800


def _credit_note(admin, entity_id, sa, proj_id, inv_id, number, **accounts):
    return write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_credit_note', 'evidence': 'Fictional', 'data': {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_id': inv_id,
        'note_number': number, 'note_date': '2026-11-20', 'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'],
        'taxable_paise': 1_000, 'tax_paise': 180, 'reason': 'Fictional discount', **accounts}})


def test_credit_note_takes_gst_off_the_same_kind_of_gst_the_invoice_charged(admin):
    """A credit note on an invoice that charged CGST and SGST could put all its GST on Output CGST, and one on an
    IGST invoice could take it off CGST, so GSTR-1 and GSTR-3B lowered a tax the invoice never charged."""
    from studioos.db import SalesInvoice
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _invoice(admin, entity_id, sa, proj_id, 'FICT-R16-CN', '2026-11-10')
    with SessionLocal() as db:
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'FICT-R16-CN'))
    cgst_only = _credit_note(admin, entity_id, sa, proj_id, inv_id, 'FICT-CN-1', tax_account_id=sa['cgst_id'])
    assert cgst_only.status_code == 422 and 'charged CGST and SGST' in cgst_only.text, cgst_only.text
    igst = _credit_note(admin, entity_id, sa, proj_id, inv_id, 'FICT-CN-2', tax_account_id=sa['igst_id'])
    assert igst.status_code == 422, igst.text
    _approve(admin, _credit_note(admin, entity_id, sa, proj_id, inv_id, 'FICT-CN-3'))   # empty: the invoice's accounts
    g1 = admin.get(f'/api/books/reports/gstr1?entity_id={entity_id}').json()
    note = g1['credit_notes'][0]
    assert (note['cgst_paise'], note['sgst_paise'], note['igst_paise']) == (90, 90, 0)


def test_credit_note_on_an_igst_invoice_cannot_take_gst_off_cgst(admin):
    from studioos.db import SalesInvoice
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'FICT-R16-IG', 'invoice_date': '2026-11-10', 'due_date': '2026-12-31',
        'place_of_supply': 'Maharashtra (27)', 'supply_type': 'inter',
        'ar_account_id': sa['ar_id'], 'igst_account_id': sa['igst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800}]}))
    with SessionLocal() as db:
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'FICT-R16-IG'))
    split = _credit_note(admin, entity_id, sa, proj_id, inv_id, 'FICT-IG-1',
                         tax_account_id=sa['cgst_id'], sgst_account_id=sa['sgst_id'])
    assert split.status_code == 422 and 'charged IGST' in split.text, split.text
    assert _credit_note(admin, entity_id, sa, proj_id, inv_id, 'FICT-IG-2', tax_account_id=sa['igst_id']).status_code == 200


def test_supplier_credit_on_a_bill_takes_gst_off_cgst_and_sgst_both(admin):
    from tests.test_integrity_direct_bills import _bill
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    entity, pid, vid = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement, number='VC-R16-BILL')   # within the state: CGST and SGST

    def credit(number, **accounts):
        return write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_vendor_credit', 'evidence': 'Fictional', 'data': {
            'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'note_number': number, 'note_date': '2026-04-12',
            'ap_account_id': ap.id, 'expense_account_id': cement.id, 'taxable_paise': 10_000, 'tax_paise': 1_800,
            'reason': 'Fictional return', 'bill_id': bill, **accounts}})

    cgst_only = credit('VC-R16-1', tax_account_id=_acc_by_code(entity, 'INPUT_CGST').id)
    assert cgst_only.status_code == 422 and 'Choose the CGST account, then the SGST account' in cgst_only.text, cgst_only.text
    assert credit('VC-R16-2', tax_account_id=_acc_by_code(entity, 'INPUT_CGST').id,
                  sgst_account_id=_acc_by_code(entity, 'INPUT_SGST').id).status_code == 200
