"""Walk round 2: a change form offers every field its create form asked for, and each change is kept. The older Work
screen (milestones, drawings, RFIs, BOQ), time entries, the item list, supplier and client GSTIN, the project's
new-client choice and recorded expenses. Fictional data only."""
from __future__ import annotations

import json
import re
import subprocess

from studioos.db import FinanceItem, SessionLocal
from tests.conftest import write
from tests.gk_harness import STATIC, needs_node, run
from tests.test_v018_time_app import propose as time_propose, save as time_save, staff, workday
from tests.test_work_management import _make_project


def _node(program: str):
    out = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30,
                         cwd=str(STATIC.parents[1]))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ------------------------------------------------------------------ 1. the older Work screen, server side

def test_a_milestone_change_keeps_its_title_phase_and_dates(admin):
    pid = _make_project('Fictional Walk Milestone Project')
    ms = write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Fictional concept', 'phase': 'Concept',
                                                            'start_date': '2026-12-01', 'target_date': '2026-12-20'})
    mid = ms.json()['milestone']['id']
    r = write(admin, 'patch', f'/api/work-mgmt/milestones/{mid}', {'title': 'Fictional design sign-off', 'phase': 'design',
                                                                   'start_date': '2026-12-05', 'progress_pct': 30})
    assert r.status_code == 200, r.text
    got = next(m for m in admin.get(f'/api/work-mgmt/milestones?project_id={pid}').json()['milestones'] if m['id'] == mid)
    assert (got['title'], got['phase'], got['start_date'], got['target_date'], got['progress_pct']) == \
        ('Fictional design sign-off', 'Design', '2026-12-05', '2026-12-20', 30)
    assert write(admin, 'patch', f'/api/work-mgmt/milestones/{mid}', {'title': '   '}).status_code == 422
    assert write(admin, 'patch', f'/api/work-mgmt/milestones/{mid}', {'phase': 'Fictional phase'}).status_code == 422
    # A new start after the kept target is refused, like on create.
    late = write(admin, 'patch', f'/api/work-mgmt/milestones/{mid}', {'start_date': '2026-12-25'})
    assert late.status_code == 422


def test_a_drawing_rfi_and_boq_change_keep_every_field(admin):
    pid = _make_project('Fictional Walk Register Project')
    drw = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'A-201', 'title': 'Fictional plan',
                                                           'discipline': 'Architecture', 'revision': 'R0'}).json()['drawing']
    r = write(admin, 'patch', f"/api/work-mgmt/drawings/{drw['id']}", {'drawing_no': 'A-202', 'title': 'Fictional first floor',
                                                                     'discipline': 'Interior', 'revision': 'R1', 'notes': 'Fictional'})
    assert r.status_code == 200, r.text
    got = next(d for d in admin.get(f'/api/work-mgmt/drawings?project_id={pid}').json()['drawings'] if d['id'] == drw['id'])
    assert (got['drawing_no'], got['title'], got['discipline'], got['revision']) == ('A-202', 'Fictional first floor', 'Interior', 'R1')
    assert write(admin, 'patch', f"/api/work-mgmt/drawings/{drw['id']}", {'discipline': 'Fictional'}).status_code == 422

    rfi = write(admin, 'post', '/api/work-mgmt/rfis', {'project_id': pid, 'rfi_no': 'RFI-9', 'kind': 'rfi',
                                                       'title': 'Fictional lintel'}).json()['rfi']
    r = write(admin, 'patch', f"/api/work-mgmt/rfis/{rfi['id']}", {'rfi_no': 'SUB-9', 'kind': 'submittal',
                                                                 'title': 'Fictional tile sample', 'due_date': '2026-12-30'})
    assert r.status_code == 200, r.text
    got = next(x for x in admin.get(f'/api/work-mgmt/rfis?project_id={pid}').json()['rfis'] if x['id'] == rfi['id'])
    assert (got['rfi_no'], got['kind'], got['title'], got['due_date']) == ('SUB-9', 'submittal', 'Fictional tile sample', '2026-12-30')
    assert write(admin, 'patch', f"/api/work-mgmt/rfis/{rfi['id']}", {'kind': 'fictional'}).status_code == 422

    boq = write(admin, 'post', '/api/work-mgmt/boq', {'project_id': pid, 'item_code': 'FLR-9', 'description': 'Fictional marble',
                                                      'unit': 'sqft', 'planned_qty': 100, 'completed_qty': 10,
                                                      'rate_paise': 45000}).json()['boq_item']
    r = write(admin, 'patch', f"/api/work-mgmt/boq/{boq['id']}", {'item_code': 'FLR-10', 'description': 'Fictional granite',
                                                                'unit': 'sqm', 'planned_qty': 120, 'rate_paise': 50000})
    assert r.status_code == 200, r.text
    got = next(x for x in admin.get(f'/api/work-mgmt/boq?project_id={pid}').json()['boq'] if x['id'] == boq['id'])
    assert (got['item_code'], got['description'], got['unit'], got['planned_qty'], got['completed_qty'], got['rate_paise']) == \
        ('FLR-10', 'Fictional granite', 'sqm', 120, 10, 50000)
    assert write(admin, 'patch', f"/api/work-mgmt/boq/{boq['id']}", {'unit': 'fictional'}).status_code == 422
    assert write(admin, 'patch', f"/api/work-mgmt/boq/{boq['id']}", {'completed_qty': 5}).status_code == 200   # progress alone still works


