"""Books expenses list: search, a running total, whether each expense is billed to the client, its reference, and a
plain note when the list is cut at the latest 200 (fictional data only).

Before: the list was a bare table. You could not search it, the server cut it at 200 rows without saying so, and the
billable status and reference number the server already knew were never shown.
"""
import json
import shutil
import subprocess

import pytest

from studioos import books_routes
from .test_books_expenses_list import _js
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v098_universal_accounting import finance_setup, save

needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def test_expenses_list_says_when_it_was_cut(admin, monkeypatch):
    company = finance_setup(admin)
    for amount in (1_100, 2_200):
        save(admin, draft(admin, 'finance_expense', expense_data(admin, company, amount_paise=amount,
                                                                  request_key=f'fictional-exp-cut-{amount}')).json())
    whole = admin.get('/api/books/expenses').json()
    assert len(whole['expenses']) == 2 and whole['truncated'] is False
    monkeypatch.setattr(books_routes, 'EXPENSES_LIST_LIMIT', 1)
    cut = admin.get('/api/books/expenses').json()
    assert len(cut['expenses']) == 1 and cut['truncated'] is True


@needs_node
def test_expenses_screen_searches_totals_and_shows_billing_and_reference():
    script = ("const esc = s => String(s ?? ''); const bkDay = d => String(d ?? ''); const bkRs = n => 'Rs ' + n; "
              "const BK_WRITE_ROLES = ['admin']; const state = {user: {role: 'admin'}};\n") + _js('bkExpensesHtml') + _js('bkFilterExpenses') + r"""
const rows = [{id: 3, date: '2026-08-31', company: 'Fictional A', vendor: 'Fictional Paints', note: 'Primer', project: 'Fictional Villa',
               paid_through: '1001 Cash', amount_paise: 12345, can_reverse: true, blocked_reason: '', billing: 'unbilled', reference_number: 'FX-77'},
              {id: 4, date: '2026-08-30', company: 'Fictional B', vendor: 'Fictional Cabs', note: 'Taxi', project: '', paid_through: '2200 Staff',
               amount_paise: 500, can_reverse: true, blocked_reason: '', billing: 'invoiced', staff_claim: true, reference_number: ''}];
const html = bkExpensesHtml({expenses: rows, truncated: true});
const trs = [{dataset: {find: 'fictional paints primer fx-77', paise: '12345'}, hidden: false},
             {dataset: {find: 'fictional cabs taxi', paise: '500'}, hidden: false}];
const summary = {textContent: ''}, none = {hidden: true}, box = {value: 'FX-77'};
const root = {querySelector: sel => ({'[data-bk-exp-search]': box, '[data-bk-exp-summary]': summary, '[data-bk-exp-none]': none})[sel],
              querySelectorAll: () => trs};
bkFilterExpenses(root);
const first = {hidden: trs.map(t => t.hidden), summary: summary.textContent, none: none.hidden};
box.value = 'nothing like this';
bkFilterExpenses(root);
process.stdout.write(JSON.stringify({html, first, second: {summary: summary.textContent, none: none.hidden}}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    html = out['html']
    assert 'data-bk-exp-search' in html and '2 expenses · Total Rs 12845' in html
    assert 'To bill the client' in html and 'Billed to the client' in html and 'Staff claim' in html
    assert 'Ref FX-77' in html
    assert 'Fictional A' in html and 'Fictional B' in html          # two companies, so each row names its company
    assert 'Showing the latest 2 expenses' in html
    assert out['first'] == {'hidden': [False, True], 'summary': '1 expense · Total Rs 12345', 'none': True}
    assert out['second'] == {'summary': '0 expenses · Total Rs 0', 'none': False}
