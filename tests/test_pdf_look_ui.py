"""Settings -> Document look (pdflook.js) and the bill / invoice details sheet (docpreview.js). Fictional data only."""
import re

from tests.gk_harness import STATIC, assert_wired, needs_node, run

BRAND = {
    'display_name': 'Fictional Studio', 'address': '1 Sample Road', 'contact': '', 'footer': '', 'colour': '#0F766E',
    'logo_png_base64': '', 'show_payments_default': False, 'has_logo': False,
    'documents': [{'key': 'sales_invoice', 'label': 'Tax invoice', 'about': 'Client invoice.'},
                  {'key': 'purchase_order', 'label': 'Purchase order', 'about': 'Order sheet.'}],
}
SETUP = f"replies['/api/settings/pdf-branding'] = {BRAND!r}; state.view = 'pdflook';".replace('False', 'false').replace('True', 'true')


@needs_node
def test_screen_shows_the_form_and_a_sample_link_for_each_layout():
    got = run(['pdflook.js'], SETUP + r"""
(async () => { console.log(JSON.stringify(await settle(plView))); })();
""")
    assert 'type="color"' in got and 'value="#0F766E"' in got and 'name="display_name"' in got
    assert 'preview.pdf?doc=sales_invoice' in got and 'preview.pdf?doc=purchase_order' in got
    assert 'Sample with payments' in got and got.count('Sample with payments') == 1     # only invoice (bill is not listed here)
    assert 'Remove logo' not in got


@needs_node
def test_saving_sends_the_text_fields_and_the_logo_only_when_it_changed():
    got = run(['pdflook.js'], SETUP + r"""
replies['/api/settings/pdf-branding'] = {...replies['/api/settings/pdf-branding']};
(async () => {
  await settle(plView);
  const form = {values: {display_name: ' New Name ', address: 'A', contact: 'c', footer: 'f', bank_details: '', colour: '#112233'},
                elements: {show_payments_default: {checked: true}}};
  await plSave(form);                                    // no new picture: no logo key
  const first = calls.find(c => c[1] === 'PUT')[2];
  calls.length = 0;
  state.gk.ui.plDraft = {logo_png_base64: 'QUJD'}; state.gk.ui.plLogoChanged = true;
  await plSave(form);
  console.log(JSON.stringify({first, second: calls.find(c => c[1] === 'PUT')[2]}));
})();
""")
    assert got['first'] == {'display_name': 'New Name', 'address': 'A', 'contact': 'c', 'footer': 'f',
                            'bank_details': '', 'colour': '#112233', 'show_payments_default': True, 'styles': {}, 'designs': {}}
    assert got['second']['logo_png_base64'] == 'QUJD'


@needs_node
def test_details_sheet_words_and_reversed_rows():
    got = run(['docpreview.js'], r"""
const h = {rows: [{date: '2026-01-02', reference: 'A-1', method: 'Sample Bank', kind: 'payment', amount_paise: 3000, reversed: false},
                  {date: '2026-01-03', reference: 'A-2', method: 'Sample Bank', kind: 'payment', amount_paise: 2000, reversed: true}],
           reversed_count: 1, payment_count: 1, part_payment_count: 1};
console.log(JSON.stringify({two: dpPartWords({part_payment_count: 2}), one: dpPartWords({part_payment_count: 1}),
  paid: dpPartWords({part_payment_count: 0, payment_count: 3}), none: dpPartWords({part_payment_count: 0, payment_count: 0}),
  rows: dpRows(h), empty: dpRows({rows: [], reversed_count: 0})}));
""")
    assert got['two'] == '2 part-payments, balance still due' and got['one'] == '1 part-payment, balance still due'
    assert got['paid'] == '3 payments, fully paid' and got['none'] == 'No payments yet'
    assert 'dp-reversed' in got['rows'] and 'Reversed' in got['rows'] and 'Rs 30' in got['rows']
    assert 'Nothing has been paid' in got['empty']


@needs_node
def test_scripts_are_wired_and_follow_the_security_rules():
    assert_wired('pdflook.js', 'pdflook', accounts=False)
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    order = re.findall(r'<script src="/static/([^"]+)"', html)
    assert order.index('books.js') < order.index('docpreview.js') and order.index('sales.js') < order.index('docpreview.js')
    assert '/static/docpreview.css' in html
    js = (STATIC / 'docpreview.js').read_text(encoding='utf-8')
    assert 'style="' not in js and not re.search(r'\son[a-z]+=', js) and '<iframe' not in js
    assert 'data-dp-kind="bill"' in (STATIC / 'books.js').read_text(encoding='utf-8')
    assert 'data-dp-kind="invoice"' in (STATIC / 'sales.js').read_text(encoding='utf-8')


