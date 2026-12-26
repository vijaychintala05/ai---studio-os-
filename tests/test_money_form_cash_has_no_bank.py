"""Paying by cash on the New money entry form must not ask for a bank account. All names and amounts are fictional."""
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_finance_review_flags import setup_entry
from tests.test_v098_universal_accounting import propose, save

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_the_bank_box_shows_only_for_bank_payments():
    script = """
const assert = require('node:assert/strict');
const state = {projects: []};
const document = {addEventListener() {}};
const esc = value => String(value ?? '');
const head = () => '';
const moneyAmountField = () => '';
const gstRatesBps = () => [0];
let render = () => {};
let switchView = () => {};
""" + (STATIC / 'money_form.js').read_text(encoding='utf-8') + r"""
const form = (settlement) => {
  state.moneyEntry = {options: {recipes: [{key: 'vendor_payment', title: 'Paid a supplier', items: [], parties: [],
    banks: [{id: 1, name: 'Fictional Bank'}]}]}, values: {recipe: 'vendor_payment', settlement}};
  return moneyEntryView();
};
assert.match(form('bank'), /name="bank_id"/);
assert.match(form(undefined), /name="bank_id"/);   // the list starts on Bank / UPI
assert.doesNotMatch(form('cash'), /name="bank_id"/);
assert.match(require('node:fs').readFileSync(process.argv[2], 'utf8'), /\['recipe','settlement',/);   // choosing Cash redraws the form
"""
    result = subprocess.run(['node', '-', str(STATIC / 'money_form.js')], input=script, capture_output=True, text=True,
                            encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr


def test_a_cash_payment_to_a_supplier_saves_without_any_bank_account(admin):
    data = setup_entry(admin)
    data.pop('project_id')
    data.update(recipe='vendor_payment', idempotency_key='fictional:cash:supplier',
                accounts={'party': data['accounts']['party']},     # what the form sends for cash: no bank
                slots={'amount': 45000, 'date': '2026-11-10', 'settlement': 'cash', 'to_party': 'Fictional Review Supplier',
                       'gst_mode': 'none', 'reference': 'FX-CASH-001'})
    assert save(admin, propose(admin, 'finance_text_entry', data))['id']
