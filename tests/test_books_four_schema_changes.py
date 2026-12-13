"""Four Books changes that needed the database (version 88), checked end to end through approvals:
decimal quantities on quotes and invoices, writing off a bad debt, CGST and SGST on credit notes, and removing a
monthly budget. Fictional data only.
"""
from sqlalchemy import create_engine, inspect, select, text

from studioos.accounting_kernel import trial_balance
from studioos.db import Base, GLAccount, GLLine, Party, SalesInvoiceLine, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.quantity import line_amount, parse_quantity, qty_text, whole_part
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

OK = {'confirmed': [], 'note': 'ok'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    done = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", OK)
    assert done.status_code == 200, done.text
    return done.json()


def _invoice_payload(entity_id, proj_id, sa, number, lines, **extra):
    return {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
            'invoice_number': number, 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
            'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
            'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
            'rounding_account_id': sa['rnd_id'],
            'lines': [{'income_account_id': sa['rev_id'], 'description': 'Wall panelling', 'sac_hsn': '998391',
                       'tax_rate_bps': 1800, **ln} for ln in lines], **extra}


# ------------------------------------------------------------------------------------------------ quantities

def test_quantity_helpers():
    assert parse_quantity(3, 'Q') == 3000
    assert parse_quantity('2.5', 'Q') == 2500
    assert parse_quantity(12.75, 'Q') == 12750
    assert parse_quantity('0.001', 'Q') == 1
    for bad in ('2.5001', 0, -1, 'abc', None, True, [], 'nan', 'inf'):
        try:
            parse_quantity(bad, 'Q')
        except ValueError:
            continue
        raise AssertionError(f'{bad!r} was accepted')
    assert qty_text(2500) == '2.5' and qty_text(3000) == '3' and qty_text(12750) == '12.75' and qty_text(1) == '0.001'
    assert line_amount(2500, 10_001) == 25_003      # 25,002.5 paise rounds up
    assert whole_part(2500) == 3 and whole_part(400) == 1 and whole_part(2000) == 2


def test_invoice_with_decimal_quantity_posts_exact_amount(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    payload = _invoice_payload(entity_id, proj_id, sa, 'INV-DEC-1',
                               [{'quantity': 2.5, 'rate_paise': 120_000}, {'quantity': '12.75', 'rate_paise': 8_000}])
    _approve(admin, write(admin, 'post', '/api/sales/invoices', payload))
    inv = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]
    # 2.5 x 1,200 = 3,000; 12.75 x 80 = 1,020
    assert inv['subtotal_paise'] == 300_000 + 102_000
    assert [ln['quantity'] for ln in inv['lines']] == [2.5, 12.75]
    with SessionLocal() as db:
        rows = db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv['id'])
                          .order_by(SalesInvoiceLine.id)).all()
        assert [(r.quantity, r.quantity_milli) for r in rows] == [(3, 2500), (13, 12750)]
        tb = trial_balance(db, entity_id)
        assert tb['total_debit_paise'] == tb['total_credit_paise']
    pdf = admin.get(f"/api/sales/invoices/{inv['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')


def test_decimal_quantity_limits_are_plain(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    too_fine = write(admin, 'post', '/api/sales/invoices',
                     _invoice_payload(entity_id, proj_id, sa, 'INV-DEC-2', [{'quantity': 1.2345, 'rate_paise': 100}]))
    assert too_fine.status_code == 422 and 'three digits' in too_fine.text
    tiny = write(admin, 'post', '/api/sales/invoices',
                 _invoice_payload(entity_id, proj_id, sa, 'INV-DEC-3', [{'quantity': 0.001, 'rate_paise': 1}]))
    assert tiny.status_code == 422 and 'less than one paisa' in tiny.text


def test_quote_with_decimal_quantity(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    base = {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
            'quote_number': 'QT-DEC-1', 'quote_date': '2026-11-10', 'valid_until': '2026-12-10',
            'lines': [{'description': 'False ceiling', 'sac_hsn': '998391', 'quantity': 42.5,
                       'rate_paise': 9_000, 'tax_rate_bps': 1800}], 'note': ''}
    _approve(admin, write(admin, 'post', '/api/sales/quotes', base))
    quote = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'][0]
    assert quote['subtotal_paise'] == 382_500 and quote['lines'][0]['quantity'] == 42.5
    pdf = admin.get(f"/api/sales/quotes/{quote['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')


def test_old_whole_number_lines_still_read(admin):
    """Lines saved before v88 have no quantity_milli; they read as their whole number."""
    from studioos.quantity import line_milli
    assert line_milli({'quantity': 4}) == 4000
    assert line_milli({'quantity': 4, 'quantity_milli': None}) == 4000
    assert line_milli({'quantity': 3, 'quantity_milli': 2500}) == 2500


def test_v88_upgrade_matches_fresh_schema(tmp_path):
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    apply_migrations(fresh)
    upgraded = create_engine(f"sqlite:///{tmp_path / 'upgraded.db'}")
    Base.metadata.create_all(upgraded)
    with upgraded.begin() as conn:
        conn.execute(text('DROP TABLE sales_invoice_write_offs'))
        conn.execute(text('DROP TABLE finance_account_budget_clears'))
        # Rebuild the four tables as they were at v87, without the new columns (they are empty here).
        for table, col in (('sales_quote_lines', 'quantity_milli'), ('sales_invoice_lines', 'quantity_milli'),
                           ('sales_credit_notes', 'sgst_account_id'), ('finance_vendor_credits', 'sgst_account_id')):
            keep = ', '.join(c['name'] for c in inspect(conn).get_columns(table) if c['name'] != col)
            conn.execute(text(f'CREATE TABLE old_{table} AS SELECT {keep} FROM {table}'))
            conn.execute(text(f'DROP TABLE {table}'))
            conn.execute(text(f'ALTER TABLE old_{table} RENAME TO {table}'))
        conn.execute(text('DELETE FROM schema_migrations'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) VALUES (87, 'v87', CURRENT_TIMESTAMP)"))
    apply_migrations(upgraded)
    with upgraded.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
    assert LATEST_VERSION >= 88
    fi, ui = inspect(fresh), inspect(upgraded)
    assert set(fi.get_table_names()) == set(ui.get_table_names())
    for tbl in ('sales_quote_lines', 'sales_invoice_lines', 'sales_credit_notes', 'finance_vendor_credits',
                'sales_invoice_write_offs', 'finance_account_budget_clears'):
        assert {c['name'] for c in fi.get_columns(tbl)} == {c['name'] for c in ui.get_columns(tbl)}, tbl
    # The new quantity column refuses zero on an upgraded database too.
    with upgraded.begin() as conn:
        try:
            conn.execute(text('INSERT INTO sales_quote_lines(quote_id, description, sac_hsn, quantity, quantity_milli, '
                              "rate_paise, tax_rate_bps, line_total_paise) VALUES (1, 'x', '', 1, 0, 1, 0, 1)"))
        except Exception:
            pass
        else:
            raise AssertionError('quantity_milli 0 was accepted')


# ------------------------------------------------------------------------------------------------ credit note GST

def _gl(journal_id):
    with SessionLocal() as db:
        return sorted((l.account_id, l.side, l.amount_paise)
                      for l in db.scalars(select(GLLine).where(GLLine.journal_id == journal_id)).all())


def _note(admin, entity_id, proj_id, sa, number, **extra):
    data = {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'note_number': number,
            'note_date': '2026-11-20', 'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'],
            'taxable_paise': 10_000, 'tax_paise': 1_801, 'reason': 'Fictional damaged panel', **extra}
    return write(admin, 'post', '/api/sales/credit-notes', data)


def test_credit_note_against_intra_invoice_splits_cgst_and_sgst(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _approve(admin, write(admin, 'post', '/api/sales/invoices',
                          _invoice_payload(entity_id, proj_id, sa, 'INV-CN-1', [{'quantity': 2, 'rate_paise': 100_000}])))
    inv = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]
    # No GST account given: the invoice's CGST and SGST accounts are used, half each.
    done = _approve(admin, _note(admin, entity_id, proj_id, sa, 'CN-SPLIT-1', invoice_id=inv['id']))
    with SessionLocal() as db:
        from studioos.db import SalesCreditNote
        cn = db.scalars(select(SalesCreditNote).where(SalesCreditNote.note_number == 'CN-SPLIT-1')).one()
        assert (cn.tax_account_id, cn.sgst_account_id) == (sa['cgst_id'], sa['sgst_id'])
        jid = cn.journal_id
    assert (sa['cgst_id'], 'debit', 900) in _gl(jid) and (sa['sgst_id'], 'debit', 901) in _gl(jid)
    g1 = admin.get(f'/api/books/reports/gstr1?entity_id={entity_id}').json()
    assert g1['totals']['cgst_paise'] == inv['cgst_paise'] - 900
    assert g1['totals']['sgst_paise'] == inv['sgst_paise'] - 901
    assert g1['totals']['igst_paise'] == 0
    pdf = admin.get(f"/api/sales/credit-notes/{cn.id}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
    assert done


def test_credit_note_without_invoice_can_split_or_not(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    same = _note(admin, entity_id, proj_id, sa, 'CN-SPLIT-2', tax_account_id=sa['cgst_id'], sgst_account_id=sa['cgst_id'])
    assert same.status_code == 422 and 'different accounts' in same.text
    _approve(admin, _note(admin, entity_id, proj_id, sa, 'CN-SPLIT-3', tax_account_id=sa['cgst_id'],
                          sgst_account_id=sa['sgst_id']))
    _approve(admin, _note(admin, entity_id, proj_id, sa, 'CN-ONE-4', tax_account_id=sa['igst_id']))
    with SessionLocal() as db:
        from studioos.db import SalesCreditNote
        split, one = (db.scalars(select(SalesCreditNote).where(SalesCreditNote.note_number == n)).one()
                      for n in ('CN-SPLIT-3', 'CN-ONE-4'))
        assert one.sgst_account_id is None
        split_j, one_j = split.journal_id, one.journal_id
    assert [x for x in _gl(split_j) if x[0] in (sa['cgst_id'], sa['sgst_id'])] == sorted(
        [(sa['cgst_id'], 'debit', 900), (sa['sgst_id'], 'debit', 901)])
    assert (sa['igst_id'], 'debit', 1_801) in _gl(one_j)
    with SessionLocal() as db:
        tb = trial_balance(db, entity_id)
        assert tb['total_debit_paise'] == tb['total_credit_paise']


def test_supplier_credit_can_split_input_gst(admin):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        # The company's own Accounts Payable, which the supplier's bills use (round 14).
        ap_id = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.code == '2000'))
        icg = GLAccount(entity_id=entity_id, code='1401', name='Input CGST', kind='input_tax', active=True, posting_allowed=True)
        isg = GLAccount(entity_id=entity_id, code='1402', name='Input SGST', kind='input_tax', active=True, posting_allowed=True)
        db.add_all([icg, isg])
        db.commit()
        icg_id, isg_id = icg.id, isg.id
    _approve(admin, write(admin, 'post', '/api/sales/vendor-credits', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'project_id': proj_id, 'note_number': 'SC-SPLIT-1',
        'note_date': '2026-11-20', 'ap_account_id': ap_id, 'expense_account_id': exp_id, 'tax_account_id': icg_id,
        'sgst_account_id': isg_id, 'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional return'}))
    with SessionLocal() as db:
        from studioos.db import FinanceVendorCredit
        vc = db.scalars(select(FinanceVendorCredit).where(FinanceVendorCredit.note_number == 'SC-SPLIT-1')).one()
        jid = vc.journal_id
    assert (icg_id, 'credit', 900) in _gl(jid) and (isg_id, 'credit', 900) in _gl(jid)


# ------------------------------------------------------------------------------------------------ bad debts

def _posted_invoice(admin, number='INV-WO-1'):
    entity_id, _, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _approve(admin, write(admin, 'post', '/api/sales/invoices',
                          _invoice_payload(entity_id, proj_id, sa, number, [{'quantity': 1, 'rate_paise': 100_000}])))
    inv = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]
    return entity_id, exp_id, sa, inv


def _propose(admin, kind, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _write_off(admin, inv, exp_id, amount, key='wo-1', **extra):
    return _propose(admin, 'sales_write_off', {'invoice_id': inv['id'], 'expense_account_id': exp_id,
                                               'amount_paise': amount, 'write_off_date': '2026-12-01',
                                               'reason': 'Client closed down', 'idempotency_key': key, **extra})


def test_bad_debt_write_off_lowers_what_is_owed_and_can_be_undone(admin):
    entity_id, exp_id, sa, inv = _posted_invoice(admin)
    total = inv['total_paise']
    _approve(admin, _write_off(admin, inv, exp_id, 40_000))
    hist = admin.get(f"/api/sales/invoices/{inv['id']}/payment-history").json()
    assert hist['owed_paise'] == total - 40_000
    assert any(r.get('method') == 'Bad debt written off' and not r.get('reversed') for r in hist['rows'])
    assert any(a['id'] == exp_id for a in hist['expense_accounts'])
    stmt = admin.get(f"/api/sales/clients/{sa['client_id']}/statement?entity_id={entity_id}").json()
    assert any(row.get('kind') == 'write_off' for row in stmt['account']['activity'])
    with SessionLocal() as db:
        tb = trial_balance(db, entity_id)
        assert tb['total_debit_paise'] == tb['total_credit_paise']
    # More than is still owed is refused, in plain words.
    too_much = _write_off(admin, inv, exp_id, total, key='wo-2')
    assert too_much.status_code == 422, too_much.text
    # An invoice with a live write-off cannot be reversed; undo the write-off first.
    with SessionLocal() as db:
        from studioos.db import SalesInvoiceWriteOff
        wo = db.scalar(select(SalesInvoiceWriteOff).where(SalesInvoiceWriteOff.invoice_id == inv['id']))
    _approve(admin, _propose(admin, 'sales_reverse_write_off', {'write_off_id': wo.id, 'reason': 'Client paid after all'}))
    assert admin.get(f"/api/sales/invoices/{inv['id']}/payment-history").json()['owed_paise'] == total
    again = _propose(admin, 'sales_reverse_write_off', {'write_off_id': wo.id, 'reason': 'Client paid after all'})
    assert again.status_code == 422, again.text


def test_write_off_needs_an_expense_account_and_a_reason(admin):
    entity_id, exp_id, sa, inv = _posted_invoice(admin, 'INV-WO-2')
    wrong = _write_off(admin, inv, sa['rev_id'], 10_000)
    assert wrong.status_code == 422 and 'expense' in wrong.text.lower(), wrong.text
    short = _write_off(admin, inv, exp_id, 10_000, reason='no')
    assert short.status_code == 422, short.text
    future = _write_off(admin, inv, exp_id, 10_000, write_off_date='2099-01-01')
    assert future.status_code == 422, future.text


def test_invoice_with_live_write_off_cannot_be_reversed(admin):
    entity_id, exp_id, sa, inv = _posted_invoice(admin, 'INV-WO-3')
    _approve(admin, _write_off(admin, inv, exp_id, 5_000))
    rev = _propose(admin, 'sales_reverse_invoice', {'invoice_id': inv['id'], 'reason': 'Raised by mistake'})
    assert rev.status_code == 422 and 'write-off' in rev.text, rev.text


# ------------------------------------------------------------------------------------------------ budgets

def test_a_monthly_budget_can_be_removed_and_set_again(admin):
    entity_id, exp_id, sa, inv = _posted_invoice(admin, 'INV-BUD-1')
    budget = {'entity_id': entity_id, 'account_id': exp_id, 'fiscal_year': '2026-27', 'year_month': '2026-11',
              'budget_paise': 50_000, 'note': ''}
    url = f'/api/books/reports/budget-vs-actual?entity_id={entity_id}&year_month=2026-11'
    clear = {'entity_id': entity_id, 'account_id': exp_id, 'year_month': '2026-11', 'reason': 'No longer needed'}
    none_yet = _propose(admin, 'finance_clear_account_budget', clear)
    assert none_yet.status_code == 422 and 'no budget' in none_yet.text, none_yet.text
    _approve(admin, _propose(admin, 'finance_account_budget', budget))
    assert [r['account_id'] for r in admin.get(url).json()['rows']] == [exp_id]
    _approve(admin, _propose(admin, 'finance_clear_account_budget', clear))
    assert admin.get(url).json()['rows'] == []
    twice = _propose(admin, 'finance_clear_account_budget', clear)
    assert twice.status_code == 422, twice.text
    # Setting it again later brings it back.
    _approve(admin, _propose(admin, 'finance_account_budget', {**budget, 'budget_paise': 60_000}))
    rows = admin.get(url).json()['rows']
    assert [(r['account_id'], r['budget_paise']) for r in rows] == [(exp_id, 60_000)]
