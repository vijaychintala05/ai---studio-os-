"""The Record a payment form on a bill or invoice sheet starts at what is still owed, like Zoho Books, and lowers
the amount when the client held back TDS. Fictional data only."""
from tests.gk_harness import needs_node, run


@needs_node
def test_pay_form_starts_at_what_is_still_owed():
    got = run(['docpreview.js'], r"""
const box = {innerHTML: ''};
const root = {querySelector: () => box};
dpPaintActions(root, {kind: 'invoice', id: 3, history: {owed_paise: 1234550, settled_paise: 0, accounts: [], today: '2026-11-20'}});
const invoice = box.innerHTML;
dpPaintActions(root, {kind: 'bill', id: 4, history: {owed_paise: 50000, settled_paise: 0, accounts: [], today: '2026-11-20'}});
console.log(JSON.stringify({invoice, bill: box.innerHTML}));
""")
    assert 'name="amount" inputmode="decimal" required value="12345.50"' in got['invoice']
    assert 'data-dp-tds' in got['invoice']
    assert 'value="500.00"' in got['bill'] and 'data-dp-tds' not in got['bill']


@needs_node
def test_typing_tds_lowers_the_amount_unless_it_was_changed_by_hand():
    got = run(['docpreview.js'], r"""
const form = (amount) => ({dataset: {}, elements: {amount: {value: amount, defaultValue: '1000.00'}, tds: {value: ''}}});
const auto = form('1000.00');
auto.elements.tds.value = '100';
dpTdsChanged(auto, 100000);
const first = auto.elements.amount.value;
auto.elements.tds.value = '150.50';
dpTdsChanged(auto, 100000);
const hand = form('400.00');
hand.elements.tds.value = '100';
dpTdsChanged(hand, 100000);
console.log(JSON.stringify({first, second: auto.elements.amount.value, hand: hand.elements.amount.value}));
""")
    assert got == {'first': '900.00', 'second': '849.50', 'hand': '400.00'}
