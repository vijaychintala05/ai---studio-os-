"""Walk round 3: what the third browser walk found. Create forms on the older Work screen carry the server's limits,
a recorded expense's Change form is the Record expense form (same lists, labels and limits, plus paid through, a
customer, billable and No supplier), a staff claim can be corrected, a time entry's typed activity is never dropped,
an account with entries keeps its type on the form, a person's working minutes and job date are checked before
drafting, and a discount on a quote line shows the rate it saves. Fictional data only."""
from __future__ import annotations

import json
import re
import subprocess

from studioos.db import FinanceExpense, SessionLocal
from tests.conftest import write
from tests.gk_harness import STATIC, needs_node, run


def _node(program: str):
    out = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30,
                         cwd=str(STATIC.parents[1]))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ------------------------------------------------------------------ 1. the older Work screen's create forms

def test_work_create_forms_carry_the_same_limits_as_their_change_panels():
    js = (STATIC / 'work_mgmt.js').read_text(encoding='utf-8')
    for name_id, limit in (('id="wmDrwNo" name="drawing_no"', 80), ('id="wmDrwTitle" name="title"', 240),
                           ('id="wmDrwRev" name="revision"', 30), ('id="wmDrwNotes" name="notes"', 2000),
                           ('id="wmMsTitle" name="title"', 200), ('id="wmRfiNo" name="rfi_no"', 80),
                           ('id="wmRfiTitle" name="title"', 240), ('id="wmBoqCode" name="item_code"', 80),
                           ('id="wmBoqDesc" name="description"', 240)):
        ident, name = re.findall(r'"(\w+)"', name_id)
        tag = next(line for line in js.splitlines() if (f"'{ident}'" in line or f'id="{ident}"' in line) and f'name="{name}"' in line)
        assert f'maxlength="{limit}"' in tag, (name_id, tag)


# ------------------------------------------------------------------ 2. a recorded expense's Change form

EXPENSE = r"""
const fs = require('node:fs'); const vm = require('node:vm');
const src = fs.readFileSync('studioos/static/books.js', 'utf8');
const pick = name => src.slice(src.indexOf(`function ${name}(`), src.indexOf('\n}\n', src.indexOf(`function ${name}(`)) + 3);
const ctx = vm.createContext({esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'),
  accountLabel: a => [a.code, a.name].filter(Boolean).join(' '), bkDay: d => d, bkRs: n => 'Rs ' + n, bkCleanAmount: s => String(s).replace(/,/g, '').trim(), BK_WRITE_ROLES: ['admin'],
  state: {user: {role: 'admin'}, bk: {expenseEditId: 3,
    billOpts: {projects: [{id: 31, name: 'Fictional Villa', company_id: 1}]},
    expenseOpts: {1: {recipes: [{key: 'expense',
      items: [{id: 21, code: '5100', name: 'Fictional Materials', account_type_label: 'Cost of Goods Sold'},
              {id: 22, code: '5200', name: 'Fictional Travel', account_type_label: 'Expense'}],
      parties: [{id: 11, name: 'Fictional Paints'}, {id: 12, name: 'Fictional Tiles'}],
      customers: [{id: 41, name: 'Fictional Client'}],
      paid_through: [{id: 51, name: 'Fictional Cash'}, {id: 52, name: 'Fictional Bank'}]}]}}}}});
for (const f of ['bkParsePaise', 'bkExpenseEditOpts', 'bkExpenseTaxField', 'bkExpenseEditHtml', 'bkExpenseEditChanges', 'bkExpensesHtml']) vm.runInContext(pick(f), ctx);
const row = {id: 3, entity_id: 1, date: '2026-11-30', vendor: 'Fictional Paints', vendor_id: 11, note: 'Primer', project: 'Fictional Villa',
  project_id: 31, expense_account_id: 21, paid_through: 'Fictional Cash', paid_through_id: 51, amount_paise: 12345,
  reference_number: 'INV-1', customer_id: null, billable_flag: false, no_vendor_name: '', can_reverse: true};
ctx.row = row;
const html = vm.runInContext('bkExpensesHtml({expenses: [row]})', ctx);
const base = "{date: '2026-11-30', vendor_id: '11', no_vendor_name: '', paid_through_id: '51', expense_account_id: '21', amount: '123.45', customer_id: '', billable: 'false', project_id: '31', reference_number: 'INV-1', note: 'Primer', reason: 'Fictional'}";
const changed = vm.runInContext(`bkExpenseEditChanges(row, {...${base}, paid_through_id: '52', customer_id: '41', billable: 'true'})`, ctx);
const payee = vm.runInContext(`bkExpenseEditChanges(row, {...${base}, vendor_id: 'none', no_vendor_name: 'Fictional tea stall'})`, ctx);
const errors = {};
for (const [k, v] of Object.entries({
  noPayee: `{...${base}, vendor_id: 'none'}`, payeeWithSupplier: `{...${base}, no_vendor_name: 'Fictional stall'}`,
  billableAlone: `{...${base}, billable: 'true'}`, noSupplier: `{...${base}, vendor_id: ''}`})) {
  try { vm.runInContext(`bkExpenseEditChanges(row, ${v})`, ctx); errors[k] = ''; } catch (e) { errors[k] = e.message; }
}
ctx.claim = {...row, staff_claim: true, paid_through: 'Staff claims', paid_through_id: 61};
const claimHtml = vm.runInContext(`(state.bk.expenseEditId = 3, bkExpenseEditHtml(claim))`, ctx);
const claimChange = vm.runInContext(`bkExpenseEditChanges(claim, {...${base}, paid_through_id: '52', note: 'Primer, two coats'})`, ctx);
console.log(JSON.stringify({html, changed, payee, errors, claimHtml, claimChange}));
"""


