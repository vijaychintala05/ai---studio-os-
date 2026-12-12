"""Budget vs. Actual counts each entry in the month it is dated, as the Profit & Loss does (fictional data only).

Before: the report used the day an entry was approved. An expense dated 31 August and approved in December counted
against December's budget, so the same month showed one figure in the Profit & Loss and another here. A badly written
month (like 2026-8) quietly gave an empty report.
"""
from tests.conftest import write
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v098_universal_accounting import finance_setup, save


def _approve(admin, response):
    assert response.status_code == 200, response.text
    done = write(admin, 'post', f'/api/tickets/{response.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert done.status_code == 200, done.text


def test_an_expense_counts_in_the_month_it_is_dated(admin):
    company = finance_setup(admin)
    data = expense_data(admin, company, amount_paise=12_345, request_key='fictional-bva-august')
    assert data['date'] == '2026-08-31'
    save(admin, draft(admin, 'finance_expense', data).json())
    _approve(admin, write(admin, 'post', '/api/books/account-budgets', {
        'entity_id': company, 'account_id': data['expense_account_id'], 'fiscal_year': '2026-27',
        'year_month': '2026-08', 'budget_paise': 10_000, 'note': 'Fictional August cap'}))
    bva = admin.get(f'/api/books/reports/budget-vs-actual?entity_id={company}&year_month=2026-08')
    assert bva.status_code == 200, bva.text
    [row] = bva.json()['rows']
    assert row['actual_paise'] == 12_345 and row['over_budget'] is True


def test_a_badly_written_month_is_refused(admin):
    company = finance_setup(admin)
    for bad in ('2026-8', 'August', '2026-13'):
        r = admin.get(f'/api/books/reports/budget-vs-actual?entity_id={company}&year_month={bad}')
        assert r.status_code == 422, (bad, r.status_code, r.text)
        assert 'YYYY-MM' in r.json()['detail']
