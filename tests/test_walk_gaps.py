"""The five gaps the browser walks left open, closed on the owner's word ("Yes, do all five"):

1. a quote line keeps its discount and the rate before it (the saved rate stays the rate after the discount);
2. a job change dated before a later one carries into it, for each field the later change left as it was;
3. a recorded expense's correction can change its GST rate (one-line or plain expenses; an itemised one is refused);
4. a leave request still waiting for a decision can be changed by the person who asked, under the same rules;
5. an account's masked bank number and group-only setting can change while nothing depends on them.

Fictional people, companies and amounts only."""
from __future__ import annotations

import datetime as dt
import json
import subprocess

from sqlalchemy import create_engine, inspect, select, text

from studioos.chart_rules import account_is_postable, postable_clause
from studioos.db import Base, FinanceExpense, FinanceExpenseLine, GLAccount, Party, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.gk_harness import STATIC, needs_node, run


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def _approve(admin, ticket_id):
    return _ok(write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional test'}))


def _node(program: str):
    out = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, encoding='utf-8', timeout=30,
                         cwd=str(STATIC.parents[1]))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ------------------------------------------------------------------ 1. a quote line keeps its discount

def test_a_quote_line_keeps_its_discount_and_the_rate_before_it(admin):
    from tests.test_m2_bill_form import _setup_company_and_vendor
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        client = Party(kind='client', name='Fictional Discount Client', phone='9876500011')
        db.add(client)
        db.commit()
        client_id = client.id
    base = {'entity_id': entity_id, 'client_id': client_id, 'project_id': proj_id, 'quote_number': 'QT-GAP-001',
            'quote_date': '2026-11-10', 'valid_until': '2026-12-10', 'note': 'Fictional'}
    line = {'description': 'Fictional wardrobe', 'sac_hsn': '9403', 'quantity': 1, 'rate_paise': 90_000, 'tax_rate_bps': 1800}
    # The discount and the rate before it come together and must give the saved rate.
    for bad in ({**line, 'discount_bps': 1000}, {**line, 'list_rate_paise': 100_000},
                {**line, 'discount_bps': 1000, 'list_rate_paise': 120_000}):
        r = write(admin, 'post', '/api/sales/quotes', {**base, 'lines': [bad]})
        assert r.status_code == 422, r.text
    plain = {**line, 'description': 'Fictional site visit', 'rate_paise': 50_000}
    r = _ok(write(admin, 'post', '/api/sales/quotes', {**base, 'lines': [{**line, 'discount_bps': 1000, 'list_rate_paise': 100_000}, plain]}))
    _approve(admin, r['ticket_id'])
    quote = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'][0]
    got = [(ln['rate_paise'], ln['discount_bps'], ln['list_rate_paise']) for ln in quote['lines']]
    assert got == [(90_000, 1000, 100_000), (50_000, None, None)]


def test_the_quote_form_sends_the_discount_and_shows_it_again():
    sales = (STATIC / 'sales.js').read_text(encoding='utf-8')
    read = sales[sales.index('function salesReadLines'):]
    read = read[:read.index('\n}\n')]
    assert 'discount_bps' in read and 'list_rate_paise' in read
    line = sales[sales.index('function salesLine('):]
    assert 'salesLineRate(' in line[:line.index('\n}\n')] and 'salesLineDiscount(' in line[:line.index('\n}\n')]


# ------------------------------------------------------------------ 2. a back-dated job change carries forward

def test_a_back_dated_job_change_carries_into_later_changes(admin):
    from tests.test_people_phase1 import save, staff
    site, sid = staff(admin, 'site.carry', 'site_engineer', designation='Site supervisor', department='Execution')
    try:
        # A later change sets the department; then a change dated before it sets the designation.
        save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2021-06-01', 'department': 'Projects'})
        save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2021-01-01',
                                                 'designation': 'Senior site supervisor', 'reason': 'Fictional back-dated promotion'})
        now = admin.get(f'/api/people/{sid}').json()
        assert (now['person']['designation'], now['person']['department']) == ('Senior site supervisor', 'Projects')
        jobs = {j['effective_from']: j for j in now['jobs'] if j.get('effective_from')}
        assert jobs['2021-06-01']['designation'] == 'Senior site supervisor'      # carried into the later change
        assert jobs['2021-01-01']['department'] == 'Execution'                     # the earlier change keeps its own
        # A later change that set the field itself keeps it: the carry stops there.
        save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2022-01-01', 'designation': 'Site lead'})
        save(admin, admin, 'person_job_change', {'user_id': sid, 'effective_from': '2021-03-01', 'designation': 'Site engineer'})
        now = admin.get(f'/api/people/{sid}').json()
        jobs = {j['effective_from']: j for j in now['jobs'] if j.get('effective_from')}
        assert jobs['2021-06-01']['designation'] == 'Site engineer'
        assert jobs['2022-01-01']['designation'] == 'Site lead' and now['person']['designation'] == 'Site lead'
    finally:
        site.close()


