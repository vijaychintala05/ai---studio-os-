"""A company's Accounts Receivable account is found by its account type, not only by its name or code.

Bug: an account of type "Accounts Receivable" whose name is not exactly "Accounts Receivable" (for example
"Trade Debtors") was not picked as the company default, so the Sales screen said the company had no receivable
account and an invoice could not be turned from a quote. Fictional data only.
"""
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_zoho_bookkeeping import _approve_ticket


def test_receivable_account_found_by_type_when_named_differently(admin):
    entity, _, _, _, _ = _setup_company_and_vendor(admin)
    opened = write(admin, 'post', '/api/books/accounts',
                   {'entity_id': entity, 'name': 'Trade Debtors', 'account_type': 'accounts_receivable'})
    assert opened.status_code == 200, opened.text
    _approve_ticket(admin, opened.json()['ticket_id'])

    company = next(row for row in admin.get('/api/sales/options').json()['companies'] if row['id'] == entity)
    receivable_id = company['accounts']['receivable']
    assert receivable_id is not None

    from studioos.db import GLAccount, SessionLocal
    with SessionLocal() as db:
        assert db.get(GLAccount, receivable_id).name == 'Trade Debtors'
