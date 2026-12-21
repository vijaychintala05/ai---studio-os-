"""Removing a generated invoice item also unlinks the billable expense."""
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from sqlalchemy import select

from studioos.accounting_kernel import trial_balance
from studioos.db import FinanceExpenseBilling, SalesInvoice, SessionLocal
from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import write
from .test_ca_itemised_and_billable_expenses import gst_books  # noqa: F401
from .test_finance_expense import expense_data
from .test_m3_invoices import _setup_sales_accounts
from .test_money_document_dates import draft
from .test_v098_universal_accounting import save


@pytest.mark.parametrize('width', [360, 390])
def test_remove_billable_line_then_approve(admin, browser, gst_books, width):
    entity, project, expense_account, _ = gst_books
    sales = _setup_sales_accounts(entity)
    client_id = sales['client_id']
    expenses = []
    for amount in (15_000, 25_000):
        body = expense_data(admin, entity, project_id=project, expense_account_id=expense_account,
                            request_key=f'fict-exp-{width}-{amount}')
        body.update(amount_paise=amount, billable=True, customer_id=client_id, markup_bps=0,
                    note=f'Fictional charge {amount}')
        proposed = draft(admin, 'finance_expense', body)
        assert proposed.status_code == 200, proposed.text
        expenses.append(save(admin, proposed.json())['id'])
    removed, retained = expenses
    path = f'/api/sales/unbilled-expenses?entity_id={entity}&client_id={client_id}'

    def unbilled():
        return {row['id'] for row in admin.get(path).json()['expenses']}

    submitted = []
    number = f'FICT-UNLINK-{width}'
    with browser.new_context(viewport={'width': width, 'height': 900}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.on('request', lambda req: submitted.append(req.post_data_json)
                if req.method == 'POST' and urlsplit(req.url).path == '/api/sales/invoices' else None)
        screen.open_view('sales')
        page.locator('[data-sales-action="invoice"]').first.click()
        form = page.locator('[data-sales-form="invoice"]')
        form.locator('[name="client_id"]').select_option(str(client_id))
        form.locator('[name="number"]').fill(number)
        form.locator('[name="site_state"]').select_option('29')
        manual = form.locator('[data-sales-line]').first
        manual.locator('[name="description"]').fill('Fictional manual task')
        manual.locator('[name="line_income_account_id"]').select_option(str(sales['rev_id']))
        manual.locator('[name="rate"]').fill('1000')
        manual.locator('[name="gst"]').select_option('0')
        first = form.locator(f'[name="bill_expense"][value="{removed}"]')
        second = form.locator(f'[name="bill_expense"][value="{retained}"]')
        first.check()
        second.check()
        a = form.locator(f'[data-expense-id="{removed}"]')
        b = form.locator(f'[data-expense-id="{retained}"]')
        a.locator('[data-sales-action="remove-line"]').click()
        expect(first).not_to_be_checked()
        expect(a).to_have_count(0)
        expect(second).to_be_checked()
        first.check()
        expect(a).to_have_count(1)
        first.uncheck()
        expect(a).to_have_count(0)
        expect(manual.locator('[name="description"]')).to_have_value('Fictional manual task')
        b.locator('[name="line_income_account_id"]').select_option(str(sales['rev_id']))
        b.locator('[name="gst"]').select_option('0')
        expect(form.locator('[data-sales-total]')).to_contain_text('₹1,250.00')
        assert unbilled() == set(expenses)
        with page.expect_response(lambda response: response.request.method == 'POST'
                                  and urlsplit(response.url).path == '/api/sales/invoices') as event:
            form.get_by_role('button', name='Send for approval').click()
        response = event.value
        assert response.ok, response.text()
        ticket = response.json()['ticket_id']
        assert len(submitted) == 1 and submitted[0]['expense_ids'] == [retained]
        assert unbilled() == set(expenses)

    approved = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {'confirmed': []})
    assert approved.status_code == 200, approved.text
    assert unbilled() == {removed}
    with SessionLocal() as db:
        inv = db.scalars(select(SalesInvoice).where(SalesInvoice.entity_id == entity,
                                                   SalesInvoice.invoice_number == number)).one()
        assert inv.total_paise == 125_000
        links = db.scalars(select(FinanceExpenseBilling).where(FinanceExpenseBilling.invoice_id == inv.id)).all()
        assert [(item.expense_id, item.billed_paise) for item in links] == [(retained, 25_000)]
        tb = trial_balance(db, entity)
        assert tb['total_debit_paise'] == tb['total_credit_paise']
