"""Ledger correction forms pick from lists instead of typed numbers, and the supplier advance setup is a form,
not a box of JSON. Fictional data only."""
from tests.format_js import FORMAT_JS
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_v099_financial_controls_and_views import _finance_cycle
from .test_v098_universal_accounting import propose, save

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def test_supplier_payment_register_lists_payments_that_can_be_reversed(admin):
    entity, bill, payment, bank = _finance_cycle(admin)
    rows = admin.get(f'/api/finance-ledger/supplier-payments/{entity}').json()['payments']
    assert [(r['id'], r['kind'], r['bill_id']) for r in rows] == [(payment, 'bank', bill)]
    row = rows[0]
    assert row['payment_reference'] == 'FICT-ICICI-099' and row['invoice_number'] == 'FICT-INV-099'
    assert row['supplier_name'] == 'ABC Fictional Suppliers' and row['amount_paise'] == 2_000_000
    save(admin, propose(admin, 'finance_reverse_payment', {'payment_id': payment,
        'reason': 'Fictional bank entry was recorded incorrectly'}))
    assert admin.get(f'/api/finance-ledger/supplier-payments/{entity}').json()['payments'] == []


def test_supplier_payment_register_unknown_company_is_404(admin):
    assert admin.get('/api/finance-ledger/supplier-payments/987654321').status_code == 404


def _helpers():
    source = (ROOT / 'studioos/static/universal.js').read_text()
    start = source.index('const UL_PICK_ACTIONS=')
    return source[start:source.index('function uLedgerTable(', start)]


def _run(body):
    prelude = ("const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');"
               "const moneyAmountField = (id, label) => `<input name=\"amount\" id=\"${id}\">`;"
               "const rupeesToPaise = v => { const n = Number(v); return Number.isFinite(n) ? Math.round(n * 100) : null; };"
               "const localMonthIso = () => '2026-06';\n")
    out = subprocess.run(['node', '-'], input=prelude + FORMAT_JS + _helpers() + body, text=True, capture_output=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_correction_forms_offer_choices_not_typed_numbers():
    result = _run(r"""
const ctx = {companies: [{id: 2, name: 'Fictional Studio LLP'}], vendors: [{id: 5, name: 'ABC Fictional Suppliers'}],
  purchaseOrders: [{id: 9, po_number: 'FICT-PO-1', supplier_id: 5, remaining_paise: 150000}],
  bills: [{bill_id: 11, invoice_number: 'FICT-INV-1', supplier_id: 5, outstanding_paise: 50000, gross_paise: 90000, reversed: false},
          {bill_id: 12, invoice_number: 'FICT-INV-OLD', supplier_id: 5, outstanding_paise: 0, gross_paise: 1000, reversed: true}],
  advances: [{id: 3, kind: 'cash', supplier_name: 'ABC Fictional Suppliers', payment_reference: 'FICT-ADV', unallocated_paise: 20000,
              applied_to_bills: [{id: 7, bill_id: 11, amount_paise: 10000, reversed: false}, {id: 8, bill_id: 11, amount_paise: 1, reversed: true}]}],
  payments: [{id: 4, kind: 'bank', supplier_name: 'ABC Fictional Suppliers', invoice_number: 'FICT-INV-1', payment_reference: 'FICT-PAY', amount_paise: 40000}]};
const out = {};
for (const a of UL_PICK_ACTIONS) out[a] = uLedgerActionFields(a, ctx).fields;
out.empty = uLedgerActionFields('finance-reverse-payment', {...ctx, payments: []}).fields;
out.data = {
  enable: uLedgerActionData('finance-enable-advances', {entity_id: '2', advance_code: ' 1300 '}, 'k'),
  alloc: uLedgerActionData('finance-allocate-advance', {advance: 'cash:3', bill_id: '11', amount: '100'}, 'k'),
  pay: uLedgerActionData('finance-reverse-payment', {payment: 'bank:4', reason: ' Wrong bank entry '}, 'k'),
  undo: uLedgerActionData('finance-reverse-advance-allocation', {allocation: 'cash:7', reason: 'Applied to wrong bill'}, 'k'),
};
try { uLedgerActionData('finance-reverse-payment', {payment: '', reason: 'x'}, 'k'); } catch (e) { out.error = e.message; }
process.stdout.write(JSON.stringify(out));
""")
    for action, html in result.items():
        if action.startswith('finance-'):
            assert 'type="number" min="1"' not in html, action
    assert 'name="advance_code"' in result['finance-enable-advances'] and 'Fictional Studio LLP' in result['finance-enable-advances']
    assert 'FICT-PO-1 · ABC Fictional Suppliers' in result['finance-bill']
    assert 'value="cash:3"' in result['finance-allocate-advance'] and 'FICT-INV-OLD' not in result['finance-allocate-advance']
    assert 'value="bank:4"' in result['finance-reverse-payment']
    assert 'value="cash:7"' in result['finance-reverse-advance-allocation'] and 'value="cash:8"' not in result['finance-reverse-advance-allocation']
    assert 'FICT-INV-1' in result['finance-reverse-bill'] and 'FICT-INV-OLD' not in result['finance-reverse-bill']
    assert 'No purchase order bill payment can be reversed' in result['empty']
    assert result['data']['enable'] == {'entity_id': 2, 'advance_code': '1300'}
    assert result['data']['alloc'] == {'cash_advance_id': 3, 'bill_id': 11, 'amount_paise': 10000, 'idempotency_key': 'k'}
    assert result['data']['pay'] == {'payment_id': 4, 'reason': 'Wrong bank entry'}
    assert result['data']['undo'] == {'cash_allocation_id': 7, 'reason': 'Applied to wrong bill'}
    assert result['error'] == 'Choose a payment.'


def test_supplier_advance_setup_is_not_a_json_box():
    source = (ROOT / 'studioos/static/universal.js').read_text()
    assert 'JSON.stringify({entity_id:1,advance_code' not in source
    assert "'finance-enable-advances':'finance_enable_advances'" in source
