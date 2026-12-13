"""Round 13 Books fixes: each test failed before its fix."""
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

OK = {'confirmed': [], 'note': 'ok'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    x = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", OK)
    assert x.status_code == 200, x.text
    return x


def _sales_setup(admin):
    E, _, _, _, P = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(E)
    base = dict(entity_id=E, client_id=sa['client_id'], project_id=P, ar_account_id=sa['ar_id'],
                cgst_account_id=sa['cgst_id'], sgst_account_id=sa['sgst_id'], igst_account_id=sa['igst_id'])
    return E, P, sa, base


def _lines(sa, rate):
    return [{'income_account_id': sa['rev_id'], 'description': 'Design', 'sac_hsn': '998391', 'quantity': 1,
             'rate_paise': rate, 'tax_rate_bps': 1800}]


def test_gstr3b_counts_gst_posted_to_liability_type_gst_accounts(admin):
    # The sales form offers "Output CGST" accounts of the Other Current Liability type; GSTR-3B used to skip them.
    E, P, sa, base = _sales_setup(admin)
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'A1', 'invoice_date': '2026-10-01', 'due_date': '2026-10-31', 'supply_type': 'intra', 'lines': _lines(sa, 100_000)}))
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'B1', 'invoice_date': '2026-10-05', 'due_date': '2026-11-04', 'supply_type': 'inter', 'place_of_supply': 'Maharashtra (27)', 'lines': _lines(sa, 50_000)}))
    invs = {i['invoice_number']: i for i in admin.get(f'/api/sales/invoices?entity_id={E}').json()['invoices']}
    _approve(admin, write(admin, 'post', '/api/sales/credit-notes', {'entity_id': E, 'client_id': sa['client_id'], 'project_id': P, 'invoice_id': invs['B1']['id'], 'note_number': 'CN1', 'note_date': '2026-10-12', 'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'], 'tax_account_id': sa['igst_id'], 'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Scope cut agreed'}))
    with SessionLocal() as db:  # a plain liability that is not GST stays out
        other = GLAccount(entity_id=E, code='2400', name='Salary Payable', kind='liability', active=True, posting_allowed=True)
        db.add(other); db.commit()
    r = admin.get(f'/api/books/reports/gstr3b?entity_id={E}&date_from=2026-10-01&date_to=2026-10-31')
    assert r.status_code == 200, r.text
    out = r.json()['outward_tax']
    assert (out['cgst_paise'], out['sgst_paise'], out['igst_paise']) == (9_000, 9_000, 7_200)
    assert out['total_paise'] == 25_200
    assert r.json()['has_activity'] is True


def test_bill_tds_cannot_be_more_than_the_value_before_gst(admin):
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')

    def bill(number, tds):
        return write(admin, 'post', '/api/books/bills', {
            'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'bill_date': '2026-10-01',
            'due_date': '2026-10-31', 'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '194C', 'tds_paise': tds,
            'amount_paise': 118_000 - tds,
            'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement',
                       'amount_paise': 100_000, 'tax_rate_bps': 1800}]})

    r = bill('TDS-TOO-BIG', 110_000)  # ₹1,100 TDS on a ₹1,000 bill used to pass because GST made the total ₹1,180
    assert r.status_code == 422, r.text
    assert 'before GST' in r.text
    assert bill('TDS-OK', 1_000).status_code == 200


def test_receipt_tds_on_an_invoice_stays_within_its_value_before_gst(admin):
    E, P, sa, base = _sales_setup(admin)
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'T1', 'invoice_date': '2026-10-01', 'due_date': '2026-10-31', 'supply_type': 'intra', 'lines': _lines(sa, 100_000)}))
    inv = admin.get(f'/api/sales/invoices?entity_id={E}').json()['invoices'][0]
    with SessionLocal() as db:
        bank = db.query(GLAccount).filter_by(entity_id=E, kind='bank').first().id
        tdsr = GLAccount(entity_id=E, code='1300', name='TDS Receivable', kind='asset', active=True, posting_allowed=True)
        db.add(tdsr); db.commit(); tdsr = tdsr.id

    def receipt(ref, amount, tds):
        return write(admin, 'post', '/api/sales/receipts', {'invoice_id': inv['id'], 'deposit_account_id': bank, 'tds_account_id': tdsr,
                                                            'amount_paise': amount, 'tds_paise': tds, 'receipt_date': '2026-10-10', 'reference': ref})

    r = receipt('R-BIG', 5_000, 110_000)  # ₹1,100 TDS on a ₹1,000 invoice (₹1,180 with GST)
    assert r.status_code == 422, r.text
    assert 'before GST' in r.text
    _approve(admin, receipt('R1', 50_000, 10_000))
    r = receipt('R2', 1_000, 95_000)  # ₹100 + ₹950 TDS is more than ₹1,000 in all
    assert r.status_code == 422, r.text
    assert 'before GST' in r.text


