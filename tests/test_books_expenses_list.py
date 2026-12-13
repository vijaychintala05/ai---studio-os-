"""Books lists recorded expenses, like Zoho's Expenses list, so a wrong one can be reversed or its amount
corrected from the screen, not only by chat. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v018_time_app import staff
from .test_v098_universal_accounting import finance_setup, save

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def test_expenses_are_listed_and_can_be_corrected_then_reversed(admin):
    company = finance_setup(admin)
    posted = save(admin, draft(admin, 'finance_expense', expense_data(admin, company, amount_paise=12_345)).json())
    [row] = admin.get('/api/books/expenses').json()['expenses']
    assert row['id'] == posted['id'] and row['amount_paise'] == 12_345 and row['date'] == '2026-08-31'
    assert row['note'] == 'Fictional site supplies' and row['vendor'] and row['paid_through'] and row['company']
    assert row['can_reverse'] is True and row['blocked_reason'] == ''
    fix = draft(admin, 'finance_correct_expense', {'expense_id': row['id'], 'before_amount_paise': 12_345,
                                                   'amount_paise': 13_000, 'reason': 'Fictional typo'})
    assert fix.status_code == 200, fix.text
    save(admin, fix.json())
    [corrected] = admin.get('/api/books/expenses').json()['expenses']
    assert corrected['amount_paise'] == 13_000 and corrected['id'] != row['id']
    undo = draft(admin, 'finance_reverse_expense', {'expense_id': corrected['id'], 'reason': 'Fictional duplicate'})
    assert undo.status_code == 200, undo.text
    save(admin, undo.json())
    assert admin.get('/api/books/expenses').json()['expenses'] == []


def test_paid_back_staff_claim_cannot_be_reversed_until_the_payback_is_undone(admin):
    company = finance_setup(admin)
    manager, _ = staff(admin, 'fictional-exp-list-manager', 'manager')
    claim = save(admin, draft(manager, 'finance_expense', expense_data(
        admin, company, personal_payment=True, paid_through_id=None, amount_paise=2_500)).json())
    bank = next(r['id'] for r in admin.get(f'/api/finance-ledger/paid-through/{company}').json() if r['kind'] == 'bank')
    save(admin, draft(admin, 'finance_reimburse_staff', {'claim_id': claim['id'], 'paid_through_id': bank, 'amount_paise': 2_500,
                                                         'payment_date': '2026-09-01', 'request_key': 'fictional-exp-list-pay'}).json())
    [row] = admin.get('/api/books/expenses').json()['expenses']
    assert row['can_reverse'] is False and 'staff payback' in row['blocked_reason']


def test_expenses_list_needs_money_access(admin):
    site, _ = staff(admin, 'fictional-exp-list-site', 'site_engineer')
    assert site.get('/api/books/expenses').status_code == 403


def _js(name):
    source = (ROOT / 'studioos/static/books.js').read_text()
    start = source.index(f'function {name}(')
    return source[start:source.index('\n}\n', start) + 3]


@needs_node
def test_expenses_screen_offers_reverse_and_change_amount():
    script = ("const esc = s => String(s ?? ''); const bkRs = n => 'Rs ' + n; const bkDay = d => String(d ?? ''); "
              "const BK_WRITE_ROLES = ['admin']; const state = {user: {role: 'admin'}};\n") + _js('bkExpensesHtml') + r"""
const rows = [{id: 3, date: '2026-08-31', company: 'Fictional A', vendor: 'Fictional Paints', note: 'Primer', project: 'Fictional Villa',
               paid_through: '1001 Cash', amount_paise: 12345, can_reverse: true, blocked_reason: ''},
              {id: 4, date: '2026-08-30', company: 'Fictional A', vendor: '', note: 'Taxi', project: '', paid_through: '2200 Staff',
               amount_paise: 500, can_reverse: false, blocked_reason: 'Undo the staff payback first.'}];
const html = bkExpensesHtml({expenses: rows});
state.user.role = 'viewer';
process.stdout.write(JSON.stringify({html, viewer: bkExpensesHtml({expenses: rows}), empty: bkExpensesHtml({expenses: []})}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    html = out['html']
    assert 'Fictional Paints' in html and 'Primer' in html and 'Fictional Villa' in html
    assert html.count('data-bk-expense-action="reverse"') == 1 and html.count('data-bk-expense-action="amount"') == 1
    assert 'data-id="3"' in html and 'data-paise="12345"' in html
    assert 'Undo the staff payback first.' in html
    assert 'data-bk-expense-action' not in out['viewer']
    assert 'No expenses recorded yet' in out['empty']