@needs_node
def test_details_sheet_sends_a_payment_for_approval_and_refuses_too_much():
    got = run(['docpreview.js'], r"""
replies['/api/books/pay-selected'] = {ticket_id: 7, item_count: 1};
replies['/api/sales/receipts'] = {ticket_id: 8};
globalThis.dpClose = () => {};
const make = (kind, amount) => {
  const els = {amount: {value: amount}, date: {value: '2026-01-05'}, account: {value: '3'}, reference: {value: ' UTR-1 '}};
  const root = {dpCtx: {kind, id: 12, history: {owed_paise: 50000, entity_id: 4}}};
  return {elements: els, closest: () => root};
};
(async () => {
  let refused = '';
  try { await dpSubmitPay(make('bill', '501')); } catch (e) { refused = e.message; }
  await dpSubmitPay(make('bill', '250.50'));
  await dpSubmitPay(make('invoice', '100'));
  console.log(JSON.stringify({refused, bill: calls.find(c => c[0] === '/api/books/pay-selected')[2],
                              receipt: calls.find(c => c[0] === '/api/sales/receipts')[2]}));
})();
""")
    assert 'up to' in got['refused']
    bill = got['bill']
    assert bill['entity_id'] == 4 and bill['paid_through_id'] == 3 and bill['payment_reference'] == 'UTR-1'
    assert bill['items'] == [{'kind': 'direct_bill', 'bill_id': 12, 'amount_paise': 25050}]
    receipt = got['receipt']
    assert receipt['invoice_id'] == 12 and receipt['deposit_account_id'] == 3 and receipt['amount_paise'] == 10000 and receipt['tds_paise'] == 0


@needs_node
def test_history_rows_link_to_their_own_document():
    got = run(['docpreview.js'], r"""
const row = (kind, extra = {}) => ({id: 5, kind, reversed: false, ...extra});
console.log(JSON.stringify({
  billPay: dpRowLink('bill', row('payment')), invReceipt: dpRowLink('invoice', row('payment')),
  invCredit: dpRowLink('invoice', row('credit')), tds: dpRowLink('invoice', row('tds')),
  reversed: dpRowLink('invoice', row('payment', {reversed: true})), billCredit: dpRowLink('bill', row('credit'))}));
""")
    assert '/api/books/payments/5/pdf' in got['billPay'] and 'Voucher PDF' in got['billPay']
    assert '/api/sales/receipts/5/pdf' in got['invReceipt'] and '/api/sales/credit-notes/5/pdf' in got['invCredit']
    assert got['tds'] == got['reversed'] == got['billCredit'] == ''


def test_details_sheet_keeps_keyboard_and_screen_reader_users_inside():
    """Found with a real browser: focus must land on the Close button (not the backdrop) and Tab must stay in the sheet."""
    js = (STATIC / 'docpreview.js').read_text(encoding='utf-8')
    assert "querySelector('button[data-dp-close]').focus()" in js         # the backdrop also carries data-dp-close
    assert "e.key !== 'Tab'" in js and 'e.shiftKey' in js                  # focus trap
    assert 'role="status" aria-live="polite" data-dp-status' in js         # spoken summary on load and on toggle
    assert 'role="switch"' in js and 'aria-modal="true"' in js


@needs_node
def test_details_sheet_offers_to_reverse_each_payment_and_credit():
    """The server can reverse receipts, client credit notes, bill payments and supplier credits; the sheet now offers it."""
    got = run(['docpreview.js'], r"""
const row = (kind, extra = {}) => ({id: 9, kind, reference: 'R-9', date: '2026-01-02', amount_paise: 1000, reversed: false, ...extra});
const rows = kind => dpRows({rows: [row('payment'), row('tds'), row('credit'), row('advance'), row('payment', {id: 10, reversed: true}),
                                    row('advance', {id: 11, source_kind: 'vendor_credit'})], reversed_count: 1}, kind);
const invoice = rows('invoice'), bill = rows('bill');
state.user.role = 'viewer';
const viewer = rows('invoice');
console.log(JSON.stringify({invoice, bill, viewer}));
""")
    for page in (got['invoice'], got['bill']):
        assert 'data-dp-undo="payment" data-id="9"' in page and 'data-dp-undo="credit" data-id="9"' in page
        assert 'data-id="10"' not in page and 'data-dp-undo="tds"' not in page    # never a reversed row or a TDS row
    assert 'data-dp-undo="advance"' in got['invoice'] and got['invoice'].count('data-dp-undo=') == 4
    assert 'data-dp-undo="advance" data-id="9"' in got['bill'] and got['bill'].count('data-dp-undo=') == 4
    # v87: a supplier credit applied to a bill can be undone too, with its own wording.
    assert 'data-dp-undo="supplier_credit" data-id="11"' in got['bill']
    assert 'data-dp-undo' not in got['viewer']


