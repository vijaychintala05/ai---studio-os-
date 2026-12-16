"""Walk round 1, money and people: changing a record offers what making it offered, with the same labels, kinds and
limits, filled in with what the record holds now. Accounts, quotes and invoices, people, time entries and the item list.
Fictional data only."""
from __future__ import annotations

import json
import re
import subprocess

from studioos.books_routes import OpenAccountIn, UpdateAccountIn
from studioos.chart_rules import ACCOUNT_TYPES
from studioos.db import Party, SessionLocal
from tests.conftest import write
from tests.gk_harness import STATIC, needs_node, run
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v018_time_app import log, propose as time_propose, save as time_save, staff, workday
from tests.test_zoho_bookkeeping import _setup_with_chart

PASSWORD = 'Fixture-Strong-Moss7!Keystone'


def _node(program: str):
    out = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30,
                         cwd=str(STATIC.parents[1]))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _approve(admin, response):
    assert response.status_code == 200, response.text
    saved = write(admin, 'post', f"/api/tickets/{response.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'Fictional'})
    assert saved.status_code == 200, saved.text
    return saved.json()


# ------------------------------------------------------------------ 1. one account form, two places

ACCOUNT_FORMS = r"""
const fs = require('node:fs'); const vm = require('node:vm');
const noop = () => {};
const ctx = vm.createContext({console, state: {bk: {}}, render: noop, refresh: noop, window: {addEventListener: noop},
  document: {addEventListener: noop, getElementById: () => null, querySelector: () => null},
  esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'),
  formRequestKey: () => 'k', accountName: a => a.name});
require('./tests/format_loader.cjs')(ctx);
for (const f of ['account_fields.js', 'chart.js', 'sense_ux.js']) vm.runInContext(fs.readFileSync('studioos/static/' + f, 'utf8'), ctx);
const types = [{key: 'expense', nature: 'expense', label: 'Fictional Expense'}, {key: 'bank', nature: 'asset', label: 'Fictional Bank'}];
const fields = html => Array.from(html.matchAll(/<(input|select)[^>]*name="([^"]+)"[^>]*>/g), m => [m[2], (m[0].match(/maxlength="(\d+)"/) || [])[1] || null])
  .filter(([n]) => n !== 'entity_id');
const quick = ctx.senseAccountFormHtml({companies: [{id: 1, name: 'Fictional Studio'}], accounts: [], account_types: types});
const chart = ctx.coaNewAccountForm({account_types: types, accounts: []});
console.log(JSON.stringify({quick: fields(quick), chart: fields(chart), limits: vm.runInContext('ACCOUNT_LIMITS', ctx),
  quickTypes: quick.includes('Fictional Bank'), chartTypes: chart.includes('Fictional Bank')}));
"""


@needs_node
def test_both_new_account_forms_have_the_same_fields_limits_and_types():
    got = _node(ACCOUNT_FORMS)
    assert got['quick'] == got['chart']
    names = dict(got['quick'])
    assert set(names) == {'name', 'account_type', 'parent_id', 'code', 'masked_identifier', 'description', 'is_group'}
    # The limits are the server's: the forms cannot ask for more, or less, than it keeps.
    create, update = OpenAccountIn.model_fields, UpdateAccountIn.model_fields

    def most(field):
        return next(m.max_length for m in field.metadata if hasattr(m, 'max_length'))
    assert got['limits'] == {'name': most(create['name']), 'code': most(create['code']),
                             'masked_identifier': most(create['masked_identifier']), 'description': most(create['description'])}
    assert most(update['name']) == got['limits']['name'] and most(update['display_code']) == got['limits']['code']
    assert names['name'] == str(got['limits']['name']) and names['code'] == str(got['limits']['code'])
    assert names['masked_identifier'] == str(got['limits']['masked_identifier'])
    assert got['quickTypes'] and got['chartTypes']   # both read the types the server sends
    assert 'SENSE_ACCOUNT_TYPES' not in (STATIC / 'sense_ux.js').read_text(encoding='utf-8')


def test_new_account_menu_gets_the_account_types_from_the_server(admin):
    entity, _, _ = _setup_with_chart(admin)
    options = admin.get('/api/books/journal-options').json()
    chart = admin.get(f'/api/finance-ledger/chart/{entity}').json()
    assert options['account_types'] == chart['account_types']
    assert [t['key'] for t in options['account_types']] == list(ACCOUNT_TYPES)


# ------------------------------------------------------------------ 2. changing an account

CHART = r"""
state.coa = {entity: {id: 2}, chart: {
  account_types: [{key: 'expense', nature: 'expense', label: 'Expense'}, {key: 'other_expense', nature: 'expense', label: 'Other Expense'},
                  {key: 'cash', nature: 'asset', label: 'Cash'}],
  accounts: [
    {id: 5, code: '6100', display_code: null, name: 'Fictional costs', parent: null, is_group: true, nature: 'expense', account_type: 'expense',
     description: 'Fictional site costs', active: true, locked: false, account_type_label: 'Expense'},
    {id: 6, code: '6110', display_code: null, name: 'Fictional tiles', parent: 5, is_group: false, nature: 'expense', account_type: 'expense',
     description: 'Fictional floor tiles', active: true, locked: false, account_type_label: 'Expense'},
    {id: 7, code: 'CASH', display_code: null, name: 'Fictional cash in hand', parent: null, is_group: false, nature: 'asset', account_type: 'cash',
     description: '', active: true, locked: true, account_type_label: 'Cash'}]}};
replies['/api/books/accounts/update'] = {ticket_id: 3};
const sent = () => calls.filter(c => c[0] === '/api/books/accounts/update').map(c => { const b = {...c[2]}; delete b.request_key; return b; });
"""


@needs_node
def test_account_change_has_the_create_fields_filled_in_and_sends_only_changes():
    got = run(['account_fields.js', 'accountedit.js'], CHART + r"""
(async () => {
  const page = aePanel();
  const locked = aeFieldsFor(state.coa.chart.accounts[2]);
  const submit = GK_SCREENS._any.submit.account;
  // Renamed and the description emptied: both are sent, the empty description clears it.
  await submit({values: {account_id: '6', name: 'Fictional wall tiles', display_code: '6110', account_type: 'expense', parent_id: '5',
                         description: '', is_active: 'true', why: 'Fictional tidy'}});
  // Nothing changed: refused before anything is sent.
  let nothing = '';
  try { await submit({values: {account_id: '6', name: 'Fictional tiles', display_code: '6110', account_type: 'expense', parent_id: '5',
                               description: 'Fictional floor tiles', is_active: 'true', why: 'x'}}); } catch (e) { nothing = e.message; }
  // A system account: its type and place are not sent even if a value comes back.
  await submit({values: {account_id: '7', name: 'Fictional petty cash', account_type: 'other_expense', parent_id: '5', is_active: 'false', why: 'Fictional'}});
  console.log(JSON.stringify({page, locked, sent: sent(), nothing}));
})();
""")
    page = got['page']
    for prefilled in ('value="Fictional costs"', 'value="Fictional site costs"', 'value="6100"', 'name="account_type"', 'name="parent_id"'):
        assert prefilled in page, prefilled
    assert 'leave empty to keep' not in page
    assert 'maxlength="180"' in page and 'maxlength="30"' in page and 'maxlength="300"' in page
    assert 'Cash (asset)' not in page   # only types of the account's own nature are offered
    assert 'disabled' in got['locked'] and 'system account' in got['locked']
    assert got['sent'][0] == {'entity_id': 2, 'account_id': 6, 'name': 'Fictional wall tiles', 'description': '', 'why': 'Fictional tidy'}
    assert 'Nothing is changed' in got['nothing'] and len(got['sent']) == 2
    assert got['sent'][1] == {'entity_id': 2, 'account_id': 7, 'name': 'Fictional petty cash', 'why': 'Fictional'}


def test_an_account_description_can_be_cleared_through_approval(admin):
    entity, _, _ = _setup_with_chart(admin)
    chart = admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']
    account = next(a for a in chart if not a['is_group'] and not a['locked'] and a['nature'] == 'expense')
    body = {'entity_id': entity, 'account_id': account['id'], 'why': 'Fictional'}
    _approve(admin, write(admin, 'post', '/api/books/accounts/update', {**body, 'description': 'Fictional note'}))
    _approve(admin, write(admin, 'post', '/api/books/accounts/update', {**body, 'description': ''}))
    after = next(a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts'] if a['id'] == account['id'])
    assert after['description'] == ''


# ------------------------------------------------------------------ 3 and 4. quotes and invoices

SALES = r"""
const fs = require('node:fs'); const vm = require('node:vm');
const ctx = vm.createContext({render() {}, refresh() {}, switchView() {}, document: {addEventListener() {}}, state: {},
  esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'), pill: l => l,
  bkWaitingProjects: () => '', gstRatesBps: () => [0, 500, 1800]});
require('./tests/format_loader.cjs')(ctx);
vm.runInContext(fs.readFileSync('studioos/static/sales.js', 'utf8'), ctx);
const book = (companyState, clientState) => ({companyId: 1, clientId: null, tab: 'quotes',
  options: {today: '2026-06-15', companies: [{id: 1, name: 'Fictional Studio', state_code: companyState, accounts: {}, income_accounts: [], deposit_accounts: []}],
    clients: [{id: 4, name: 'Fictional Client', state_code: clientState}], projects: [{id: 9, name: 'Fictional Villa', company_id: 1, client_id: 4}]},
  quotes: [{id: 3, quote_number: 'FQ-1', version: 1, client_id: 4, project_id: 9, quote_date: '2026-05-02', valid_until: '2026-06-01',
            lines: [{description: 'Fictional design', quantity: 1, rate_paise: 100000, tax_rate_bps: 1800}]}],
  invoices: [], summary: {}, form: null});
const draw = (b, form) => { b.form = form; return ctx.salesForm(b); };
const select = (html, name) => html.match(new RegExp(`<select[^>]*name="${name}"[^>]*>`))[0];
const chosen = (html, name) => { const from = html.slice(html.indexOf(`name="${name}"`)); const box = from.slice(0, from.indexOf('</select>'));
  return (box.match(/<option value="([^"]*)" selected>/) || [])[1] ?? null; };
const revise = draw(book('29', '29'), {type: 'revise', id: 3, key: 'k'});
const unknown = draw(book('', ''), {type: 'invoice', id: null, key: 'k2'});
const known = draw(book('29', ''), {type: 'invoice', id: null, key: 'k3'});
console.log(JSON.stringify({
  reviseDate: revise.match(/name="date" type="date" value="([^"]*)"/)[1],
  reviseClient: select(revise, 'client_id'), reviseProject: select(revise, 'project_id'), reviseProjectChosen: chosen(revise, 'project_id'),
  unknownState: chosen(unknown, 'site_state'), unknownSelect: select(unknown, 'site_state'), knownState: chosen(known, 'site_state')}));
"""


@needs_node
def test_revising_a_quote_starts_on_its_date_with_client_and_project_kept():
    got = _node(SALES)
    assert got['reviseDate'] == '2026-05-02'
    assert 'disabled' in got['reviseClient'] and 'disabled' in got['reviseProject']
    assert got['reviseProjectChosen'] == '9'
    js = (STATIC / 'sales.js').read_text(encoding='utf-8')
    start = js.index('function salesDraft')
    assert "if (type === 'revise')" in js[start:js.index("if (type === 'quote' || type === 'revise')", start)]


@needs_node
def test_a_new_invoice_asks_for_the_site_state_when_none_is_known():
    got = _node(SALES)
    assert got['unknownState'] == ''              # "Choose a state", not the first state in the list
    assert 'required' in got['unknownSelect']
    assert got['knownState'] == '29'              # the firm's own state still starts chosen when it is known


def test_a_quote_revision_cannot_drop_its_project(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        client = Party(kind='client', name='Fictional Revision Client', phone='9876500011')
        db.add(client)
        db.commit()
        client_id = client.id
    base = {'entity_id': entity_id, 'client_id': client_id, 'project_id': proj_id, 'quote_number': 'FQ-REV-1',
            'quote_date': '2026-11-10', 'valid_until': '2026-12-10', 'note': 'Fictional',
            'lines': [{'description': 'Fictional design', 'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}
    _approve(admin, write(admin, 'post', '/api/sales/quotes', base))
    dropped = write(admin, 'post', '/api/sales/quotes', {**base, 'project_id': None})
    assert dropped.status_code == 422 and 'stays on that project' in dropped.text
    assert write(admin, 'post', '/api/sales/quotes', {**base, 'note': 'Fictional revision'}).status_code == 200


# ------------------------------------------------------------------ 6. time entries

def test_changing_a_time_entry_checks_its_note_and_date_like_a_new_one(admin):
    site, _ = staff(admin, 'fictional.walk.site', 'site_engineer')
    try:
        eid = log(admin, site, 90)
        too_long = time_propose(site, 'time_edit', {'entry_id': eid, 'note': 'x' * 1001})
        assert too_long.status_code == 400 and '1000 characters' in too_long.text
        day = workday(1)
        time_save(admin, site, 'time_edit', {'entry_id': eid, 'work_date': day, 'note': 'Fictional corrected note'})
        row = next(e for e in site.get('/api/time/entries').json() if e['id'] == eid)
        assert (row['work_date'], row['note'], row['minutes']) == (day, 'Fictional corrected note', 90)
    finally:
        site.close()


TIME = r"""
state.tasks = [{id: 5, title: 'Fictional drawing', status: 'open'}];
replies['/api/time/entries'] = [{id: 30, user_id: 1, task_id: 5, work_date: '2026-10-01', minutes: 90, status: 'draft', note: 'Fictional first note'}];
replies['/api/time/calendar'] = {holidays: [], leave: []};
replies['/api/time/propose'] = {ticket_id: 70};
const sent = () => calls.filter(c => c[0] === '/api/time/propose').map(c => c[2]);
"""


@needs_node
def test_changing_a_time_entry_shows_its_date_hours_and_note():
    got = run(['timework.js'], TIME + r"""
(async () => {
  await settle(twMyPanels);
  await GK_SCREENS._any.click.edit({dataset: {id: '30'}});
  const page = await settle(twMyPanels);
  await GK_SCREENS._any.submit.editTime({dataset: {id: '30'}, values: {work_date: '2026-10-02', hours: '1.5', note: 'Fictional first note'}});
  console.log(JSON.stringify({page, sent: sent()}));
})();
""")
    page = got['page']
    for prefilled in ('name="work_date" value="2026-10-01"', 'name="hours" value="1.5"', 'name="note" value="Fictional first note"',
                      'maxlength="1000"', 'Fictional drawing'):
        assert prefilled in page, prefilled
    assert got['sent'] == [{'kind': 'time_edit', 'data': {'entry_id': 30, 'work_date': '2026-10-02'}}]


# ------------------------------------------------------------------ 7. the item list

@needs_node
def test_the_item_list_offers_change_and_retire_with_the_bill_form_fields():
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    more = (STATIC / 'books_more.js').read_text(encoding='utf-8')
    fields = books[books.index('function bkItemFieldsHtml'):books.index('function bkBillFormHtml')]
    panel = more[more.index('function bmItemsPanel'):more.index('async function bmItemDraft')]
    got = _node(r"""
const vm = require('node:vm');
const ctx = vm.createContext({state: {bm: {itemList: {units: ['nos', 'sqft'], items: [{id: 3, name: 'Fictional 18mm ply', unit: 'sqft'}]}}},
  esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;'), bmEsc: s => String(s ?? ''),
  bmPanel: (t, s, b) => `<h2>${t}</h2>${b}`});
vm.runInContext(""" + json.dumps(fields + panel) + r""", ctx);
console.log(JSON.stringify({page: ctx.bmItemsPanel()}));
""")
    page = got['page']
    assert 'data-bm-item-edit="3"' in page and 'value="Fictional 18mm ply"' in page and '<option value="sqft" selected>' in page
    assert 'data-action="bm-item-retire" data-id="3"' in page and 'id="bmItemAddForm"' in page
    assert page.count('maxlength="120"') == 2   # the change and the add use the same limit as the bill form
    assert "bkItemFieldsHtml(opts.units, {}, 'new_item_')" in books
    assert "b('items', 'Item list')" in more and "'finance_item_retire'" in more and 'item_id: id, name, unit' in more
    assert 'style="' not in more and not re.search(r'\son[a-z]+=', more)


def test_an_item_can_be_changed_and_retired_through_approval(admin):
    def item(data, kind='finance_item'):
        return write(admin, 'post', '/api/finance-ledger/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional'})
    _approve(admin, item({'name': 'Fictional walk hinge', 'unit': 'nos'}))
    first = next(i for i in admin.get('/api/books/items').json()['items'] if i['name'] == 'Fictional walk hinge')
    units = admin.get('/api/books/items').json()['units']
    other = next(u for u in units if u != 'nos')
    _approve(admin, item({'item_id': first['id'], 'name': 'Fictional Walk Hinge', 'unit': other}))
    changed = next(i for i in admin.get('/api/books/items').json()['items'] if i['name'] == 'Fictional Walk Hinge')
    assert changed['unit'] == other
    _approve(admin, item({'item_id': changed['id']}, 'finance_item_retire'))
    assert not any(i['name'].casefold() == 'fictional walk hinge' for i in admin.get('/api/books/items').json()['items'])
