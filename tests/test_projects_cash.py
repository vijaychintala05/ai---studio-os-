"""Projects and Cash tell the same story (BOOKS_PROJECTS_GAPS.md, "where Projects and Cash should work together").

Each test makes money move in Books and reads it on the project, in the Books reports and in the month-end check.
Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import FinancePurchaseOrder, SessionLocal

from .conftest import write
from .test_books_date_order import INVOICE_DATE, _approve, _propose, _receipt, sales  # noqa: F401  (sales is a fixture)
from .test_books_projects_one_truth import ok, propose
from .test_v098_universal_accounting import propose as books_propose
from .test_zoho_bookkeeping import _setup_with_chart


def _advance(admin, s, amount, key):
    _approve(admin, _propose(admin, 'sales_advance', {
        'entity_id': s['entity_id'], 'client_id': s['client_id'], 'project_id': s['project_id'],
        'deposit_account_id': s['bank_id'], 'advance_account_id': s['adv_acc_id'], 'amount_paise': amount,
        'receipt_date': INVOICE_DATE, 'reference': key.upper(), 'idempotency_key': key}))


def test_a_project_shows_its_cash_the_same_as_the_books_cash_flow(admin, sales):
    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, INVOICE_DATE, 'fict-cash-rcpt')))   # ₹100 in
    _advance(admin, sales, 50_000, 'fict-cash-adv')                                                      # ₹500 in, not yet used

    acc = admin.get(f"/api/books/projects/{sales['project_id']}/accounting").json()
    cash = acc['cash']
    assert (cash['cash_in_paise'], cash['paid_out_paise'], cash['cash_position_paise']) == (60_000, 0, 60_000)
    assert cash['client_advances_unused_paise'] == 50_000

    flow = admin.get(f"/api/books/reports/cash-flow?entity_id={sales['entity_id']}&project_id={sales['project_id']}").json()
    assert (flow['inflow_paise'], flow['outflow_paise'], flow['net_cash_change_paise']) == (
        cash['cash_in_paise'], cash['paid_out_paise'], cash['cash_position_paise'])
    whole = admin.get(f"/api/books/reports/cash-flow?entity_id={sales['entity_id']}").json()
    assert whole['inflow_paise'] >= flow['inflow_paise']
    csv = admin.get(f"/api/books/reports/export.csv?entity_id={sales['entity_id']}&kind=cash-flow&project_id={sales['project_id']}")
    assert csv.status_code == 200 and '600.00' in csv.text

    month = admin.get(f"/api/books/month-end?entity_id={sales['entity_id']}&year_month={INVOICE_DATE[:7]}").json()
    loose = next(i for i in month['items'] if i['key'] == 'project_loose_cash')
    assert loose['status'] == 'attention' and 'client advance not yet used' in loose['detail']
    untagged = next(i for i in month['items'] if i['key'] == 'spending_without_project')
    assert untagged['status'] in ('ok', 'attention') and untagged['view'] == 'ledger'


def test_a_new_cost_on_a_finished_project_is_flagged_for_the_reviewer(admin):
    entity, pid, vid = _setup_with_chart(admin)
    ok(admin, propose(admin, 'update_project', {'id': pid, 'stage': 'Completed'})['ticket_id'])
    r = books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                            'po_number': 'FIN-DONE-1', 'amount_paise': 100_000})
    ticket = admin.get(f"/api/tickets/{r['ticket_id']}").json()
    flags = [f for item in ticket['items'] for f in (item.get('flags') or [])]
    assert any('This project is finished' in f and 'Completed' in f for f in flags), flags
    # A warning only: the order can still be approved.
    ok(admin, r['ticket_id'])
    with SessionLocal() as db:
        assert db.scalar(select(FinancePurchaseOrder.id).where(FinancePurchaseOrder.po_number == 'FIN-DONE-1'))


def test_the_project_page_and_reports_offer_the_cash_figures():
    page = open('studioos/static/projectpage.js', encoding='utf-8').read()
    assert 'Cash position (received less paid out)' in page and 'Owed to suppliers' in page and 'Petty cash spent' in page
    reports = open('studioos/static/reports.js', encoding='utf-8').read()
    assert "(tab === 'pnl' || tab === 'cf') && projectId" in reports


def test_a_bank_rule_can_suggest_a_project_and_record_expense_uses_it(admin, tmp_path, monkeypatch):
    from .test_m2_bill_form import _setup_company_and_vendor
    from .test_v0910_inventory_reconciliation import evidence_doc

    entity_id, _vendor, acc1, _, proj_id = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    rule = {'entity_id': entity_id, 'bank_id': bank_id, 'match_text': 'SITE-FICT', 'direction': 'outflow',
            'suggested_account_id': acc1, 'suggested_project_id': proj_id, 'note': 'Fictional site transfers'}

    bad = write(admin, 'post', '/api/books/bank-rules', {**rule, 'suggested_project_id': 999_999})
    assert bad.status_code == 422 and 'active project' in bad.text
    r = write(admin, 'post', '/api/books/bank-rules', rule)
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])

    imp = write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv', {
        'csv_text': 'Date,Reference,Debit,Credit\n2026-11-12,SITE-FICT transfer,250.00,\n',
        'evidence_document_id': evidence_doc(tmp_path, monkeypatch)})
    assert imp.status_code == 200, imp.text
    ok(admin, imp.json()['ticket_id'])
    feed = admin.get(f'/api/books/bank-feed/{bank_id}').json()
    hit = feed['uncategorised'][0]['rule_suggestion']
    assert hit['suggested_project_id'] == proj_id and hit['suggested_project_name']
    assert feed['rules'][0]['suggested_project_id'] == proj_id

    # A rule pointing at a finished project is flagged for the reviewer, like a cost would be.
    ok(admin, propose(admin, 'update_project', {'id': proj_id, 'stage': 'Completed'})['ticket_id'])
    r2 = write(admin, 'post', '/api/books/bank-rules', {**rule, 'match_text': 'SITE-FICT-2'})
    flags = [f for item in admin.get(f"/api/tickets/{r2.json()['ticket_id']}").json()['items'] for f in (item.get('flags') or [])]
    assert any('This project is finished' in f for f in flags), flags

    js = open('studioos/static/bankfeed.js', encoding='utf-8').read()
    assert 'name="suggested_project_id"' in js and 'openMoneyEntry(projectId' in js