@needs_node
def test_reversing_from_the_details_sheet_sends_the_right_request_for_approval():
    got = run(['docpreview.js'], r"""
replies['/api/universal/proposals'] = {ticket_id: 21};
replies.reason = '  Entered twice by mistake  ';
globalThis.dpClose = () => {};
const btn = {disabled: false};
(async () => {
  for (const [kind, key] of [['invoice', 'payment'], ['invoice', 'credit'], ['invoice', 'advance'], ['bill', 'payment'], ['bill', 'credit'], ['bill', 'advance']]) {
    const u = DP_UNDO[kind][key];
    await dpAskReversal(btn, 'Why?', u.kind, {[u.key]: 9}, 'test', 'Reversal');
  }
  await dpAskReversal(btn, 'Why?', 'finance_reverse_direct_bill', {bill_id: 4}, 'test', 'Bill reversal');
  replies.reason = '';
  await dpAskReversal(btn, 'Why?', 'sales_reverse_receipt', {receipt_id: 9}, 'test', 'Reversal');
  console.log(JSON.stringify({sent: calls.filter(c => c[0] === '/api/universal/proposals').map(c => c[2]),
                              notes: calls.filter(c => c[0] === 'notify').map(c => c[1])}));
})();
""")
    sent = got['sent']
    assert [(s['kind'], s['data']) for s in sent] == [
        ('sales_reverse_receipt', {'receipt_id': 9, 'reason': 'Entered twice by mistake'}),
        ('sales_reverse_credit_note', {'credit_note_id': 9, 'reason': 'Entered twice by mistake'}),
        ('sales_reverse_advance_allocation', {'allocation_id': 9, 'reason': 'Entered twice by mistake'}),
        ('finance_reverse_direct_bill_payment', {'payment_id': 9, 'reason': 'Entered twice by mistake'}),
        ('finance_reverse_vendor_credit', {'vendor_credit_id': 9, 'reason': 'Entered twice by mistake'}),
        ('finance_reverse_direct_bill_allocation', {'allocation_id': 9, 'reason': 'Entered twice by mistake'}),
        ('finance_reverse_direct_bill', {'bill_id': 4, 'reason': 'Entered twice by mistake'}),
    ]                                                                   # an empty reason sends nothing
    assert 'Bill reversal #21 sent for approval.' in got['notes']


@needs_node
def test_details_sheet_shows_history_always_and_offers_bill_reversal_only_when_nothing_is_settled():
    got = run(['docpreview.js'], r"""
const slot = () => ({innerHTML: '', textContent: '', href: ''});
const make = () => { const s = {'[data-dp-body]': slot(), '[data-dp-status]': slot(), '[data-dp-pdf]': slot(), '[data-dp-actions]': slot()};
                     return {s, querySelector: q => s[q]}; };
const hist = (settled, rows = []) => ({rows, reversed_count: 0, total_paise: 5000, settled_paise: settled, owed_paise: 5000 - settled,
                                      part_payment_count: 0, payment_count: rows.length, accounts: [], share: {}});
const paid = [{id: 3, kind: 'payment', reference: 'UTR-3', amount_paise: 2000, reversed: false}];
const adv = [{id: 4, kind: 'advance', reference: 'advance #1', amount_paise: 2000, reversed: false, source_kind: 'advance'}];
const vcApplied = [{id: 5, kind: 'advance', reference: 'vendor_credit #2', amount_paise: 2000, reversed: false, source_kind: 'vendor_credit'}];
const out = {};
for (const [name, kind, h] of [['billOpen', 'bill', hist(0)], ['billPaid', 'bill', hist(2000, paid)], ['billAdvance', 'bill', hist(2000, adv)], ['billCredit', 'bill', hist(2000, vcApplied)],
                               ['invAdvance', 'invoice', hist(2000, adv)]]) {
  const r = make(); const ctx = {kind, id: 4, showPayments: false, history: h};
  dpPaint(r, ctx); dpPaintActions(r, ctx);
  out[name] = {body: r.s['[data-dp-body]'].innerHTML, actions: r.s['[data-dp-actions]'].innerHTML};
}
console.log(JSON.stringify(out));
""")
    assert 'Reverse bill' in got['billOpen']['actions']
    assert 'Reverse bill' not in got['billPaid']['actions'] and 'first reverse the payments' in got['billPaid']['actions']
    assert 'UTR-3' in got['billPaid']['body']                           # the list shows even with the PDF switch off
    assert 'no reverse button yet' not in got['billAdvance']['actions'] and 'data-dp-undo="advance"' in got['billAdvance']['body']
    # v87: an applied supplier credit now has its own Reverse button, so the old "ask an admin" note is gone.
    assert 'no reverse button yet' not in got['billCredit']['actions'] and 'data-dp-undo="supplier_credit"' in got['billCredit']['body']
    assert 'no reverse button yet' not in got['invAdvance']['actions'] and 'data-dp-undo="advance"' in got['invAdvance']['body']
