"""Money received from a client can't be dated in the future, as supplier payments already can't. A slip of the
year (2027 for 2026) otherwise showed cash in the bank that hasn't arrived. Fictional data only."""
from datetime import timedelta

from studioos.chart_of_accounts import local_today
from tests.test_books_date_order import _approve, _propose, _receipt, sales  # noqa: F401 (fixture)


def test_a_receipt_cannot_be_dated_in_the_future(admin, sales):  # noqa: F811
    tomorrow = (local_today() + timedelta(days=1)).isoformat()
    r = _propose(admin, 'sales_receipt', _receipt(sales, tomorrow, 'fict-rcpt-future'))
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'Receipt date cannot be in the future.'
    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, local_today().isoformat(), 'fict-rcpt-today')))


def test_a_client_retainer_cannot_be_dated_in_the_future(admin, sales):  # noqa: F811
    tomorrow = (local_today() + timedelta(days=1)).isoformat()
    data = {'entity_id': sales['entity_id'], 'client_id': sales['client_id'], 'project_id': sales['project_id'],
            'deposit_account_id': sales['bank_id'], 'advance_account_id': sales['adv_acc_id'], 'amount_paise': 50_000,
            'receipt_date': tomorrow, 'reference': 'NEFT-FUTURE', 'idempotency_key': 'fict-adv-future'}
    r = _propose(admin, 'sales_advance', data)
    assert r.status_code == 422, r.text
    assert r.json()['detail'] == 'Receipt date cannot be in the future.'
    _approve(admin, _propose(admin, 'sales_advance', {**data, 'receipt_date': local_today().isoformat()}))
