"""One payment made partly from the bank and partly in cash: one approval request, two entries. All data is fictional."""
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from studioos.db import FinanceTextEntry, SessionLocal
from tests.conftest import write
from tests.test_finance_review_flags import setup_entry

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _count():
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(FinanceTextEntry))


def _entries(admin, key='fictional:split:0001', amounts=('30000', '15000'), base=None):
    base = base or setup_entry(admin)
    entity = base['entity_id']
    form = admin.get(f'/api/finance-ledger/entry-form/{entity}').json()
    recipe = next(r for r in form['recipes'] if r['key'] == 'vendor_payment')
    party = base['accounts']['party']

    def entry(settlement, amount):
        slots = {'amount': amount, 'date': '2026-11-10', 'settlement': settlement, 'to_party': 'Fictional Review Supplier',
                 'gst_mode': 'none', 'reference': 'FX-SPLIT-001'}
        accounts = {'party': party}
        if settlement == 'bank':
            accounts['bank'] = recipe['banks'][0]['id']
        return {'entity_id': entity, 'recipe': 'vendor_payment', 'project_id': None, 'slots': slots, 'accounts': accounts,
                'idempotency_key': f'{key}:{settlement}'}
    return form, [entry('bank', amounts[0]), entry('cash', amounts[1])]


def test_the_form_is_told_which_account_cash_comes_from(admin):
    form, _ = _entries(admin)
    assert form['cash_account']


def test_a_split_payment_is_one_approval_with_a_bank_entry_and_a_cash_entry(admin):
    _, entries = _entries(admin)
    before = _count()
    r = write(admin, 'post', '/api/books/entry-split', {'entries': entries})
    assert r.status_code == 200, r.text
    assert _count() == before                       # nothing is posted before approval
    saved = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200, saved.text
    assert _count() == before + 2


def test_two_equal_halves_save_but_the_same_split_again_is_flagged_as_a_duplicate(admin):
    base = setup_entry(admin)
    _, entries = _entries(admin, amounts=('22500', '22500'), base=base)
    r = write(admin, 'post', '/api/books/entry-split', {'entries': entries})
    saved = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200, saved.text
    _, again = _entries(admin, key='fictional:split:0002', amounts=('22500', '22500'), base=base)
    r = write(admin, 'post', '/api/books/entry-split', {'entries': again})
    refused = write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert refused.status_code == 409 and 'duplicate' in refused.text.lower(), refused.text


@pytest.mark.parametrize('change', ['two_cash', 'other_date', 'other_party', 'purchase'])
def test_a_split_must_be_the_same_payment_once_by_bank_and_once_in_cash(admin, change):
    _, entries = _entries(admin)
    if change == 'two_cash':
        entries[0] = {**entries[1], 'idempotency_key': 'fictional:split:0001:other'}
    elif change == 'other_date':
        entries[1]['slots']['date'] = '2026-11-11'
    elif change == 'other_party':
        entries[1]['accounts']['party'] += 1
    else:
        for e in entries:
            e['recipe'] = 'purchase'
    r = write(admin, 'post', '/api/books/entry-split', {'entries': entries})
    assert r.status_code == 422, r.text


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_the_form_offers_a_cash_account_and_a_split():
    script = """
const assert = require('node:assert/strict');
const state = {projects: []};
const document = {addEventListener() {}};
const esc = value => String(value ?? '');
const head = () => '';
const moneyAmountField = () => '';
const gstRatesBps = () => [0];
const rupeesToPaise = raw => Math.round(Number(raw || 0) * 100);
let render = () => {};
let switchView = () => {};
""" + (STATIC / 'money_form.js').read_text(encoding='utf-8') + r"""
const banks = [{id: 7, name: 'Fictional Bank'}];
const recipe = key => ({key, title: key, party_word: 'to', items: [], parties: [], banks});
const form = (key, settlement) => {
  state.moneyEntry = {options: {cash_account: 'Cash on hand', recipes: [recipe(key)]}, values: {recipe: key, settlement}};
  return moneyEntryView();
};
assert.match(form('vendor_payment', 'cash'), /Cash account[^]*Cash on hand/);
assert.doesNotMatch(form('vendor_payment', 'bank'), /Cash account/);
const split = form('vendor_payment', 'split');
for (const name of ['bank_id', 'bank_part', 'cash_part']) assert.match(split, new RegExp(`name="${name}"`));
assert.match(split, /Cash on hand/);
assert.doesNotMatch(form('purchase', 'bank'), /value="split"/);

const v = {recipe: 'vendor_payment', amount: '45000', settlement: 'split', bank_id: '7', bank_part: '30000', cash_part: '15000', date: '2026-11-10'};
const [bank, cash] = splitEntries(v, recipe('vendor_payment'), 'fictional-key', 1);
assert.deepEqual([bank.slots.amount, bank.slots.settlement, bank.accounts.bank], ['30000', 'bank', 7]);
assert.deepEqual([cash.slots.amount, cash.slots.settlement, cash.accounts.bank], ['15000', 'cash', undefined]);
assert.notEqual(bank.idempotency_key, cash.idempotency_key);
assert.throws(() => splitEntries({...v, cash_part: '10000'}, recipe('vendor_payment'), 'k', 1), /add up/);
assert.throws(() => splitEntries({...v, bank_part: '45000', cash_part: ''}, recipe('vendor_payment'), 'k', 1), /both/);
"""
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