def test_the_job_form_says_a_back_dated_change_carries_forward():
    people = (STATIC / 'people.js').read_text(encoding='utf-8')
    form = people[people.index('function peJobForm'):]
    assert 'data-pe-job-carry' in form[:form.index('\n}\n')]


# ------------------------------------------------------------------ 3. an expense correction can change its GST

def _gst_books(admin):
    from tests.test_m2_bill_form import _setup_company_and_vendor
    entity, _vendor, acc1, acc2, project = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        for code, name in (('INPUT_CGST', 'Input CGST'), ('INPUT_SGST', 'Input SGST'), ('INPUT_IGST', 'Input IGST')):
            db.add(GLAccount(entity_id=entity, code=code, name=name, kind='input_tax', active=True, posting_allowed=True))
        db.commit()
    return entity, project, acc1, acc2


def _expense(admin, payload):
    from tests.test_money_document_dates import draft
    from tests.test_v098_universal_accounting import save
    r = draft(admin, 'finance_expense', payload)
    assert r.status_code == 200, r.text
    return save(admin, r.json())


def _correct(admin, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_correct_expense', 'data': data, 'evidence': 'Fictional'})


def _lines(expense_id):
    with SessionLocal() as db:
        exp = db.get(FinanceExpense, expense_id)
        return exp.tax_mode, [(ln.account_id, ln.tax_bps) for ln in db.scalars(
            select(FinanceExpenseLine).where(FinanceExpenseLine.expense_id == expense_id).order_by(FinanceExpenseLine.id))]


def test_an_expense_correction_can_add_change_or_keep_its_gst(admin):
    from tests.test_finance_expense import expense_data
    from tests.test_v098_universal_accounting import save
    entity, project, acc1, _acc2 = _gst_books(admin)
    plain = _expense(admin, expense_data(admin, entity, project_id=project, expense_account_id=acc1, amount_paise=118_000,
                                         request_key='fict-gap-tax-plain'))
    base = {'expense_id': plain['id'], 'before_amount_paise': 118_000, 'amount_paise': 118_000, 'reason': 'Fictional GST bill came'}
    taxed = save(admin, _ok(_correct(admin, {**base, 'tax_bps': 1800})))
    assert _lines(taxed['id']) == ('inclusive', [(acc1, 1800)])
    # The list shows the rate, so the Change form starts from it.
    listed = admin.get(f'/api/books/expenses?entity_id={entity}').json()
    row = next(x for x in (listed.get('expenses') or listed) if x['id'] == taxed['id'])
    assert (row['tax_bps'], row['tax_lines']) == (1800, 1)
    # A note-only correction of a taxed expense keeps its GST (it used to lose its lines and fail).
    kept = save(admin, _ok(_correct(admin, {'expense_id': taxed['id'], 'before_amount_paise': 118_000, 'amount_paise': 118_000,
                                            'reason': 'Fictional note', 'note': 'Fictional glass, second invoice'})))
    assert _lines(kept['id']) == ('inclusive', [(acc1, 1800)])
    # Back to no GST: a plain expense again.
    none = save(admin, _ok(_correct(admin, {'expense_id': kept['id'], 'before_amount_paise': 118_000, 'amount_paise': 118_000,
                                            'reason': 'Fictional not a GST bill', 'tax_bps': 0})))
    assert _lines(none['id'])[1] == []
    assert _correct(admin, {'expense_id': none['id'], 'before_amount_paise': 118_000, 'amount_paise': 118_000,
                            'reason': 'Fictional', 'tax_bps': -5}).status_code == 422


def test_an_itemised_expense_keeps_its_lines_and_refuses_a_gst_change(admin):
    from tests.test_finance_expense import expense_data
    from tests.test_v098_universal_accounting import save
    entity, project, acc1, acc2 = _gst_books(admin)
    data = expense_data(admin, entity, project_id=project, expense_account_id=acc1, request_key='fict-gap-tax-lines')
    posted = _expense(admin, {**data, 'amount_paise': 150_000, 'tax_mode': 'inclusive', 'lines': [
        {'expense_account_id': acc1, 'description': 'Fictional Lighting', 'amount_paise': 100_000, 'tax_bps': 1800},
        {'expense_account_id': acc2, 'description': 'Fictional Hardware', 'amount_paise': 50_000, 'tax_bps': 500}]})
    base = {'expense_id': posted['id'], 'before_amount_paise': 150_000, 'amount_paise': 150_000, 'reason': 'Fictional'}
    refused = _correct(admin, {**base, 'tax_bps': 1200})
    assert refused.status_code == 422 and 'line by line' in refused.text
    kept = save(admin, _ok(_correct(admin, {**base, 'note': 'Fictional lighting and hardware'})))
    assert _lines(kept['id']) == ('inclusive', [(acc1, 1800), (acc2, 500)])


def test_the_expense_change_form_has_the_gst_rate():
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    field = books[books.index('function bkExpenseTaxField'):]
    field = field[:field.index('\n}\n')]
    assert 'name="tax_bps"' in field and 'Set line by line' in field
    edit = books[books.index('function bkExpenseEditHtml'):]
    assert 'bkExpenseTaxField(' in edit[:edit.index('\n}\n')]
    changes = books[books.index('function bkExpenseEditChanges'):]
    assert 'data.tax_bps' in changes[:changes.index('\n}\n')]


# ------------------------------------------------------------------ 4. a waiting leave request can be changed

def test_a_waiting_leave_request_can_be_changed_under_the_same_rules(admin):
    from tests.test_people_leave import POLICY, Y, ask, left, monday, sunday
    from tests.test_people_phase1 import save, staff
    site, sid = staff(admin, 'site.change', 'site_engineer')
    manager, manager_id = staff(admin, 'mgr.change', 'manager')
    try:
        save(admin, admin, 'people_leave_policy_set', {'year': Y, 'types': POLICY, 'monthly_limit': 2})
        a = monday(Y, 3)
        ticket = _ok(ask(site, 'Casual', a, a, reason='Fictional wedding'))['ticket_id']
        row = next(r for r in site.get('/api/people/requests').json()['mine'] if r.get('ticket_id') == ticket)
        item, after = row['item_id'], {'user_id': sid, 'leave_type': 'Earned', 'from_date': (a + dt.timedelta(days=1)).isoformat(),
                                       'to_date': (a + dt.timedelta(days=1)).isoformat(), 'reason': 'Fictional wedding, moved'}
        # The same rules as a new request: a Sunday only has no leave to ask for, and the person stays the same.
        sun = sunday(Y, 3).isoformat()
        r = write(site, 'patch', f'/api/tickets/items/{item}', {'after': {**after, 'from_date': sun, 'to_date': sun}, 'note': 'x'})
        assert r.status_code == 422 and 'weekly offs' in r.text
        r = write(site, 'patch', f'/api/tickets/items/{item}', {'after': {**after, 'user_id': manager_id}, 'note': 'x'})
        assert r.status_code == 422 and 'Keep the person' in r.text
        _ok(write(site, 'patch', f'/api/tickets/items/{item}', {'after': after, 'note': 'Changed by the person who asked'}))
        assert left(site, sid, 'Casual')['waiting'] == 0 and left(site, sid, 'Earned')['waiting'] == 1
        # The manager reviews the changed request before approving it, as with any changed draft.
        seen = manager.get(f'/api/tickets/{ticket}').json()
        _ok(write(manager, 'post', f'/api/tickets/{ticket}/approve-and-save', {
            'confirmed': [], 'review_fingerprints': {i['id']: i['review_fingerprint'] for i in seen['items']}, 'note': 'Fictional'}))
        with SessionLocal() as db:
            got = db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == sid)).one()
            assert (got.leave_type, got.from_date, got.reason) == ('Earned', after['from_date'], 'Fictional wedding, moved')
    finally:
        site.close()
        manager.close()