@needs_node
def test_the_expense_change_form_matches_record_expense_and_sends_only_changes():
    got = _node(EXPENSE)
    html = got['html']
    form = (STATIC / 'money_form.js').read_text(encoding='utf-8')
    labels = ['Date *', 'Expense Account *', 'Amount *', 'Paid Through *', 'Supplier *', 'Invoice#', 'Client',
              'Bill this to the client', 'Project', 'Notes', 'Why *']
    for label in labels:
        assert f'<span>{label}</span>' in html, label
    order = [html.index(f'<span>{label}</span>') for label in labels]
    assert order == sorted(order)                                      # the order Record expense asks in
    for create_label in ("'Paid Through'", "'Client'", "'Invoice#'", '>Notes</label>'):
        assert create_label in form
    assert '<optgroup label="Cost of Goods Sold">' in html            # the Record expense account list, grouped
    assert '<option value="">Office / common costs</option>' in html and 'No project' not in html
    assert '<option value="">Select a supplier</option>' in html and '<option value="none">No supplier</option>' in html
    assert re.search(r'<select name="vendor_id" class="form-input" required>', html)
    assert re.search(r'<textarea name="note" class="form-input" rows="3" maxlength="400">Primer</textarea>', html)
    assert re.search(r'id="zx-note" name="note" rows="1" maxlength="400"', form)        # the same limit as Record expense
    assert got['changed'] == {'expense_id': 3, 'before_amount_paise': 12345, 'amount_paise': 12345, 'reason': 'Fictional',
                              'paid_through_id': 52, 'customer_id': 41, 'billable': True}
    assert got['payee'] == {'expense_id': 3, 'before_amount_paise': 12345, 'amount_paise': 12345, 'reason': 'Fictional',
                            'vendor_id': None, 'no_vendor_name': 'Fictional tea stall'}
    assert 'who was paid' in got['errors']['noPayee'].lower()
    assert 'only for No supplier' in got['errors']['payeeWithSupplier']
    assert 'Choose the client' in got['errors']['billableAlone']
    assert 'Choose a supplier' in got['errors']['noSupplier']
    assert 'Paid by a staff member' in got['claimHtml'] and 'name="paid_through_id" class="form-input" disabled' in got['claimHtml']
    assert 'paid_through_id' not in got['claimChange'] and got['claimChange']['note'] == 'Primer, two coats'