def test_gst_on_invoices_and_credits_goes_only_to_real_gst_accounts(admin):
    # A bank or other account picked as the GST account used to take the GST, so GSTR-3B never saw it.
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    E, pid, vid = _setup_with_chart(admin)
    sa = _setup_sales_accounts(E)
    misc = _acc_by_code(E, 'CEMENT')
    inv = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': E, 'client_id': sa['client_id'], 'project_id': pid, 'ar_account_id': sa['ar_id'],
        'cgst_account_id': misc.id, 'sgst_account_id': sa['sgst_id'], 'invoice_number': 'G1', 'invoice_date': '2026-10-01',
        'due_date': '2026-10-31', 'supply_type': 'intra', 'lines': _lines(sa, 100_000)})
    assert inv.status_code == 422 and 'cannot hold Output CGST' in inv.text, inv.text
    vc = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_vendor_credit', 'evidence': 'test', 'data': {
        'entity_id': E, 'supplier_id': vid, 'project_id': pid, 'note_number': 'DN1', 'note_date': '2026-10-12',
        'ap_account_id': _acc_by_code(E, '2100').id, 'expense_account_id': misc.id, 'tax_account_id': sa['cgst_id'],
        'taxable_paise': 1_000, 'tax_paise': 180, 'reason': 'Damaged bags returned'}})
    assert vc.status_code == 422 and 'cannot hold Input GST' in vc.text, vc.text
    cn = write(admin, 'post', '/api/sales/credit-notes', {
        'entity_id': E, 'client_id': sa['client_id'], 'project_id': pid, 'note_number': 'CN1', 'note_date': '2026-10-12',
        'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'], 'tax_account_id': _acc_by_code(E, 'INPUT_IGST').id,
        'taxable_paise': 1_000, 'tax_paise': 180, 'reason': 'Scope cut agreed'})
    assert cn.status_code == 422 and 'cannot hold Output GST' in cn.text, cn.text
    ok = write(admin, 'post', '/api/sales/credit-notes', {
        'entity_id': E, 'client_id': sa['client_id'], 'project_id': pid, 'note_number': 'CN2', 'note_date': '2026-10-12',
        'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'], 'tax_account_id': _acc_by_code(E, 'OUTPUT_IGST').id,
        'taxable_paise': 1_000, 'tax_paise': 180, 'reason': 'Scope cut agreed'})
    assert ok.status_code == 200, ok.text


def test_balance_sheet_splits_retained_and_current_year_earnings(admin):
    # The balance sheet lumped all profit together, and its Equity section on screen left it out entirely.
    E, P, sa, base = _sales_setup(admin)
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'OLD1', 'invoice_date': '2026-03-20', 'due_date': '2026-04-19', 'supply_type': 'intra', 'lines': _lines(sa, 300_000)}))
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'NEW1', 'invoice_date': '2026-05-20', 'due_date': '2026-06-19', 'supply_type': 'intra', 'lines': _lines(sa, 100_000)}))
    bs = admin.get(f'/api/books/reports/balance-sheet?entity_id={E}&as_of=2026-10-31').json()
    assert bs['financial_year_start'] == '2026-04-01'
    assert (bs['retained_earnings_paise'], bs['current_year_earnings_paise']) == (300_000, 100_000)
    assert bs['retained_net_profit_paise'] == 400_000 and bs['balanced']
    march = admin.get(f'/api/books/reports/balance-sheet?entity_id={E}&as_of=2026-03-31').json()
    assert march['financial_year_start'] == '2025-04-01'
    assert (march['retained_earnings_paise'], march['current_year_earnings_paise']) == (0, 300_000)
    csv = admin.get(f'/api/books/reports/export.csv?entity_id={E}&kind=balance-sheet&as_of=2026-10-31').text
    assert 'Retained earnings (before this financial year)' in csv and 'Current year earnings' in csv
    js = open('studioos/static/reports.js', encoding='utf-8').read()
    assert 'Current year earnings' in js and 'd.retained_earnings_paise' in js


def test_gstr1_has_an_hsn_sac_summary_and_gstr3b_shows_each_tax(admin):
    # GSTR-1 had no HSN / SAC summary (table 12), and the GSTR-3B screen showed totals only.
    E, P, sa, base = _sales_setup(admin)
    lines = [{'income_account_id': sa['rev_id'], 'description': 'Design', 'sac_hsn': '998391', 'quantity': 2, 'rate_paise': 50_000, 'tax_rate_bps': 1800},
             {'income_account_id': sa['rev_id'], 'description': 'Site visit', 'sac_hsn': '', 'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800}]
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'H1', 'invoice_date': '2026-10-01', 'due_date': '2026-10-31', 'supply_type': 'intra', 'lines': lines}))
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**base, 'invoice_number': 'H2', 'invoice_date': '2026-10-02', 'due_date': '2026-11-01', 'supply_type': 'inter', 'place_of_supply': 'Maharashtra (27)', 'lines': lines[:1]}))
    g = admin.get(f'/api/books/reports/gstr1?entity_id={E}&date_from=2026-10-01&date_to=2026-10-31').json()
    first, blank = g['hsn_summary']
    assert (first['sac_hsn'], first['tax_rate_bps'], first['quantity_milli']) == ('998391', 1800, 4000)
    assert (first['taxable_paise'], first['cgst_paise'], first['sgst_paise'], first['igst_paise']) == (200_000, 9_000, 9_000, 18_000)
    assert blank['sac_hsn'] == '' and blank['taxable_paise'] == 10_000 and g['lines_without_hsn'] == 1
    csv = admin.get(f'/api/books/reports/export.csv?entity_id={E}&kind=gstr1&date_from=2026-10-01&date_to=2026-10-31').text
    assert 'HSN / SAC' in csv and '998391' in csv and 'Not given' in csv
    js = open('studioos/static/reports.js', encoding='utf-8').read()
    assert 'HSN / SAC summary' in js and 'Output GST (3.1)' in js and 'Eligible ITC (4)' in js