@needs_node
def test_my_requests_offers_change_on_a_waiting_leave_request():
    got = run(['people.js'], r"""
(async () => {
  const waiting = {kind: 'leave', status: 'waiting', item_id: 72, user_id: 1,
    leave_type: 'Fictional leave', from_date: '2026-06-22', to_date: '2026-06-22',
    half_day: 'first', reason: 'Fictional appointment'};
  replies['/api/people/requests'] = {mine: [waiting, {...waiting, item_id: 73, status: 'approved'}]};
  replies['/api/people/leave?month=2026-06'] = {leave: []};
  replies['/api/people/1/leave?year=2026&month=2026-06'] = {
    balances: {year: 2026, types: []}, leave_types: ['Fictional leave'], attendance: {days: []}
  };
  const list = await settle(peLeaveView);
  const leaveScreen = GK_SCREENS.leave;
  leaveScreen.click.changeLeave({dataset: {id: '72'}});
  const form = peLeaveView().match(/<form[^>]*data-gk-submit="changeLeave"[\s\S]*?<\/form>/)?.[0];
  const url = '/api/tickets/items/72';
  replies[url] = {};
  const values = {...waiting, half_day: 'second', reason: 'Fictional appointment moved'};
  await leaveScreen.submit.changeLeave({dataset: {id: '72', user: '1'}, values});
  console.log(JSON.stringify({list, form, update: calls.find(call => call[0] === url)}));
})();
""")
    assert 'data-gk-click="changeLeave" data-id="72"' in got['list']
    assert 'data-gk-click="changeLeave" data-id="73"' not in got['list']
    assert got['form'] is not None
    for name in ('leave_type', 'from_date', 'to_date', 'half_day', 'reason'):
        assert f'name="{name}"' in got['form'], name
    assert 'value="Fictional leave" selected' in got['form']
    assert 'value="first" selected' in got['form']
    assert got['update'][:2] == ['/api/tickets/items/72', 'PATCH']
    assert got['update'][2]['after'] == {
        'user_id': 1, 'leave_type': 'Fictional leave', 'from_date': '2026-06-22',
        'to_date': '2026-06-22', 'half_day': 'second', 'reason': 'Fictional appointment moved',
    }