def _posted(admin, **changes):
    from tests.test_finance_expense import expense_data
    from tests.test_v098_universal_accounting import finance_setup, propose, save

    entity = finance_setup(admin)
    data = expense_data(admin, entity, **changes)
    return entity, save(admin, propose(admin, 'finance_expense', data)), data


def test_an_expense_correction_can_change_who_paid_and_the_customer(admin):
    from tests.test_v098_universal_accounting import propose, save

    entity, posted, data = _posted(admin, amount_paise=150_000, request_key='fictional-walk3-paid')
    sources = admin.get(f'/api/finance-ledger/paid-through/{entity}').json()
    bank = next((s['id'] for s in sources if s['id'] != data['paid_through_id'] and s['kind'] in ('bank', 'cash')), None)
    with SessionLocal() as db:
        from studioos.db import Party
        client = Party(kind='client', name='Fictional Walk Client')
        db.add(client)
        db.commit()
        client_id = client.id
    base = {'expense_id': posted['id'], 'before_amount_paise': 150_000, 'amount_paise': 150_000, 'reason': 'Fictional wrong account'}
    change = {**base, 'customer_id': client_id, 'billable': True}
    if bank is not None:
        change['paid_through_id'] = bank
    fixed = save(admin, propose(admin, 'finance_correct_expense', change))
    with SessionLocal() as db:
        after = db.get(FinanceExpense, fixed['id'])
        assert (after.customer_id, after.billable, after.amount_paise) == (client_id, True, 150_000)
        if bank is not None:
            assert after.paid_through_id == bank
    # Back to not billable: the customer may stay, the mark-up goes.
    again = save(admin, propose(admin, 'finance_correct_expense', {
        'expense_id': fixed['id'], 'before_amount_paise': 150_000, 'amount_paise': 150_000, 'reason': 'Fictional not billable',
        'billable': False}))
    with SessionLocal() as db:
        assert db.get(FinanceExpense, again['id']).billable is False


def test_an_expense_correction_can_switch_to_no_supplier_with_who_was_paid(admin):
    from tests.test_v098_universal_accounting import propose, save

    _, posted, _ = _posted(admin, amount_paise=25_000, request_key='fictional-walk3-payee')
    base = {'expense_id': posted['id'], 'before_amount_paise': 25_000, 'amount_paise': 25_000, 'reason': 'Fictional one-off'}
    missing = write(admin, 'post', '/api/universal/proposals',
                    {'kind': 'finance_correct_expense', 'data': {**base, 'vendor_id': None}, 'evidence': 'Fictional'})
    assert missing.status_code == 422 and 'who was paid' in missing.text.lower()
    fixed = save(admin, propose(admin, 'finance_correct_expense', {**base, 'vendor_id': None, 'no_vendor_name': 'Fictional tea stall'}))
    with SessionLocal() as db:
        after = db.get(FinanceExpense, fixed['id'])
        assert (after.vendor_id, after.no_vendor_name) == (None, 'Fictional tea stall')


def test_a_staff_claim_can_be_corrected_and_keeps_being_a_claim(admin):
    from tests.test_v098_universal_accounting import propose, save

    _, posted, _ = _posted(admin, personal_payment=True, paid_through_id=None, amount_paise=10_001,
                           request_key='fictional-walk3-claim')
    base = {'expense_id': posted['id'], 'before_amount_paise': 10_001, 'amount_paise': 10_001, 'reason': 'Fictional note fix'}
    fixed = save(admin, propose(admin, 'finance_correct_expense', {**base, 'note': 'Fictional site supplies, two boxes'}))
    with SessionLocal() as db:
        before, after = db.get(FinanceExpense, posted['id']), db.get(FinanceExpense, fixed['id'])
        assert after.note == 'Fictional site supplies, two boxes'
        assert after.paid_through_id == before.paid_through_id        # still owed to the same person
    moved = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_correct_expense', 'evidence': 'Fictional', 'data': {
        'expense_id': fixed['id'], 'before_amount_paise': 10_001, 'amount_paise': 10_001, 'reason': 'Fictional',
        'paid_through_id': posted.get('paid_through_id') or 1}})
    assert moved.status_code == 422 and 'staff claim' in moved.text


