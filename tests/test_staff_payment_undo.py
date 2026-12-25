"""Paid-back staff claims are listed on the staff claims screen so a wrong payback can be undone there,
not only by chat. Fictional staff and amounts only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import write
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v018_time_app import staff
from .test_v098_universal_accounting import finance_setup, save

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _paid_claim(admin):
    company = finance_setup(admin)
    manager, _ = staff(admin, 'fictional-undo-manager', 'manager')
    data = expense_data(admin, company, personal_payment=True, paid_through_id=None, amount_paise=5_005)
    claim = save(admin, draft(manager, 'finance_expense', data).json())
    bank = next(r['id'] for r in admin.get(f'/api/finance-ledger/paid-through/{company}').json() if r['kind'] == 'bank')
    paid = draft(admin, 'finance_reimburse_staff', {'claim_id': claim['id'], 'paid_through_id': bank, 'amount_paise': 5_005,
                                                    'payment_date': '2026-09-02', 'request_key': 'fictional-undo-pay'})
    assert paid.status_code == 200, paid.text
    return company, save(admin, paid.json())


def test_paid_staff_claims_are_listed_until_the_payment_is_undone(admin):
    company, payment = _paid_claim(admin)
    rows = admin.get(f'/api/finance-ledger/staff-payments/{company}').json()
    [row] = rows
    assert row['id'] == payment['id'] and row['amount_paise'] == 5_005 and row['payment_date'] == '2026-09-02'
    assert row['staff'] == 'Fictional-Undo-Manager' and row['paid_through'] and row['bank_matched'] is False
    undo = draft(admin, 'finance_reverse_staff_payment', {'payment_id': row['id'], 'reason': 'Fictional payback returned'})
    assert undo.status_code == 200, undo.text
    save(admin, undo.json())
    assert admin.get(f'/api/finance-ledger/staff-payments/{company}').json() == []


def test_only_the_money_team_sees_staff_payments(admin):
    company = finance_setup(admin)
    site, _ = staff(admin, 'fictional-undo-site', 'site_engineer')
    assert site.get(f'/api/finance-ledger/staff-payments/{company}').status_code == 403
    assert admin.get('/api/finance-ledger/staff-payments/999999').status_code == 404


def _js(name):
    source = (ROOT / 'studioos/static/universal.js').read_text()
    start = source.index(f'function {name}(')
    return source[start:source.index('\n}\n', start) + 3]


@needs_node
def test_staff_claims_screen_lists_paybacks_with_undo():
    script = "const esc = s => String(s ?? ''); const dayText = d => d; const uPaise = p => 'Rs ' + p;\n" + _js('uStaffPaymentsHtml') + r"""
process.stdout.write(JSON.stringify({
  rows: uStaffPaymentsHtml([{id: 9, staff: 'Fictional A', note: 'Taxi', amount_paise: 5005, payment_date: '2026-09-02', paid_through: '1000 Bank', bank_matched: false},
                            {id: 10, staff: 'Fictional B', note: 'Paint', amount_paise: 200, payment_date: '2026-09-03', paid_through: '1000 Bank', bank_matched: true}]),
  empty: uStaffPaymentsHtml([])}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    assert 'Fictional A' in out['rows'] and 'Taxi' in out['rows'] and '2026-09-02' in out['rows']
    assert out['rows'].count('data-u-undo-staff-pay') == 1 and 'data-id="9"' in out['rows']
    assert 'Matched to bank statement' in out['rows']
    assert out['empty'] == ''
