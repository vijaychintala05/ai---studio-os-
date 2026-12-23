"""Money -> Expenses, All bills, Payments made and Contacts as full pages (moneylists.js), and the screen bugs fixed with
them. Fictional data only."""
import json
import re
import subprocess
from pathlib import Path

from tests.gk_harness import STATIC, assert_wired, needs_node, run

SETUP = r"""
const x = (id, more) => ({id, date: '2026-06-0' + id, vendor: 'Fictional Paints ' + id, note: 'Fictional note', project: 'Villa ' + (id % 2 ? 'A' : 'B'), project_id: id,
  amount_paise: id * 100050, tax_paise: 0, expense_account: 'Materials', category: 'Materials', paid_through: 'Cash', reference_number: '', company: 'Fictional Studio',
  customer: '', submitted_by: 'Fictional Person', billing: '', staff_claim: false, has_receipt: id === 1, reversed: false, matched: false, can_reverse: true, blocked_reason: '', entity_id: 1, ...more});
const url = '/api/books/expenses?include_reversed=true&limit=2000';
replies[url] = {expenses: [x(1), x(2), x(3), x(4, {reversed: true})], truncated: false};
replies['/api/books/expenses/2/details'] = {expense: x(2, {tax_paise: 5000}), lines: [{account: 'Materials', description: 'Paint', net_paise: 195100, tax_bps: 500, tax_paise: 5000}],
  journal: [{journal_id: 9, account: 'Materials', side: 'debit', amount_paise: 200100}, {journal_id: 9, account: 'Cash', side: 'credit', amount_paise: 200100}],
  receipts: [], documents: [{document_id: 6, document_name: 'fictional-bill.pdf', note: ''}], history: [{text: 'Approved and saved', by: 'Fictional Owner', at: '2026-06-02', ticket_id: 12}],
  voucher: {company: 'Fictional Studio', address: '1 Sample Road', contact: '', gstin: '29ABCDE1234F1Z5', logo: '', supplier_gstin: '', amount_words: 'Indian Rupees Two Thousand and One Only'}};
globalThis.approvalFiles = () => ""; vm_state = state; state.view = 'expenses'; state.projects = [];
globalThis.localStorage = {store: {}, getItem(k) { return this.store[k] ?? null; }, setItem(k, v) { this.store[k] = v; }};
"""
SCRIPTS = ['books.js', 'moneylists.js']
ROWS = "const ids = html => [...html.matchAll(/data-ml-row=\"(\\d+)\"/g)].map(m => Number(m[1]));"


def ui(body):
    setup = SETUP.replace('vm_state = state; ', '')
    return run(SCRIPTS, setup + ROWS + '(async () => {' + body + '})();')


@needs_node
def test_expenses_open_on_everything_not_reversed_newest_first_with_a_total():
    got = ui("const page = await settle(() => mlView('expenses')); console.log(JSON.stringify({page, ids: ids(page)}));")
    assert got['ids'] == [3, 2, 1]                       # the reversed one is only under "Reversed"
    assert '3 expenses · Total' in got['page'] and 'Reversed (1)' in got['page'] and 'No receipt (2)' in got['page']


@needs_node
def test_search_finds_words_and_amounts_and_filters_narrow_the_list():
    got = ui(r"""
  await settle(() => mlView('expenses')); const st = mlState('expenses'), out = {};
  const show = () => ids(mlView('expenses'));
  st.q = 'paints 2'; out.words = show();
  st.q = '2,001'; out.amount = show();
  st.q = ''; ML_CHANGES.mlPick({name: 'project', value: 'Villa A'}); out.project = show();
  ML_CLICKS.mlView({dataset: {id: 'noreceipt'}}); out.both = show();
  st.q = 'nothing like this'; out.none = mlView('expenses').includes('Clear filters');
  ML_CLICKS.mlClear(); ML_CLICKS.mlView({dataset: {id: 'reversed'}}); out.reversed = show();
  console.log(JSON.stringify(out));""")
    assert got == {'words': [2], 'amount': [2], 'project': [3, 1], 'both': [3], 'none': True, 'reversed': [4]}