# ------------------------------------------------------------------ 3. a time entry's activity

TIME = r"""
state.tasks = [{id: 5, title: 'Fictional drawing', status: 'open'}];
replies['/api/time/entries'] = [{id: 30, user_id: 1, task_id: 5, work_date: '2026-10-01', minutes: 90, status: 'draft', note: 'Fictional'}];
replies['/api/time/calendar'] = {holidays: [], leave: []};
replies['/api/time/propose'] = {ticket_id: 70};
"""


@needs_node
def test_a_typed_activity_with_a_task_still_chosen_is_not_dropped():
    got = run(['timework.js'], TIME + r"""
(async () => {
  await settle(twMyPanels);
  await GK_SCREENS._any.click.edit({dataset: {id: '30'}});
  await settle(twMyPanels);
  let both = '';
  try { await GK_SCREENS._any.submit.editTime({dataset: {id: '30'}, values: {task_id: '5', activity: 'Fictional measuring', work_date: '2026-10-01', hours: '1.5', note: 'Fictional'}}); }
  catch (e) { both = e.message; }
  console.log(JSON.stringify({both, sent: calls.filter(c => c[0] === '/api/time/propose').length}));
})();
""")
    assert 'Choose one' in got['both'] and got['sent'] == 0


# ------------------------------------------------------------------ 4. accounts, people, the item list, quotes

@needs_node
def test_an_account_with_entries_keeps_its_type_on_the_change_form():
    got = _node(r"""
const fs = require('node:fs'); const vm = require('node:vm');
const ctx = vm.createContext({esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')});
vm.runInContext(fs.readFileSync('studioos/static/account_fields.js', 'utf8'), ctx);
const types = [{key: 'expense', label: 'Expense', nature: 'expense'}, {key: 'cost_of_goods_sold', label: 'Cost of Goods Sold', nature: 'expense'}];
ctx.types = types;
const used = {id: 7, name: 'Fictional Bank Charges', account_type: 'expense', nature: 'expense', debit_paise: 125000, credit_paise: 0};
const fresh = {...used, id: 8, debit_paise: 0};
ctx.used = used; ctx.fresh = fresh;
console.log(JSON.stringify({
  usedHtml: vm.runInContext('accountEditFieldsHtml(used, {types})', ctx),
  freshHtml: vm.runInContext('accountEditFieldsHtml(fresh, {types})', ctx),
  usedChange: vm.runInContext("accountEditChanges(used, {name: 'Fictional Bank Charges', account_type: 'cost_of_goods_sold'})", ctx),
  freshChange: vm.runInContext("accountEditChanges(fresh, {name: 'Fictional Bank Charges', account_type: 'cost_of_goods_sold'})", ctx)}));
""")
    assert '<select name="account_type" class="form-input" required disabled>' in got['usedHtml']
    assert 'has entries, so its type stays' in got['usedHtml']
    assert '<select name="account_type" class="form-input" required>' in got['freshHtml']
    assert got['usedChange'] == {} and got['freshChange'] == {'account_type': 'cost_of_goods_sold'}


@needs_node
def test_a_job_change_checks_working_minutes_and_the_date_before_drafting():
    people = (STATIC / 'people.js').read_text(encoding='utf-8')
    job = people[people.index('function peJobForm'):people.index('function peDetailsForm')]
    assert "'daily_hours', 'inputmode=\"decimal\"" in job              # typed as hours, 9 or 8.5, and kept as minutes
    got = _node(r"""
const fs = require('node:fs'); const vm = require('node:vm');
const src = fs.readFileSync('studioos/static/people.js', 'utf8');
const pick = name => src.slice(src.indexOf(`function ${name}(`), src.indexOf('\n}\n', src.indexOf(`function ${name}(`)) + 3);
const ctx = vm.createContext({}); vm.runInContext(pick('peNumberOrNull') + pick('peDailyMinutes'), ctx);
const out = {};
for (const raw of ['0.5', '25', '480', 'nine', '8', '8.5', '8:30', '']) {
  try { out[raw] = vm.runInContext(`peDailyMinutes(${JSON.stringify(raw)})`, ctx); } catch (e) { out[raw] = e.message; }
}
console.log(JSON.stringify(out));
""")
    for bad in ('0.5', '25', '480', 'nine'):
        assert 'from 1 to 24' in got[bad], bad
    assert got['8'] == 480 and got['8.5'] == got['8:30'] == 510 and got[''] is None
    handler = people[people.index('    job: async form => {'):people.index("await pePropose('person_job_change'")]
    assert 'A job change on that date already exists' in handler


