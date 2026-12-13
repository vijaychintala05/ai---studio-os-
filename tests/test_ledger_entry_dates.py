"""An account's ledger dates each entry by its own date, as the Profit & Loss and Trial Balance do (fictional data).

Before: the Chart of accounts ledger used the day an entry was approved. An expense dated 31 August and approved later
was missing from August's ledger and showed the approval day, so the ledger and the Trial Balance disagreed for the
same date range.
"""
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v098_universal_accounting import finance_setup, save


def test_ledger_uses_the_entry_date(admin):
    company = finance_setup(admin)
    data = expense_data(admin, company, amount_paise=12_345, request_key='fictional-ledger-august')
    save(admin, draft(admin, 'finance_expense', data).json())
    account = data['expense_account_id']
    august = admin.get(f'/api/finance-ledger/general-ledger/{company}/{account}?start_date=2026-08-01&end_date=2026-08-31')
    assert august.status_code == 200, august.text
    body = august.json()
    assert [e['amount_paise'] for e in body['entries']] == [12_345]
    assert body['entries'][0]['posted_date_utc'] == '2026-08-31'
    assert body['closing_signed_debit_paise'] == 12_345
    later = admin.get(f'/api/finance-ledger/general-ledger/{company}/{account}?start_date=2026-09-01').json()
    assert later['entries'] == [] and later['opening_signed_debit_paise'] == 12_345