# ------------------------------------------------------------------ 5. bank number and group-only can change

def _chart(admin):
    from tests.test_v098_universal_accounting import finance_setup, propose, save
    entity = finance_setup(admin)
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': entity, 'standard': 'india_interiors'}))
    return entity


def _update(admin, data):
    return write(admin, 'post', '/api/books/accounts/update', {'why': 'Fictional', **data})


def _open(admin, entity, name, **extra):
    from tests.test_v098_universal_accounting import save
    r = _ok(write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': name, 'account_type': 'expense', **extra}))
    save(admin, r)
    with SessionLocal() as db:
        return db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity, GLAccount.name == name))


def _postable(account_id):
    with SessionLocal() as db:
        return (account_is_postable(db, db.get(GLAccount, account_id)),
                account_id in db.scalars(select(GLAccount.id).where(postable_clause())).all())


def test_an_accounts_bank_number_can_change(admin):
    from tests.test_v098_universal_accounting import save
    entity = _chart(admin)
    bank = admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]
    assert bank['masked_identifier'] == '****6789'
    assert 'full bank account numbers' in _update(admin, {'entity_id': entity, 'account_id': bank['gl_account_id'],
                                                          'masked_identifier': '123456789'}).text
    other = _open(admin, entity, 'Fictional Site Tea')
    assert 'Only a bank or card account' in _update(admin, {'entity_id': entity, 'account_id': other, 'masked_identifier': 'XXXX1111'}).text
    save(admin, _ok(_update(admin, {'entity_id': entity, 'account_id': bank['gl_account_id'], 'masked_identifier': 'XXXX4321'})))
    assert admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]['masked_identifier'] == 'XXXX4321'
    chart = admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']
    row = next(a for a in chart if a['id'] == bank['gl_account_id'])
    assert (row['is_bank'], row['masked_identifier']) == (True, 'XXXX4321')


