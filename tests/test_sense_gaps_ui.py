"""The screens' fit with the SENSE design, and the three endpoints that version added. Fictional data."""
from tests.gk_harness import STATIC, assert_wired, needs_node, run

@needs_node
def test_related_screens_share_a_tab_and_show_their_own_tab_bar():
    nav = (STATIC / 'nav.js').read_text(encoding='utf-8')
    # Attachments, Period close and Stock and purchases share the Banking and controls hub, which sits under Accounting and setup.
    for inside in ("view: 'moneyfiles'", "view: 'periodclose'", "view: 'findetail'"):
        line = next(x for x in nav.splitlines() if inside in x)
        assert "inside: 'bankfeed'" in line, line
    hub = next(x for x in nav.splitlines() if "view: 'bankfeed'" in x)
    assert "parent: 'ledger'" in hub, hub
    # Tax rules is a sub-tab of Reports and tax (the five-tab Money menu, PR 115), not part of the Bank feed hub.
    tax = next(x for x in nav.splitlines() if "view: 'taxrules'" in x)
    assert "parent: 'reports'" in tax and "inside:" not in tax, tax
    # Neither a sub-tab nor a hub member is a primary tab.
    assert 'class="sense-tabs"' in nav and '!t.parent && !t.inside' in nav


@needs_node
def test_sections_are_pills_and_only_the_chosen_one_is_drawn():
    got = run([], r"""
state.gk.ui.sectionAll = false;
const draw = () => gkSections('x', [['a', 'First', () => 'AAA'], ['b', 'Second', () => 'BBB']]);
const before = draw();
GK_SCREENS._any.click.section({dataset: {key: 'x', id: 'b'}});
console.log(JSON.stringify({before, after: draw()}));
""")
    assert 'sense-filter-pill active' in got['before'] and 'AAA' in got['before'] and 'BBB' not in got['before']
    assert 'BBB' in got['after'] and 'AAA' not in got['after']


@needs_node
def test_a_draft_offers_the_review_sheet():
    got = run([], r"""
let offered = null;
var senseOfferImmediateReview = (ticket, what) => { offered = [ticket, what]; };
replies['/api/x'] = {ticket_id: 12};
(async () => { await gkDraft('/api/x', {}, 'Thing drafted'); console.log(JSON.stringify(offered)); })();
""")
    assert got == [12, 'Thing drafted']


@needs_node
def test_account_change_drafts_with_the_server_fields():
    got = run(['account_fields.js', 'accountedit.js'], r"""
state.coa = {entity: {id: 2}, chart: {tree: [{id: 5, code: '6100', name: 'Fictional costs', children: [{id: 6, code: '6110', name: 'Fictional child'}]}]}};
replies['/api/books/accounts/update'] = {ticket_id: 3};
(async () => {
  const page = aePanel();
  await GK_SCREENS._any.submit.account({values: {account_id: '6', description: '', is_active: 'false', why: 'Fictional tidy'}});
  console.log(JSON.stringify({page, sent: calls.find(c => c[1] === 'POST')[2]}));
})();
""")
    assert 'Fictional child' in got['page']
    assert {k: v for k, v in got['sent'].items() if k != 'request_key'} == {'entity_id': 2, 'account_id': 6, 'is_active': False, 'why': 'Fictional tidy'}


def test_gstr1_and_reconciliation_statement_are_offered():
    assert "['gstr1', 'GSTR-1']" in (STATIC / 'reports.js').read_text(encoding='utf-8')
    assert "['brs', 'Reconciliation statement']" in (STATIC / 'bankfeed.js').read_text(encoding='utf-8')


def test_wired():
    assert_wired('accountedit.js')


@needs_node
def test_the_review_sheet_lists_every_value_being_approved():
    js = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    start = js.index('function senseReviewRows')
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    year = app[app.index('function yearBudgetFacts'):]
    function = year[:year.index('\n}\n') + 3] + js[start:js.index('async function senseOfferImmediateReview')]
    got = run([], function + r"""
console.log(JSON.stringify(senseReviewRows([{item_type: 'finance_goods_receipt', display_values: {entity_id: 'Fictional Studio'},
  after: {entity_id: 1, quantity: 5, unit_cost_paise: 35000, idempotency_key: 'secret-looking', note: ''}}])));
""")
    for text in ('finance goods receipt', 'Fictional Studio', 'quantity', 'Rs 350', 'unit cost'):
        assert text in got, text
    assert 'secret-looking' not in got and 'note' not in got
