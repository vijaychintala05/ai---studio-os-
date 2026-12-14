"""The Books overview and the Home card count cash as well as bank. All data is fictional."""
from pathlib import Path

from tests.test_finance_review_flags import setup_entry
from tests.test_v098_universal_accounting import propose, save

BOOKS = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js').read_text(encoding='utf-8')


def test_a_cash_payment_shows_in_the_cash_account_on_the_overview_and_home(admin):
    data = setup_entry(admin)
    data.pop('project_id')
    data.update(recipe='vendor_payment', idempotency_key='fictional:cash:overview',
                accounts={'party': data['accounts']['party']},
                slots={'amount': '450', 'date': '2026-11-10', 'settlement': 'cash', 'to_party': 'Fictional Review Supplier',
                       'gst_mode': 'none', 'reference': 'FX-CASH-OVERVIEW'})
    save(admin, propose(admin, 'finance_text_entry', data))
    company = next(c for c in admin.get('/api/books/home').json()['companies'] if c['entity_id'] == data['entity_id'])
    cash = {a['name']: a['balance_paise'] for a in company['cash']}
    assert list(cash.values()) == [-45000], cash
    bank = sum(b['balance_paise'] for b in company['banks'])
    widget = next(w for w in admin.get('/api/home').json()['widgets'] if w['key'] == 'cash_bank')
    assert widget['value'] == bank - 45000


def test_the_overview_screen_lists_and_totals_cash():
    assert 'Bank and cash accounts' in BOOKS
    assert 'c.cash' in BOOKS