def test_group_only_can_change_while_nothing_depends_on_it(admin):
    from tests.test_v098_universal_accounting import save
    entity = _chart(admin)
    plain = _open(admin, entity, 'Fictional Site Snacks')
    save(admin, _ok(_update(admin, {'entity_id': entity, 'account_id': plain, 'is_group': True})))
    assert _postable(plain) == (False, False)
    save(admin, _ok(_update(admin, {'entity_id': entity, 'account_id': plain, 'is_group': False})))
    assert _postable(plain) == (True, True)
    # A group opened as one (its account row takes no postings) can stop being a group while it has no sub-accounts.
    group = _open(admin, entity, 'Fictional Site Costs', is_group=True)
    assert _postable(group) == (False, False)
    child = _open(admin, entity, 'Fictional Site Water', parent_id=group)
    refused = _update(admin, {'entity_id': entity, 'account_id': group, 'is_group': False})
    assert refused.status_code == 422 and 'has sub-accounts' in refused.text
    save(admin, _ok(_update(admin, {'entity_id': entity, 'account_id': child, 'parent_id': None})))
    save(admin, _ok(_update(admin, {'entity_id': entity, 'account_id': group, 'is_group': False})))
    assert _postable(group) == (True, True)
    # A bank account is never group-only.
    bank = admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]['gl_account_id']
    assert 'bank or card' in _update(admin, {'entity_id': entity, 'account_id': bank, 'is_group': True}).text


def test_group_only_is_refused_once_an_account_has_entries(admin):
    from tests.test_v0914_chart_of_accounts import CEMENT, account, approve, books, chat
    _pid, entity = books(admin)
    assert approve(admin, chat(admin, CEMENT)).status_code == 200
    cement = account(entity, 'Cement')
    r = _update(admin, {'entity_id': entity, 'account_id': cement.id, 'is_group': True})
    assert r.status_code == 422 and 'already has entries' in r.text


ACCOUNT = r"""
const fs = require('node:fs'); const vm = require('node:vm');
const ctx = vm.createContext({esc: s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')});
vm.runInContext(fs.readFileSync('studioos/static/account_fields.js', 'utf8'), ctx);
const bank = {id: 1, name: 'Fictional Bank', account_type: 'bank', nature: 'asset', is_bank: true, masked_identifier: 'XXXX1234',
  is_group: false, debit_paise: 0, credit_paise: 0, active: true};
const plain = {id: 2, name: 'Fictional Tea', account_type: 'expense', nature: 'expense', is_group: false, debit_paise: 0, credit_paise: 0, active: true};
const used = {...plain, id: 3, debit_paise: 500};
const group = {...plain, id: 4, is_group: true, has_sub_accounts: true};
ctx.bank = bank; ctx.plain = plain; ctx.used = used; ctx.group = group;
const html = k => vm.runInContext(`accountEditFieldsHtml(${k}, {types: [], parents: []})`, ctx);
const change = (k, v) => { try { return vm.runInContext(`accountEditChanges(${k}, ${JSON.stringify(v)})`, ctx); } catch (e) { return e.message; } };
console.log(JSON.stringify({bank: html('bank'), plain: html('plain'), used: html('used'), group: html('group'),
  mask: change('bank', {masked_identifier: 'XXXX9999'}), full: change('bank', {masked_identifier: '123456789'}),
  toGroup: change('plain', {is_group: 'true'}), usedGroup: change('used', {is_group: 'true'})}));
"""


@needs_node
def test_the_account_change_form_has_the_bank_number_and_group_only():
    got = _node(ACCOUNT)
    assert 'name="masked_identifier"' in got['bank'] and 'value="XXXX1234"' in got['bank']
    assert 'name="masked_identifier"' not in got['plain']
    assert 'name="is_group" class="form-input">' in got['plain']
    assert 'name="is_group" class="form-input" disabled' in got['used'] and 'has entries' in got['used']
    assert 'name="is_group" class="form-input" disabled' in got['bank']
    assert 'sub-accounts' in got['group']
    assert got['mask'] == {'masked_identifier': 'XXXX9999'}
    assert 'full bank account numbers' in got['full']
    assert got['toGroup'] == {'is_group': True} and got['usedGroup'] == {}


# ------------------------------------------------------------------ the schema change (v102)

def test_v102_upgraded_schema_matches_fresh_schema(tmp_path):
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 102
        fresh_insp, upg_insp = inspect(fresh), inspect(upgraded)
        for tbl, cols in (('sales_quote_lines', {'discount_bps', 'list_rate_paise'}),
                          ('gl_account_profiles', {'masked_identifier', 'posting_allowed'})):
            names = {c['name'] for c in upg_insp.get_columns(tbl)}
            assert cols <= names and names == {c['name'] for c in fresh_insp.get_columns(tbl)}
    finally:
        fresh.dispose()
        upgraded.dispose()