# ------------------------------------------------------------------ 2. the older Work screen, change panels

def _wm_section(source, start, end):
    return source[source.index(start):source.index(end, source.index(start))]


@needs_node
def test_work_change_panels_use_the_add_form_labels_and_send_only_changes():
    js = (STATIC / 'work_mgmt.js').read_text(encoding='utf-8')
    got = _node(r"""
const fs = require('node:fs'); const vm = require('node:vm');
const noop = () => {};
const ctx = vm.createContext({console, state: {wm: {}, user: {role: 'admin'}}, render: noop, api: async () => ({}), notify: noop,
  window: {addEventListener: noop}, document: {addEventListener: noop, getElementById: () => null, querySelector: () => null},
  esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')});
vm.runInContext(fs.readFileSync('studioos/static/work_mgmt.js', 'utf8'), ctx);
const specs = vm.runInContext('WM_EDIT', ctx);
const labels = Object.fromEntries(Object.entries(specs).map(([k, s]) => [k, s.fields.map(f => f[1])]));
const boq = vm.runInContext(`wmEditChanges('boq', {id: 4, item_code: 'A', description: 'Fictional', unit: 'sqft', planned_qty: 10, rate_paise: 1000},
  {item_code: 'A', description: 'Fictional', unit: 'sqm', planned_qty: '10', rate_rupees: '12.50'})`, ctx);
let nothing = '';
try { vm.runInContext(`wmEditChanges('rfis', {id: 1, rfi_no: 'R', kind: 'rfi', title: 'T', due_date: '', response: ''},
  {rfi_no: 'R', kind: 'rfi', title: 'T', due_date: '', response: ''})`, ctx); } catch (e) { nothing = e.message; }
console.log(JSON.stringify({labels, boq, nothing}));
""")
    for kind, wanted in {'milestones': ['Milestone', 'Phase', 'Start date', 'Target date'],
                         'drawings': ['Drawing no.', 'Title', 'Discipline', 'Revision'],
                         'rfis': ['Ref no.', 'Type', 'Subject', 'Due date'],
                         'boq': ['Code', 'Description', 'Unit', 'Planned qty', 'Rate (₹)']}.items():
        for label in wanted:
            assert label in got['labels'][kind], (kind, label)
            assert f"'{label}'" in js or f'"{label}"' in js or f'>{label}<' in js
    assert got['boq'] == {'unit': 'sqm', 'rate_paise': 1250}
    assert 'Nothing is changed yet' in got['nothing']
    assert js.count('data-wm-edit="') >= 1 or 'data-wm-edit=' in js


# ------------------------------------------------------------------ 3. a time entry's task or activity

def test_a_time_entry_can_move_to_another_task_or_general_activity(admin):
    site, _ = staff(admin, 'fictional.walk2.site', 'site_engineer')
    try:
        time_save(admin, site, 'time_log', {'activity': 'Fictional site visit', 'work_date': workday(), 'minutes': 60})
        eid = site.get('/api/time/entries').json()[0]['id']
        time_save(admin, site, 'time_edit', {'entry_id': eid, 'activity': 'Fictional measuring'})
        row = next(e for e in site.get('/api/time/entries').json() if e['id'] == eid)
        assert (row['activity'], row['task_id'], row['minutes']) == ('Fictional measuring', None, 60)
        short = time_propose(site, 'time_edit', {'entry_id': eid, 'activity': 'x'})
        assert short.status_code == 400
    finally:
        site.close()


TIME = r"""
state.tasks = [{id: 5, title: 'Fictional drawing', status: 'open'}, {id: 6, title: 'Fictional estimate', status: 'open'}];
replies['/api/time/entries'] = [{id: 30, user_id: 1, task_id: 5, work_date: '2026-10-01', minutes: 90, status: 'draft', note: 'Fictional'}];
replies['/api/time/calendar'] = {holidays: [], leave: []};
replies['/api/time/propose'] = {ticket_id: 70};
const sent = () => calls.filter(c => c[0] === '/api/time/propose').map(c => c[2]);
"""