def test_the_item_list_change_button_says_it_sends_for_approval():
    more = (STATIC / 'books_more.js').read_text(encoding='utf-8')
    panel = more[more.index('function bmItemsPanel'):more.index('async function bmItemDraft')]
    assert '>Send change for approval</button>' in panel and '>Draft change</button>' not in panel


def test_a_quote_line_with_a_discount_shows_the_rate_it_saves():
    sales = (STATIC / 'sales.js').read_text(encoding='utf-8')
    preview = sales[sales.index('function salesPreview'):sales.index("if (['quote', 'revise', 'invoice'].includes(type)) {\n      const site")]
    assert 'Rate after discount' in preview and '(rounded)' in preview


# ------------------------------------------------------------------ 3. found by the fourth walk (run 9)

@needs_node
def test_an_account_code_the_server_would_refuse_is_named_before_sending():
    got = _node(r"""
const fs = require('node:fs'); const vm = require('node:vm');
const ctx = vm.createContext({esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')});
vm.runInContext(fs.readFileSync('studioos/static/account_fields.js', 'utf8'), ctx);
ctx.acct = {id: 9, name: 'Fictional Bank Charges', account_type: 'expense', code: 'BANK_CHARGES', display_code: 'BANK_CHARGES'};
let spaced = '';
try { vm.runInContext("accountEditChanges(acct, {display_code: 'BANK_CHARGES W'})", ctx); } catch (e) { spaced = e.message; }
console.log(JSON.stringify({
  spaced,
  dotted: vm.runInContext("accountEditChanges(acct, {display_code: 'BANK.CHG-2'})", ctx),
  newSpaced: vm.runInContext("accountCodeProblem('LIGHT FIT', 'new')", ctx),
  newDotted: vm.runInContext("accountCodeProblem('LIGHT.FIT', 'new')", ctx),
  newOk: vm.runInContext("accountCodeProblem('LIGHT_FIT', 'new')", ctx),
  empty: vm.runInContext("accountCodeProblem('', 'new')", ctx),
  createHtml: vm.runInContext('accountCreateFieldsHtml({types: []})', ctx),
  editHtml: vm.runInContext('accountEditFieldsHtml(acct, {types: []})', ctx)}));
""")
    assert 'no spaces' in got['spaced']                       # the walk's 'BANK_CHARGES W' reached the server and failed
    assert got['dotted'] == {'display_code': 'BANK.CHG-2'}
    assert 'no spaces' in got['newSpaced'] and got['newDotted'] and got['newOk'] == '' and got['empty'] == ''
    assert 'name="code" class="form-input" maxlength="30" pattern=' in got['createHtml']
    assert 'name="display_code" class="form-input" maxlength="30" pattern=' in got['editHtml']
    for name in ('chart.js', 'sense_ux.js'):                   # both New account forms check before sending
        assert "accountCodeProblem(" in (STATIC / name).read_text(encoding='utf-8'), name


@needs_node
def test_the_expense_change_form_has_a_billable_tick_box_like_record_expense():
    got = _node(EXPENSE)
    assert '<input type="checkbox" name="billable" value="true">' in got['html']
    assert 'name="billable" class="form-input"' not in got['html']   # no longer a Yes/No list
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    submit = books[books.index("closest?.('#bkExpenseEditForm')"):]
    assert "el.type === 'checkbox' ? (el.checked ? el.value : '')" in submit[:800]