@needs_node
def test_sorting_by_a_heading_says_so_to_a_screen_reader_and_turns_round():
    got = ui(r"""
  await settle(() => mlView('expenses')); const click = () => ML_CLICKS.mlSort({dataset: {id: 'amount_paise'}});
  click(); const first = mlView('expenses'); click(); const second = mlView('expenses');
  console.log(JSON.stringify({first: ids(first), second: ids(second), says: /aria-sort="ascending"><button[^>]*data-id="amount_paise"/.test(second)}));""")
    assert got == {'first': [3, 2, 1], 'second': [1, 2, 3], 'says': True}


@needs_node
def test_dates_follow_the_april_to_march_year_and_are_asked_of_the_server():
    got = ui(r"""
  ML_CHANGES.mlPeriod({value: 'last_month'}); mlView('expenses'); await new Promise(r => setTimeout(r, 0));
  console.log(JSON.stringify({asked: calls[0][0], year: mlPeriod('year'), last: mlPeriod('last_year'), own: mlPeriod('custom', '2026-01-02', '')}));""")
    assert got['asked'].endswith('date_from=2026-05-01&date_to=2026-05-31')
    assert got['year'] == ['2026-04-01', '2027-03-31'] and got['last'] == ['2025-04-01', '2026-03-31'] and got['own'] == ['2026-01-02', '']


@needs_node
def test_an_open_expense_shows_gst_proof_journal_history_and_its_actions():
    page = ui("mlState('expenses').open = 2; console.log(JSON.stringify(await settle(() => mlView('expenses'))));")
    for words in ('fictional-bill.pdf', 'GST inside the amount', '>Receipt</button>', '>Journal entry</button>', 'Approved and saved', 'Request #12',
                  'data-bk-expense-action="edit"', 'data-bk-expense-action="reverse"', 'data-action="bm-copy-expense"', 'Close this expense'):
        assert words in page, words


@needs_node
def test_the_switch_shows_the_expense_as_a_voucher_or_as_its_journal_entry():
    voucher = ui("Object.assign(mlState('expenses'), {open: 2, mode: 'receipt'}); console.log(JSON.stringify(await settle(() => mlView('expenses'))));")
    for words in ('Expense voucher', 'EXP-2', 'Fictional Studio', '1 Sample Road', 'GSTIN 29ABCDE1234F1Z5', 'Fictional Paints 2',
                  'Indian Rupees Two Thousand and One Only', 'Received by', 'Approved by', 'Fictional Owner', 'Print or save as PDF'):
        assert words in voucher, words
    assert 'Approved and saved' not in voucher and 'ml-history' not in voucher
    journal = ui("Object.assign(mlState('expenses'), {open: 2, mode: 'journal'}); console.log(JSON.stringify(await settle(() => mlView('expenses'))));")
    for words in ('#9', 'Debit', 'Credit', 'Total'):
        assert words in journal, words
    assert 'fictional-bill.pdf' not in journal


@needs_node
def test_a_download_has_the_shown_rows_and_never_a_formula():
    got = ui(r"""
  const st = mlState('expenses'); st.cols = ['vendor', 'amount_paise'];
  console.log(JSON.stringify(mlCsv(ML_LISTS.expenses, st, [x(1, {vendor: '=1+1'}), x(2, {vendor: 'Say "hi"'})])));""")
    assert got.split('\r\n') == ['"Paid to","Amount (Rs)"', '"\'=1+1","1000.50"', '"Say ""hi""","2001.00"']