@needs_node
def test_the_time_change_form_offers_the_task_and_activity_and_saves():
    got = run(['timework.js'], TIME + r"""
(async () => {
  await settle(twMyPanels);
  await GK_SCREENS._any.click.edit({dataset: {id: '30'}});
  const page = await settle(twMyPanels);
  await GK_SCREENS._any.submit.editTime({dataset: {id: '30'}, values: {task_id: '6', activity: '', work_date: '2026-10-01', hours: '1.5', note: 'Fictional'}});
  let both = '';
  try { await GK_SCREENS._any.submit.editTime({dataset: {id: '30'}, values: {task_id: '', activity: '', work_date: '2026-10-01', hours: '1.5', note: 'Fictional'}}); }
  catch (e) { both = e.message; }
  console.log(JSON.stringify({page, sent: sent(), both}));
})();
""")
    edit = got['page'][got['page'].index('Change this entry'):]
    assert 'General activity (if no task)' in edit and 'name="task_id"' in edit
    assert re.search(r'<option value="5"[^>]*selected', edit)
    assert 'Save change' in edit and 'Draft change' not in edit
    assert got['sent'] == [{'kind': 'time_edit', 'data': {'entry_id': 30, 'task_id': 6}}]
    assert 'Choose one' in got['both']


# ------------------------------------------------------------------ 4. renaming an item

