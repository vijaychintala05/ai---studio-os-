"""A supplier advance paid by mistake, or applied to the wrong purchase-order bill, can be undone through approval.
Fictional data only."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .test_money_document_dates import bill_data, draft
from .test_v0913_finance_assurance import _start
from .test_v098_universal_accounting import save

ROOT = Path(__file__).resolve().parents[1]
REASON = 'Fictional advance entered against the wrong supplier bill'


def _advance(admin, cash=False, amount=1_000_000, key='fict-undo-adv'):
    project, vendor, entity, po, bank, _ = _start(admin)
    save(admin, draft(admin, 'finance_enable_advances', {'entity_id': entity, 'advance_code': 'FICT-ADV'}).json())
    data = {'entity_id': entity, 'supplier_id': vendor, 'project_id': project, 'amount_paise': amount,
            'payment_reference': f'{key}-ref', 'idempotency_key': key}
    if cash:
        sources = admin.get(f'/api/finance-ledger/paid-through/{entity}').json()
        data.update(paid_through_id=next(r['id'] for r in sources if r['kind'] == 'cash'), payment_date='2026-08-31')
    else:
        data['bank_id'] = bank
    r = draft(admin, 'finance_advance', data)
    assert r.status_code == 200, r.text
    advance = save(admin, r.json())
    return entity, po, advance['id']


def _apply(admin, po, advance_id, cash=False, amount=600_000):
    bill = save(admin, draft(admin, 'finance_bill', bill_data(po)).json())['id']
    key = 'cash_advance_id' if cash else 'advance_id'
    r = draft(admin, 'finance_allocate_advance', {key: advance_id, 'bill_id': bill, 'amount_paise': amount,
                                                  'idempotency_key': f'fict-alloc-{advance_id}-{cash}'})
    assert r.status_code == 200, r.text
    return bill, save(admin, r.json())['id']


def _register(admin, entity, advance_id, cash=False):
    rows = admin.get(f'/api/finance-ledger/advances/{entity}').json()['advances']
    return next(r for r in rows if r['id'] == advance_id and r['kind'] == ('cash' if cash else 'bank'))


def _owed(admin, entity, bill):
    rows = admin.get(f'/api/finance-ledger/payables/{entity}').json()['bills']
    return next(r for r in rows if r['bill_id'] == bill)['outstanding_paise']


def _balanced(admin, entity):
    trial = admin.get(f'/api/finance-ledger/trial-balance/{entity}').json()
    assert trial['total_debit_paise'] == trial['total_credit_paise']


def test_an_advance_applied_to_a_po_bill_can_be_undone_and_the_bill_reversed(admin):
    entity, po, advance = _advance(admin)
    bill, alloc = _apply(admin, po, advance)
    assert _owed(admin, entity, bill) == 4_400_000
    assert _register(admin, entity, advance)['unallocated_paise'] == 400_000

    r = draft(admin, 'finance_reverse_advance_allocation', {'allocation_id': alloc, 'reason': REASON})
    assert r.status_code == 200, r.text
    assert 'goes back' in r.json()['accounting_preview']['note']
    save(admin, r.json())

    assert _owed(admin, entity, bill) == 5_000_000
    assert _register(admin, entity, advance)['unallocated_paise'] == 1_000_000
    _balanced(admin, entity)
    again = draft(admin, 'finance_reverse_advance_allocation', {'allocation_id': alloc, 'reason': REASON})
    assert again.status_code == 422 and 'already been undone' in again.json()['detail']
    reversed_bill = draft(admin, 'finance_reverse_bill', {'bill_id': bill, 'reason': 'Fictional bill entered twice'})
    assert reversed_bill.status_code == 200, reversed_bill.text


def test_a_cash_advance_applied_to_a_po_bill_can_be_undone(admin):
    entity, po, advance = _advance(admin, cash=True, key='fict-undo-cash-adv')
    bill, alloc = _apply(admin, po, advance, cash=True, amount=250_000)
    short = draft(admin, 'finance_reverse_advance_allocation', {'cash_allocation_id': alloc, 'reason': 'oops'})
    assert short.status_code == 422 and '5 characters' in short.json()['detail']
    save(admin, draft(admin, 'finance_reverse_advance_allocation', {'cash_allocation_id': alloc, 'reason': REASON}).json())
    assert _owed(admin, entity, bill) == 5_000_000
    assert _register(admin, entity, advance, cash=True)['unallocated_paise'] == 1_000_000
    _balanced(admin, entity)


def test_an_unused_supplier_advance_can_be_undone_but_not_while_applied(admin):
    entity, po, advance = _advance(admin)
    bill, alloc = _apply(admin, po, advance)
    blocked = draft(admin, 'finance_reverse_advance', {'advance_id': advance, 'reason': REASON})
    assert blocked.status_code == 422
    assert 'Undo where this advance was applied' in blocked.json()['detail']

    save(admin, draft(admin, 'finance_reverse_advance_allocation', {'allocation_id': alloc, 'reason': REASON}).json())
    r = draft(admin, 'finance_reverse_advance', {'advance_id': advance, 'reason': REASON})
    assert r.status_code == 200, r.text
    save(admin, r.json())

    row = _register(admin, entity, advance)
    assert row['reversed'] is True and row['unallocated_paise'] == 0
    _balanced(admin, entity)
    reuse = draft(admin, 'finance_allocate_advance', {'advance_id': advance, 'bill_id': bill, 'amount_paise': 100_000,
                                                     'idempotency_key': 'fict-alloc-after-undo'})
    assert reuse.status_code == 422
    twice = draft(admin, 'finance_reverse_advance', {'advance_id': advance, 'reason': REASON})
    assert twice.status_code == 422 and 'already been undone' in twice.json()['detail']


def test_an_unused_cash_advance_can_be_undone(admin):
    entity, _, advance = _advance(admin, cash=True, key='fict-undo-cash-only')
    save(admin, draft(admin, 'finance_reverse_advance', {'cash_advance_id': advance, 'reason': REASON}).json())
    assert _register(admin, entity, advance, cash=True)['unallocated_paise'] == 0
    _balanced(admin, entity)


def test_a_payment_on_a_po_bill_with_an_applied_advance_can_be_reversed(admin):
    entity, po, advance = _advance(admin)
    bill, _ = _apply(admin, po, advance)
    bank = admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]['id']
    payment = save(admin, draft(admin, 'finance_payment', {
        'bill_id': bill, 'bank_id': bank, 'amount_paise': 400_000, 'payment_reference': 'FICT-PART-PAY',
        'payment_date': '2026-09-01', 'idempotency_key': 'fict-part-pay'}).json())
    r = draft(admin, 'finance_reverse_payment', {'payment_id': payment['id'], 'reason': 'Fictional payment sent twice'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    assert _owed(admin, entity, bill) == 4_400_000


def test_supplier_page_lists_unused_advances_with_an_undo_button():
    source = (ROOT / 'studioos/static/books.js').read_text()
    start = source.index('function bkSupplierAdvances(d)')
    function = source[start:source.index('\n}\n', start) + 3]
    for helper in ('function bkOpenDirectBills(d)', 'function bkApplyButton(', 'function bkRefundButton('):   # its Apply and Refund buttons
        at = source.index(helper)
        function += source[at:source.index('\n}\n', at) + 3]
    script = function + r"""