@needs_node
def test_chosen_columns_are_kept_and_the_last_one_cannot_be_removed():
    got = ui(r"""
  const st = mlState('expenses'); st.cols = ['vendor', 'date'];
  ML_CHANGES.mlCol({checked: false, dataset: {id: 'date'}}); ML_CHANGES.mlCol({checked: false, dataset: {id: 'vendor'}});
  console.log(JSON.stringify({cols: st.cols, notes: calls.filter(c => c[0] === 'notify').length}));""")
    assert got == {'cols': ['vendor'], 'notes': 1}


@needs_node
def test_bills_and_contacts_use_the_same_list():
    got = ui(r"""
  replies['/api/books/bills-list'] = {total: 2, bills: [
    {id: 1, kind: 'direct_bill', bill_date: '2026-06-01', due_date: '2026-06-02', invoice_number: 'F-1', supplier_id: 5, supplier_name: 'Fictional Paints', project: 'Villa A, Villa B', project_ids: [1, 2], status: 'Overdue', days_overdue: 3, amount_paise: 5000, owed_paise: 5000},
    {id: 2, kind: 'direct_bill', bill_date: '2026-06-02', invoice_number: 'F-2', supplier_id: 5, supplier_name: 'Fictional Paints', project: 'Villa C', project_ids: [3], status: 'Paid', amount_paise: 100, owed_paise: 0}]};
  replies['/api/books/contacts'] = {contacts: [{id: 5, name: 'Fictional Paints', kind: 'vendor', we_owe_paise: 5000, owes_us_paise: 0}, {id: 6, name: 'Fictional Client', kind: 'client', we_owe_paise: 0, owes_us_paise: 900}]};
  const out = {};
  state.view = 'bills'; out.bills = await settle(() => mlView('bills')); state.scope = {project_id: 2}; out.scoped = ids(mlView('bills')); state.scope = null;
  state.view = 'contacts'; await settle(() => mlView('contacts')); ML_CLICKS.mlView({dataset: {id: 'owesus'}}); out.owes = ids(mlView('contacts'));
  console.log(JSON.stringify(out));""")
    assert 'data-dp-kind="bill" data-dp-id="1"' in got['bills'] and '3 days late' in got['bills'] and 'Overdue (1)' in got['bills']
    assert got['scoped'] == [1] and got['owes'] == [6]


def test_the_pages_are_wired_into_the_menu_and_the_app():
    for view in ('expenses', 'bills', 'paid', 'contacts'):
        assert f"view:'{view}'" in (STATIC / 'nav.js').read_text(encoding='utf-8')
        assert f"'{view}'" in (STATIC / 'interaction.js').read_text(encoding='utf-8')
    assert_wired('moneylists.js')
    assert_wired('activitylog.js', 'activity')


# ------------------------------------------------------------------------------------- the bugs
def node(body):
    out = subprocess.run(['node', '-e', body], capture_output=True, text=True, encoding='utf-8', timeout=30, cwd=STATIC)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def function(script, name):
    """One top-level function, as written in the page script."""
    return re.search(rf'^(?:async )?function {name}\(.*?^}}', (STATIC / script).read_text(encoding='utf-8'), re.S | re.M).group(0)


@needs_node
def test_an_address_opens_one_expense_and_rubbish_is_ignored():
    got = node(function('flows.js', 'flowFromAddress') + r"""
      console.log(JSON.stringify(['#/expenses', '#/expenses/84', '#/sales/invoices', '#/expenses/84/x', '#token', '', '#/<b>'].map(flowFromAddress)))""")
    assert got == [{'v': 'expenses', 'pid': None}, {'v': 'expenses', 'pid': 84}, {'v': 'sales', 'pid': 'invoices'}, None, None, None, None]


