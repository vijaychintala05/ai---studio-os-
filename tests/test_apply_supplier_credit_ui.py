"""A supplier advance or supplier credit can be applied to one of the supplier's bills from the supplier page
(fictional data only).

Before this, the server could apply an advance or a credit to a direct bill, but no page offered it: the money sat
under "Unused advances" or "Supplier credits" with no way to use it, and the bill stayed owed in full."""
from __future__ import annotations

from tests.format_js import FORMAT_JS
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_zoho_bookkeeping import _setup_with_chart

BOOKS_SCRIPT = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js'

HARNESS = """
const handlers = {click: [], submit: [], change: []};
const document = {addEventListener(type, fn) { (handlers[type] = handlers[type] || []).push(fn); }};
const state = {user: {role: 'admin'}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '').replace(/"/g, '&quot;');
const formRequestKey = () => 'fictional-key';
const head = () => '';
const empty = () => '';
const pill = text => text;
const inr = value => `Rs ${value}`;
const calls = [];
const notes = [];
const api = async (url, opts) => { calls.push([url, JSON.parse(opts.body)]); return {ticket_id: 91}; };
const notify = (text, bad) => notes.push([text, Boolean(bad)]);
""" + FORMAT_JS + "\n" + BOOKS_SCRIPT.read_text(encoding='utf-8') + """
function party(bills) {
  return {party: {id: 7, name: 'Fictional Supplier', kind: 'vendor'}, amounts: true, ageing: {}, projects: [], payments: [],
    today: '2026-11-20', bills,
    unallocated_advances: [{id: 5, kind: 'bank', reference: 'ADV-FICT', payment_date: '2026-10-01', amount_paise: 500000, remaining_paise: 500000}],
    credits: [{id: 8, note_number: 'DN-FICT', note_date: '2026-11-05', total_paise: 200000, unused_paise: 200000, applied_to: [],
               bill_number: null, reversed: false, can_reverse: true, blocked_reason: ''}]};
}
const directBill = {id: 31, invoice_number: 'SB-FICT', direct_bill: true, amount_paise: 900000, paid_paise: 0, owed_paise: 300000,
                    bill_date: '2026-11-10'};
const poBill = {id: 32, invoice_number: 'PO-FICT', direct_bill: false, amount_paise: 400000, paid_paise: 0, owed_paise: 400000,
                bill_date: '2026-11-10'};
state.bk.partyId = 7;
const out = {};
state.bk.party = party([poBill]);
out.noDirectBill = bkPartyView();
state.bk.party = party([poBill, directBill]);
out.page = bkPartyView();
state.bk.applySource = {kind: 'vendor_credit', id: 8, ref: 'DN-FICT', remaining: 200000, date: '2026-11-05'};
out.panel = bkPartyView();
const form = {
  dataset: {}, bill_id: {value: '31'}, amount: {value: '2000.00'}, allocation_date: {value: '2026-11-20'},
  querySelector: () => ({disabled: false}),
};
const event = {target: {closest: sel => sel === '#bkApplySourceForm' ? form : null}, preventDefault() {}};
Promise.all(handlers.submit.map(fn => fn(event))).then(() => {
  out.calls = calls; out.notes = notes; out.after = state.bk.applySource;
  console.log(JSON.stringify(out));
});
"""


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_supplier_page_applies_an_advance_or_credit_to_a_bill():
    result = subprocess.run(['node', '-'], input=HARNESS, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)

    # No open direct bill: nothing to apply to, so no button (a purchase-order bill is paid against its order).
    assert 'data-bk-apply-source' not in out['noDirectBill']

    page = out['page']
    assert 'data-bk-apply-source data-kind="advance" data-id="5"' in page
    assert 'data-bk-apply-source data-kind="vendor_credit" data-id="8"' in page
    assert 'bkApplySourceForm' not in page

    panel = out['panel']
    assert 'id="bkApplySourceForm"' in panel
    assert '<option value="31"' in panel and 'value="32"' not in panel   # only the direct bill can take it
    assert 'value="2000.00"' in panel                                    # the smaller of what is unused and what is owed
    assert 'min="2026-11-10"' in panel                                   # not before the bill or the credit

    assert out['calls'] == [['/api/books/bills/allocate', {
        'bill_id': 31, 'source_kind': 'vendor_credit', 'source_id': 8, 'amount_paise': 200000,
        'allocation_date': '2026-11-20', 'request_key': 'fictional-key'}]]
    assert out['after'] is None and not any(bad for _, bad in out['notes'])


def test_supplier_page_gives_today_for_the_apply_form(admin):
    _entity, _pid, vid = _setup_with_chart(admin)
    body = admin.get(f'/api/books/parties/{vid}').json()
    assert len(body['today']) == 10 and body['today'][4] == '-'
