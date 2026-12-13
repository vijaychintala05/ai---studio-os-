"""Round 14: money and data checks in Books. Fictional data only."""
from sqlalchemy import select

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _approve(admin, res):
    assert res.status_code == 200, res.text
    tid = res.json()['ticket_id']
    ok = write(admin, 'post', f'/api/tickets/{tid}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text
    return ok


def _journal(admin, entity_id, lines, ref='MJ-R14'):
    return write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': '2026-11-15', 'reference': ref,
        'narration': 'Fictional adjustment', 'lines': lines})


def test_manual_journal_cannot_post_to_accounts_payable(admin):
    """A journal straight to Accounts Payable left the ledger owing a supplier ₹50 that no bill, ageing report or
    supplier statement showed."""
    entity_id, vendor_id, exp_id, _, _ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        ap_id = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.code == '2000'))
    res = _journal(admin, entity_id, [
        {'account_id': exp_id, 'side': 'debit', 'amount_paise': 5_000},
        {'account_id': ap_id, 'side': 'credit', 'amount_paise': 5_000, 'supplier_id': vendor_id}])
    assert res.status_code in (400, 422), res.text
    assert 'supplier credit' in res.text
    opts = admin.get('/api/books/journal-options').json()
    ap = next(a for a in opts['accounts'] if a['id'] == ap_id)
    assert ap.get('control') is True
    assert not next(a for a in opts['accounts'] if a['id'] == exp_id).get('control')


def test_manual_journal_cannot_post_to_accounts_receivable(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': 'FICT-R14-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800}]}))
    res = _journal(admin, entity_id, [
        {'account_id': sa['ar_id'], 'side': 'debit', 'amount_paise': 5_000},
        {'account_id': sa['rev_id'], 'side': 'credit', 'amount_paise': 5_000}])
    assert res.status_code in (400, 422), res.text
    assert 'credit note' in res.text


def test_bank_charges_posted_by_journal_can_be_matched_to_the_statement(admin):
    """Bank charges and interest are entered as manual journals, but no journal could be matched to its statement
    line, so the bank reconciliation stayed open forever."""
    from studioos.accounting_kernel import _bank_movement
    from studioos.db import FinanceManualJournal, RegisteredBank
    entity_id, _, exp_id, _, _ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        bank = db.scalar(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id))
        bank_id, bank_gl = bank.id, bank.gl_account_id
    _approve(admin, _journal(admin, entity_id, [
        {'account_id': exp_id, 'side': 'debit', 'amount_paise': 1_180},
        {'account_id': bank_gl, 'side': 'credit', 'amount_paise': 1_180}], ref='BANK-CHG'))
    with SessionLocal() as db:
        jid = db.scalar(select(FinanceManualJournal.journal_id).where(FinanceManualJournal.reference == 'BANK-CHG'))
        assert _bank_movement(db, bank_id, jid) == -1_180


def _unregistered_supplier():
    from studioos.db import Party
    with SessionLocal() as db:
        p = Party(kind='vendor', name='Fictional Local Carpenter')
        db.add(p)
        db.commit()
        return p.id


def test_a_bill_from_a_supplier_without_gstin_cannot_claim_gst(admin):
    """An unregistered supplier cannot charge GST, so its 18% went into GSTR-3B as credit that can't be claimed."""
    entity_id, _, acc1, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        for code, name in (('INPUT_CGST', 'Input CGST'), ('INPUT_SGST', 'Input SGST')):
            db.add(GLAccount(entity_id=entity_id, code=code, name=name, kind='input_tax', active=True, posting_allowed=True))
        db.commit()
    base = {'entity_id': entity_id, 'supplier_id': _unregistered_supplier(), 'invoice_number': 'FICT-R14-B1',
            'bill_date': '2026-11-10', 'due_date': '2026-12-10', 'payment_terms_days': 30,
            'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional joinery',
                       'amount_paise': 100_000, 'tax_rate_bps': 1800}], 'amount_paise': 118_000}
    res = write(admin, 'post', '/api/books/bills', base)
    assert res.status_code == 422 and 'GSTIN' in res.text, res.text
    no_gst = {**base, 'amount_paise': 100_000,
              'lines': [{**base['lines'][0], 'tax_rate_bps': 0}]}
    assert write(admin, 'post', '/api/books/bills', no_gst).status_code == 200


def test_an_expense_without_a_registered_supplier_cannot_claim_gst(admin):
    from tests.test_finance_expense import expense_data
    from tests.test_money_document_dates import draft
    entity_id, _, acc1, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        for code, name in (('INPUT_CGST', 'Input CGST'), ('INPUT_SGST', 'Input SGST')):
            db.add(GLAccount(entity_id=entity_id, code=code, name=name, kind='input_tax', active=True, posting_allowed=True))
        db.commit()
    base = expense_data(admin, entity_id, project_id=proj_id, expense_account_id=acc1, request_key='fict-r14-gst-exp-1',
                        vendor_id=_unregistered_supplier())
    payload = {**base, 'tax_mode': 'exclusive', 'amount_paise': 11_800,
               'lines': [{'expense_account_id': acc1, 'description': 'Fictional hardware', 'amount_paise': 10_000,
                          'tax_bps': 1800}]}
    res = draft(admin, 'finance_expense', payload)
    assert res.status_code == 422 and 'GSTIN' in res.text, res.text