@needs_node
def test_closing_a_side_panel_asks_before_throwing_away_what_was_typed():
    got = node(function('sense_ux.js', 'senseLeaveDrawer') + r"""
      const SENSE_DRAWER = {open: true}; let form = null, asked = [], answer = false, closed = 0;
      const document = {querySelector: () => form}; const confirm = q => { asked.push(q); return answer; }; const closeSenseDrawer = () => { closed += 1; };
      const out = []; senseLeaveDrawer(); out.push(closed);
      form = {id: 'coaExpenseForm'}; senseLeaveDrawer(); out.push(closed); answer = true; senseLeaveDrawer(); out.push(closed);
      console.log(JSON.stringify({out, asked}))""")
    assert got == {'out': [1, 1, 2], 'asked': ['Discard what you typed?'] * 2}
    ux = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    assert "e.target.closest('#senseDrawer form')" in ux and "SENSE_DRAWER.kind === 'ask' || e.target.type === 'search'" in ux


@needs_node
def test_amounts_have_no_decimals_or_two_never_one():
    got = node("const src = require('fs').readFileSync('app.js', 'utf8'); eval(src.match(/^function inr\\(n\\)\\{.*$/m)[0] + ';globalThis.inr = inr');"
               "console.log(JSON.stringify([1250.5, 1250, -0.05, 0, 1234567.891].map(inr)))")
    assert got == ['₹1,250.50', '₹1,250', '-₹0.05', '₹0', '₹12,34,567.89']


@needs_node
def test_an_expense_from_a_bank_line_keeps_the_bank_and_leaves_the_invoice_number_empty():
    source = (STATIC / 'bankfeed.js').read_text(encoding='utf-8')
    prefill = source[source.index("action === 'record-expense'"):source.index("action === 'record-expense'") + 1500]
    assert 'paid_through_id: String(bank.gl_account_id)' in prefill and 'reference:' not in prefill and 'line.description' in prefill
    assert '{entityId: state.bf.entityId, bankId: bank.id}' in prefill


@needs_node
def test_bank_lines_show_the_banks_own_words_and_can_be_searched():
    got = run(['bankfeed.js'], r"""
      Object.assign(state.bf, {entityId: 1, bankId: 2, feed: {uncategorised: [
        {id: 1, booking_date: '2026-06-01', statement_reference: 'UTR-1', description: 'FICTIONAL TEMPO HIRE', signed_amount_paise: -150000, match_suggestions: []},
        {id: 2, booking_date: '2026-06-02', statement_reference: 'UTR-2', signed_amount_paise: 90000, match_suggestions: []}]}});
      const ids = () => [...bfFeedLinesHtml().matchAll(/data-bf-line="(\d+)"/g)].map(m => Number(m[1]));
      const out = {page: bfFeedLinesHtml(), all: ids()};
      state.bf.q = 'tempo'; out.words = ids(); state.bf.q = '900'; out.amount = ids(); state.bf.q = ''; state.bf.way = 'out'; out.out = ids();
      console.log(JSON.stringify(out));""")
    assert 'FICTIONAL TEMPO HIRE' in got['page'] and 'UTR-1' in got['page']
    assert (got['all'], got['words'], got['amount'], got['out']) == ([1, 2], [1], [2], [1])


@needs_node
def test_many_alike_lines_in_the_activity_log_read_as_one():
    got = run(['activitylog.js'], r"""
      globalThis.x = 0; activitySummary = a => a.description;
      console.log(JSON.stringify(acFold([{description: 'Bank line', actor: 'a'}, {description: 'Bank line', actor: 'a'}, {description: 'Bank line', actor: 'b'}]).map(a => a.plain || a.description)));""")
    assert got == ['Bank line × 2', 'Bank line']


def test_menu_badge_and_chart_and_pay_now_width():
    nav = (STATIC / 'nav.js').read_text(encoding='utf-8')
    assert 'const inside = !t.view ? 0' in nav      # an entry with no screen of its own (Bills due & Pay) read "+15"
    assert "state.moneyEntry = null; state.moneyReturn = null; state.coa = null;" in (STATIC / 'chart.js').read_text(encoding='utf-8')
    assert re.search(r'\.bk-due-pay\{min-width:', (STATIC / 'money.css').read_text(encoding='utf-8'))


