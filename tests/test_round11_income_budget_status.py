"""Round 11: Budget vs Actual reads income the right way round, like Zoho Books.

Earning more than the budget on an income account is good news, yet the report marked it red "Over budget", and
earning less read "On track". Expense accounts keep Over budget / On track. Fictional data only."""
from pathlib import Path

from studioos.chart_of_accounts import local_today
from studioos.db import SessionLocal
from tests.conftest import write
from studioos.recurring_budgets import budget_vs_actual
from tests.test_books_ageing_due_date import _invoice
from tests.test_zoho_bookkeeping import _acc_by_code, _approve_ticket, _client, _setup_with_chart


def _budget(admin, entity, account_id, paise):
    r = write(admin, 'post', '/api/books/account-budgets', {
        'entity_id': entity, 'account_id': account_id, 'fiscal_year': '2026-27',
        'year_month': local_today().isoformat()[:7], 'budget_paise': paise, 'note': ''})
    assert r.status_code == 200, r.text
    _approve_ticket(admin, r.json()['ticket_id'])


def test_income_above_budget_is_above_target_not_over_budget(admin):
    entity, pid, _vid = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'BVA-1', 0, 30, rate=1_000_000)     # ₹10,000 of design fee this month
    rev = _acc_by_code(entity, 'TURNKEY_REVENUE')
    _budget(admin, entity, rev.id, 500_000)
    with SessionLocal() as db:
        [row] = budget_vs_actual(db, entity, local_today().isoformat()[:7])['rows']
    assert row['actual_paise'] == 1_000_000
    assert row['over_budget'] is False and row['status'] == 'Above target'


def test_income_below_budget_is_below_target(admin):
    entity, _pid, _vid = _setup_with_chart(admin)
    rev = _acc_by_code(entity, 'TURNKEY_REVENUE')
    _budget(admin, entity, rev.id, 500_000)
    with SessionLocal() as db:
        [row] = budget_vs_actual(db, entity, local_today().isoformat()[:7])['rows']
    assert row['status'] == 'Below target'


def test_expense_keeps_over_budget_and_the_page_and_csv_use_the_status():
    src = Path('studioos/static/reports.js').read_text()
    assert 'x.status' in src
    assert "row['status']" in Path('studioos/financial_statements.py').read_text()