def test_a_bill_from_another_state_carries_igst(admin):
    """A Maharashtra supplier's bill entered as CGST + SGST put the credit under the wrong taxes in GSTR-3B."""
    from studioos.db import Party
    entity_id, _, acc1, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        for code, name in (('INPUT_CGST', 'Input CGST'), ('INPUT_SGST', 'Input SGST'), ('INPUT_IGST', 'Input IGST')):
            db.add(GLAccount(entity_id=entity_id, code=code, name=name, kind='input_tax', active=True, posting_allowed=True))
        mh = Party(kind='vendor', name='Fictional Mumbai Hardware', gstin='27AABCM1234F1Z5')
        db.add(mh)
        db.commit()
        mh_id = mh.id
    base = {'entity_id': entity_id, 'supplier_id': mh_id, 'invoice_number': 'FICT-R14-MH1',
            'bill_date': '2026-11-10', 'due_date': '2026-12-10', 'payment_terms_days': 30, 'supply_type': 'intra',
            'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional hinges',
                       'amount_paise': 100_000, 'tax_rate_bps': 1800}], 'amount_paise': 118_000}
    res = write(admin, 'post', '/api/books/bills', base)
    assert res.status_code == 422 and 'IGST' in res.text, res.text
    assert write(admin, 'post', '/api/books/bills', {**base, 'supply_type': 'inter'}).status_code == 200
    opts = admin.get('/api/books/bill-options').json()
    assert next(c for c in opts['companies'] if c['id'] == entity_id)['state_code'] == '29'


def test_an_expense_from_another_state_uses_that_state_as_place_of_supply(admin):
    from studioos.db import Party
    from tests.test_finance_expense import expense_data
    from tests.test_money_document_dates import draft
    entity_id, _, acc1, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        for code, name in (('INPUT_CGST', 'Input CGST'), ('INPUT_SGST', 'Input SGST'), ('INPUT_IGST', 'Input IGST')):
            db.add(GLAccount(entity_id=entity_id, code=code, name=name, kind='input_tax', active=True, posting_allowed=True))
        mh = Party(kind='vendor', name='Fictional Mumbai Hardware', gstin='27AABCM1234F1Z5')
        db.add(mh)
        db.commit()
        mh_id = mh.id
    base = expense_data(admin, entity_id, project_id=proj_id, expense_account_id=acc1, request_key='fict-r14-mh-exp-1',
                        vendor_id=mh_id)
    payload = {**base, 'tax_mode': 'exclusive', 'amount_paise': 11_800,
               'lines': [{'expense_account_id': acc1, 'description': 'Fictional hinges', 'amount_paise': 10_000,
                          'tax_bps': 1800}]}
    res = draft(admin, 'finance_expense', payload)
    assert res.status_code == 422 and 'Maharashtra (27)' in res.text, res.text
    assert draft(admin, 'finance_expense', {**payload, 'place_of_supply': '27'}).status_code == 200


def test_tds_register_shows_each_suppliers_pan(admin):
    """Form 26Q is filed against the supplier's PAN; the register left it out, so a missing PAN went unseen."""
    from studioos.db import Party
    entity_id, _, acc1, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        withpan = Party(kind='vendor', name='Fictional Design Consultant', pan='ABCPD1234F')
        nopan = Party(kind='vendor', name='Fictional Site Contractor')
        tds = GLAccount(entity_id=entity_id, code='TDS_PAYABLE', name='TDS Payable', kind='liability',
                        active=True, posting_allowed=True)
        db.add_all([withpan, nopan, tds])
        db.commit()
        ids = (withpan.id, nopan.id)
    for n, sid in enumerate(ids):
        _approve(admin, write(admin, 'post', '/api/books/bills', {
            'entity_id': entity_id, 'supplier_id': sid, 'invoice_number': f'FICT-R14-TDS{n}',
            'bill_date': '2026-11-10', 'due_date': '2026-12-10', 'payment_terms_days': 30,
            'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional work', 'amount_paise': 100_000}],
            'tds_section': '194C', 'tds_paise': 1_000, 'amount_paise': 99_000}))
    reg = admin.get(f'/api/books/reports/tds-register?entity_id={entity_id}').json()
    assert {r['supplier_name']: r['pan'] for r in reg['rows']} == {
        'Fictional Design Consultant': 'ABCPD1234F', 'Fictional Site Contractor': ''}
    assert reg['suppliers_without_pan'] == ['Fictional Site Contractor']
    csv = admin.get(f'/api/books/reports/export.csv?kind=tds-register&entity_id={entity_id}').text
    assert 'PAN' in csv.splitlines()[0] and 'ABCPD1234F' in csv