def test_gstr1_credit_notes_show_cgst_sgst_igst(admin):
    # Credit note rows in GSTR-1 (and its spreadsheet) left the CGST, SGST and IGST columns blank.
    E, P, sa, base = _sales_setup(admin)
    _approve(admin, write(admin, 'post', '/api/sales/credit-notes', {'entity_id': E, 'client_id': sa['client_id'], 'project_id': P, 'note_number': 'CN9', 'note_date': '2026-10-12', 'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'], 'tax_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'], 'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Scope cut agreed'}))
    g = admin.get(f'/api/books/reports/gstr1?entity_id={E}&date_from=2026-10-01&date_to=2026-10-31').json()
    note = g['credit_notes'][0]
    assert (note['cgst_paise'], note['sgst_paise'], note['igst_paise']) == (900, 900, 0)
    assert (g['totals']['cgst_paise'], g['totals']['sgst_paise']) == (-900, -900)
    csv = admin.get(f'/api/books/reports/export.csv?entity_id={E}&kind=gstr1&date_from=2026-10-01&date_to=2026-10-31').text
    row = next(line for line in csv.splitlines() if line.startswith('Credit note'))
    assert ',9.00,9.00,0.00,18.00,' in row, row


def test_client_retainer_goes_to_a_liability_account(admin):
    # A retainer could be posted to an income account, counting it as earned before any work was invoiced.
    E, P, sa, base = _sales_setup(admin)
    with SessionLocal() as db:
        bank = db.query(GLAccount).filter_by(entity_id=E, kind='bank').first().id
        adv = GLAccount(entity_id=E, code='2300', name='Client Retainers', kind='liability', active=True, posting_allowed=True)
        db.add(adv); db.commit(); adv = adv.id
    body = {'entity_id': E, 'client_id': sa['client_id'], 'project_id': P, 'deposit_account_id': bank,
            'amount_paise': 20_000, 'receipt_date': '2026-10-15', 'reference': 'ADV1'}
    r = write(admin, 'post', '/api/sales/advances', {**body, 'advance_account_id': sa['rev_id']})
    assert r.status_code == 422 and 'not a liability account' in r.text, r.text
    assert write(admin, 'post', '/api/sales/advances', {**body, 'advance_account_id': adv}).status_code == 200


def test_sales_and_credits_post_only_to_income_or_expense_accounts(admin):
    # An invoice line or credit note could name a bank or the receivables account as its income account.
    from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
    E, pid, vid = _setup_with_chart(admin)
    sa = _setup_sales_accounts(E)
    bank_like = sa['ar_id']
    inv = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': E, 'client_id': sa['client_id'], 'project_id': pid, 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'], 'invoice_number': 'I1', 'invoice_date': '2026-10-01',
        'due_date': '2026-10-31', 'supply_type': 'intra',
        'lines': [{**_lines(sa, 100_000)[0], 'income_account_id': bank_like}]})
    assert inv.status_code == 422 and 'not an income account' in inv.text, inv.text
    cn = write(admin, 'post', '/api/sales/credit-notes', {
        'entity_id': E, 'client_id': sa['client_id'], 'project_id': pid, 'note_number': 'CN1', 'note_date': '2026-10-12',
        'ar_account_id': sa['ar_id'], 'income_account_id': bank_like, 'taxable_paise': 1_000, 'tax_paise': 0, 'reason': 'Scope cut agreed'})
    assert cn.status_code == 422 and 'not an income account' in cn.text, cn.text
    vc = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_vendor_credit', 'evidence': 'test', 'data': {
        'entity_id': E, 'supplier_id': vid, 'project_id': pid, 'note_number': 'DN1', 'note_date': '2026-10-12',
        'ap_account_id': _acc_by_code(E, '2100').id, 'expense_account_id': sa['rev_id'],
        'taxable_paise': 1_000, 'tax_paise': 0, 'reason': 'Damaged bags returned'}})
    assert vc.status_code == 422 and 'cannot take a supplier credit' in vc.text, vc.text