def test_an_item_can_be_renamed_and_keeps_its_history(admin):
    from tests.test_item_list import _item, _propose_item
    from tests.test_books_projects_one_truth import ok

    item = _item(admin, 'Fictional 12mm ply', 'sheets')
    r = _propose_item(admin, {'item_id': item['id'], 'name': 'Fictional 12mm BWP plywood', 'unit': 'sheets'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    names = [i['name'] for i in admin.get('/api/books/items').json()['items']]
    assert 'Fictional 12mm BWP plywood' in names and 'Fictional 12mm ply' not in names
    with SessionLocal() as db:
        keys = {row.item_key for row in db.query(FinanceItem).filter(FinanceItem.name.like('Fictional 12mm%'))}
    assert len(keys) == 1                                   # one item, two names
    again = _propose_item(admin, {'name': 'fictional 12mm-BWP plywood', 'unit': 'sheets'})
    assert again.status_code in (400, 422) and 'already on the item list' in again.text
    fresh = _item(admin, 'Fictional 12mm ply', 'nos')     # the old name is free again, as a new item
    assert fresh['id'] != item['id']


# ------------------------------------------------------------------ 5. contacts and projects

@needs_node
def test_registered_gst_needs_a_gstin_on_create_and_on_change():
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    sense = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
    got = _node(r"""
const fs = require('node:fs'); const vm = require('node:vm');
const src = fs.readFileSync('studioos/static/books.js', 'utf8');
const fn = src.slice(src.indexOf('function partyGstinMissing'), src.indexOf('\n}\n', src.indexOf('function partyGstinMissing')) + 3);
const ctx = vm.createContext({}); vm.runInContext(fn, ctx);
console.log(JSON.stringify({
  missing: vm.runInContext("partyGstinMissing({gst_treatment: 'registered_regular', gstin: ' '})", ctx),
  given: vm.runInContext("partyGstinMissing({gst_treatment: 'registered_regular', gstin: '29ABCDE1234F1ZW'})", ctx),
  unreg: vm.runInContext("partyGstinMissing({gst_treatment: 'unregistered', gstin: ''})", ctx)}));
""")
    assert 'GSTIN is mandatory' in got['missing'] and got['given'] == '' and got['unreg'] == ''
    assert "'GSTIN (if registered)'" not in books
    for form in ('#bkPartyEditForm', '#bkVendorForm'):
        start = books.index(f"closest('{form}')")
        assert 'partyGstinMissing' in books[start:start + 600], form
    start = sense.index("closest('#senseClientForm')")
    assert 'partyGstinMissing' in sense[start:start + 600]


def test_the_project_panel_names_the_new_client_choice_as_every_picker_does():
    panel = (STATIC / 'projectpanel.js').read_text(encoding='utf-8')
    quick = (STATIC / 'quickadd.js').read_text(encoding='utf-8')
    assert '+ Add new ${QA_LABELS[kind]}…' in quick
    assert "client: ['client_id'" in quick and 'name="client_id"' in panel   # the shared picker adds the choice
    assert 'Add new client' not in panel and '>+ New client</option>' not in panel


# ------------------------------------------------------------------ 6. recorded expenses

EXPENSE = r"""
const fs = require('node:fs'); const vm = require('node:vm');
const src = fs.readFileSync('studioos/static/books.js', 'utf8');
const pick = name => src.slice(src.indexOf(`function ${name}(`), src.indexOf('\n}\n', src.indexOf(`function ${name}(`)) + 3);
const ctx = vm.createContext({esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'),
  accountLabel: a => [a.code, a.name].filter(Boolean).join(' '), bkDay: d => d, bkRs: n => 'Rs ' + n, bkCleanAmount: s => String(s).replace(/,/g, '').trim(), BK_WRITE_ROLES: ['admin'],
  state: {user: {role: 'admin'}, bk: {expenseEditId: 3, billOpts: {
    projects: [{id: 31, name: 'Fictional Villa', company_id: 1}, {id: 32, name: 'Fictional Flat', company_id: 1}, {id: 33, name: 'Other company', company_id: 2}]},
    // Round 3: the account and supplier lists are Record expense's own, for the expense's company.
    expenseOpts: {1: {recipes: [{key: 'expense', parties: [{id: 11, name: 'Fictional Paints'}, {id: 12, name: 'Fictional Tiles'}],
      items: [{id: 21, code: '5100', name: 'Fictional Materials'}, {id: 22, code: '5200', name: 'Fictional Travel'}],
      customers: [], paid_through: [{id: 51, name: '1001 Cash'}]}]},
                  2: {recipes: [{key: 'expense', parties: [], items: [{id: 23, code: '5100', name: 'Other company'}], customers: [], paid_through: []}]}}}}});
for (const f of ['bkParsePaise', 'bkExpenseEditOpts', 'bkExpenseTaxField', 'bkExpenseEditHtml', 'bkExpenseEditChanges', 'bkExpensesHtml']) vm.runInContext(pick(f), ctx);
const row = {id: 3, entity_id: 1, date: '2026-11-30', vendor: 'Fictional Paints', vendor_id: 11, note: 'Primer', project: 'Fictional Villa',
  project_id: 31, expense_account_id: 21, paid_through: '1001 Cash', paid_through_id: 51, amount_paise: 12345, reference_number: 'INV-1', can_reverse: true};
ctx.row = row;
const html = vm.runInContext('bkExpensesHtml({expenses: [row]})', ctx);
const changed = vm.runInContext(`bkExpenseEditChanges(row, {date: '2026-11-29', vendor_id: '12', expense_account_id: '22', amount: '123.45',
  project_id: '', reference_number: 'INV-2', note: 'Primer', reason: 'Fictional wrong supplier'})`, ctx);
let nothing = '';
try { vm.runInContext(`bkExpenseEditChanges(row, {date: '2026-11-30', vendor_id: '11', expense_account_id: '21', amount: '123.45',
  project_id: '31', reference_number: 'INV-1', note: 'Primer', reason: 'Fictional'})`, ctx); } catch (e) { nothing = e.message; }
console.log(JSON.stringify({html, changed, nothing}));
"""


@needs_node
def test_the_expense_change_form_has_the_new_expense_fields_and_sends_only_changes():
    got = _node(EXPENSE)
    html = got['html']
    for label in ('Date *', 'Supplier *', 'Expense Account *', 'Amount *', 'Project', 'Invoice#', 'Notes', 'Why *'):
        assert f'<span>{label}</span>' in html, label
    assert 'Other company' not in html                       # accounts of the expense's own company only
    assert re.search(r'<option value="11" selected>Fictional Paints', html)
    assert 'name="amount" class="form-input" required inputmode="decimal" value="123.45"' in html
    assert 'data-bk-expense-action="edit"' in html and 'data-bk-expense-action="amount"' not in html
    assert got['changed'] == {'expense_id': 3, 'before_amount_paise': 12345, 'amount_paise': 12345, 'reason': 'Fictional wrong supplier',
                              'date': '2026-11-29', 'vendor_id': 12, 'expense_account_id': 22, 'project_id': None,
                              'reference_number': 'INV-2'}
    assert 'Nothing is changed yet' in got['nothing']


def test_an_expense_correction_can_change_its_date_and_reference(admin):
    from studioos.db import FinanceExpense
    from tests.test_v080_chat_app import expense as books_expense
    from tests.test_v098_universal_accounting import propose, save

    posted = save(admin, books_expense(admin, 'Fictional Walk Villa'))
    base = {'expense_id': posted['id'], 'before_amount_paise': 320000, 'amount_paise': 320000, 'reason': 'Fictional wrong date'}
    same = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_correct_expense', 'data': base, 'evidence': 'Fictional'})
    assert same.status_code == 422 and 'Change the amount, date' in same.text
    with SessionLocal() as db:
        before = db.get(FinanceExpense, posted['id'])
        day = before.date
    new_day = workday(2) if workday(2) != day else workday(3)
    fixed = save(admin, propose(admin, 'finance_correct_expense', {**base, 'date': new_day, 'reference_number': 'FIC-INV-2'}))
    with SessionLocal() as db:
        after = db.get(FinanceExpense, fixed['id'])
        assert (after.date, after.reference_number, after.amount_paise) == (new_day, 'FIC-INV-2', 320000)
        assert after.vendor_id == db.get(FinanceExpense, posted['id']).vendor_id