const html = bkSupplierAdvances({id: 7, unallocated_advances: [
  {id: 3, kind: 'bank', reference: 'FICT-A', payment_date: '2026-08-01', amount_paise: 1000, remaining_paise: 1000},
  {id: 4, kind: 'cash', reference: 'FICT-B', payment_date: '2026-08-02', amount_paise: 1000, remaining_paise: 400}]});
const withBill = bkSupplierAdvances({id: 7, bills: [{id: 9, direct_bill: true, owed_paise: 500}], unallocated_advances: [
  {id: 3, kind: 'bank', reference: 'FICT-A', payment_date: '2026-08-01', amount_paise: 1000, remaining_paise: 1000}]});
process.stdout.write(JSON.stringify({html, withBill, empty: bkSupplierAdvances({unallocated_advances: []})}));
"""
    prelude = ("const esc = s => String(s ?? ''); const bkRs = n => 'Rs ' + n; const bkDay = d => String(d ?? ''); "
               "const BK_WRITE_ROLES = ['admin']; const state = {user: {role: 'admin'}};\n")
    out = subprocess.run(['node', '-'], input=prelude + script, text=True, capture_output=True, check=True)
    result = json.loads(out.stdout)
    html = result['html']
    assert 'Unused advances' in html and 'FICT-A' in html and 'FICT-B' in html
    assert html.count('data-bk-undo-advance') == 1
    assert 'data-id="3"' in html and 'data-kind="bank"' in html
    assert 'data-bk-apply-source' not in html                       # no open bill to apply it to
    assert 'data-bk-apply-source' in result['withBill'] and 'data-bk-undo-advance' in result['withBill']
    assert html.count('data-bk-refund-source') == 2                 # v87: a supplier can pay an unused advance back
    assert result['empty'] == ''
    assert 'bkSupplierAdvances(d)' in source.split('function bkSupplierAdvances', 1)[1].split('supplierSection', 1)[1]


def test_ledger_screen_offers_undo_of_an_applied_advance():
    source = (ROOT / 'studioos/static/universal.js').read_text()
    assert "'finance-reverse-advance-allocation':'finance_reverse_advance_allocation'" in source
    assert 'data-u="finance-reverse-advance-allocation"' in source