@needs_node
def test_closing_an_expense_correction_respects_discard_confirmation():
    # Exercise the actual registered Close/Cancel listener and the shared dirty-form guard.
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    guard = (STATIC / 'moneylists.js').read_text(encoding='utf-8')
    handler = re.search(r"document\.addEventListener\('click', e => \{\n  if \(!e\.target\.closest\?\.\('\[data-bk-exp-edit-cancel\]'\)\) return;.*?\n\}\);", books, re.S).group(0)
    leave = re.search(r'^const mlLeaveEdit = .*?;$', guard, re.M).group(0)
    got = node(r"""
      let dirty = false, accept = false, listener, redraws = 0, asked = [];
      const state = {view: 'expenses', bk: {expenseEditId: 7}};
      const document = {addEventListener: (type, fn) => {listener = fn;}, querySelector: selector => dirty ? {} : null};
      const confirm = text => {asked.push(text); return accept;};
      const bkRedrawExpenses = () => {redraws++;};
      """ + leave + handler + r"""
      const fire = () => {state.bk.expenseEditId = 7; listener({target: {closest: () => ({})}}); return state.bk.expenseEditId;};
      const clean = fire();
      dirty = true; const keep = fire();
      accept = true; const discard = fire();
      state.view = 'books'; accept = false; const legacy = fire();
      console.log(JSON.stringify({clean, keep, discard, legacy, redraws, asked}));
      """)
    assert got == {'clean': None, 'keep': 7, 'discard': None, 'legacy': None,
                   'redraws': 3, 'asked': ['Discard what you typed?'] * 2}


@needs_node
def test_bank_expense_opener_uses_explicit_company_not_chart_and_checks_suggestions():
    got = node(r"""
      const calls = [], notices = [];
      const state = {session: 1, view: 'bankfeed', coaEntity: 1, bf: {entityId: 2, bankId: 9},
        projects: [{id: 7, company_id: 1}, {id: 8, company_id: 2}]};
      const api = async url => {calls.push(url); return {entity_id: Number(url.split('/').pop()),
        company_name: 'Fictional Studio', today: '2026-11-12', recipes: [{key: 'expense', default_settlement: 'bank',
          paid_through: [{id: 91}], items: [{id: 99}]}]};};
      const coaLoad = async () => {throw new Error('Unexpected chart load');};
      const formRequestKey = () => 'fictional-key';
      const switchView = v => {state.view = v;};
      const notify = s => notices.push(s);
      """ + function('money_form.js', 'openMoneyEntry') + r"""
      (async () => {
        const context = {entityId: 2, bankId: 9}, out = {};
        const run = async (project, paid, account, ctx) => {
          state.view = 'bankfeed'; state.moneyEntry = null;
          await openMoneyEntry(project, {project_id: String(project || ''), paid_through_id: String(paid), expense_account_id: String(account)}, ctx);
          const m = state.moneyEntry; return m ? [m.options.entity_id, m.values.project_id, m.values.paid_through_id, m.values.expense_account_id] : null;
        };
        out.office = await run(null, 91, 99, context);
        out.compatible = await run(8, 91, 99, context);
        out.incompatible = await run(7, 91, 13, context);
        out.missingBank = await run(null, 1, 99, context);
        out.ordinary = await run(7, 91, 99, null);
        console.log(JSON.stringify({out,calls,notices}));
      })();""")
    assert got['out'] == {'office': [2, '', '91', '99'], 'compatible': [2, '8', '91', '99'],
                          'incompatible': [2, '', '91', ''], 'missingBank': None, 'ordinary': [1, '7', '91', '99']}
    assert got['calls'] == ['/api/finance-ledger/entry-form/2'] * 4 + ['/api/finance-ledger/entry-form/1']
    assert 'suggested project' in got['notices'][0] and 'expense account' in got['notices'][0]
    assert 'bank account is not available' in got['notices'][1]
