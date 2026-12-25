"""The older phone-audit defects (M14, M17, M18, M21, M30, M31, M32, M39, M49, M51, M63, F7, F8, F18, #216).
Fictional data only."""
import base64
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from studioos.db import SessionLocal

from .conftest import approved_form, write
from .test_ops_exact_image import invoke, lab
from .test_people_leave import Y, ask, decide, monday, team  # noqa: F401  (fixture)
from .test_v0100_one_graph import add_user, client_for

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'studioos' / 'static'
NODE = shutil.which('node')
needs_node = pytest.mark.skipif(not NODE, reason='node is not installed')


def node(script):
    out = subprocess.run([NODE, '-e', script], cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def chat(client, message, session_id=''):
    r = write(client, 'post', '/api/chat', {'message': message, 'session_id': session_id})
    assert r.status_code == 200, r.text
    return r.json()


def project(admin, name):
    return approved_form(admin, 'post', '/api/projects', {'name': name}).json()['id']


# ------------------------------------------------------------------ M39

def test_a_task_file_kept_in_the_old_folder_still_opens(admin, tmp_path, monkeypatch):
    from studioos import main
    monkeypatch.setenv('STUDIOOS_FILES_DIR', str(tmp_path / 'files'))
    monkeypatch.delenv('STUDIOOS_UPLOAD_DIR', raising=False)
    monkeypatch.setattr(main, '_legacy_task_evidence_root', lambda: tmp_path / 'old' / 'task_evidence')
    task = approved_form(admin, 'post', '/api/tasks', {'project_id': project(admin, 'Fictional M39'),
                                                       'title': 'Fictional M39 drawing'}).json()['id']
    stored = 'a' * 64
    (tmp_path / 'old' / 'task_evidence' / str(task)).mkdir(parents=True)
    (tmp_path / 'old' / 'task_evidence' / str(task) / stored).write_bytes(b'%PDF-fictional')
    r = admin.get(f'/api/tasks/{task}/evidence/{stored}')
    assert r.status_code == 200 and r.content == b'%PDF-fictional'
    assert admin.get(f'/api/tasks/{task}/evidence/{"b" * 64}').status_code == 404


def test_the_update_copies_older_task_files_out_of_the_old_app(tmp_path):
    root = lab(tmp_path)
    common = root / 'ops/_common.sh'
    common.write_text(common.read_text().replace("*'test -d'* ]];then return 1", "*'test -d'* ]];then return 0"))
    result = invoke(root, 'test')
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'cp app:/app/uploads/task_evidence/.' in (root / 'operations').read_text()


# ------------------------------------------------------------------ M21

def test_two_people_with_one_name_are_told_apart(admin):
    from studioos.person_names import person_names
    ids = []
    for username in ('ravi.one', 'ravi.two', 'asha.one'):
        r = write(admin, 'post', '/api/users', {'username': username, 'role': 'site_engineer', 'password': 'Fixture-Strong-Moss7!Keystone',
                                               'display_name': 'Asha Fictional' if username.startswith('asha') else 'Ravi Fictional'})
        assert r.status_code == 200, r.text
        ids.append(r.json()['id'])
    with SessionLocal() as db:
        names = person_names(db)
    assert [names[i] for i in ids] == ['Ravi Fictional (ravi.one)', 'Ravi Fictional (ravi.two)', 'Asha Fictional']


# ------------------------------------------------------------------ M31

def test_the_boq_list_shows_what_approved_orders_have_taken(admin):
    from .test_po_owner_approval import L, _supplier
    from .test_v098_universal_accounting import finance_setup, project as books_project, propose, save
    pid, entity = books_project(admin), finance_setup(admin)
    supplier = _supplier(admin, 'Fictional Sheet House')
    boq = write(admin, 'post', '/api/work-mgmt/boq', {'project_id': pid, 'item_code': 'PLY-18', 'description': '18mm plywood',
                                                      'unit': 'sheets', 'planned_qty': 40}).json()['boq_item']['id']
    save(admin, propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': supplier, 'project_id': pid,
                                              'po_number': 'FICT-M31', 'amount_paise': 9 * 150000,
                                              'lines': [L('18mm plywood', 9, 150000, boq_item_id=boq)]}))
    row = next(x for x in admin.get(f'/api/work-mgmt/boq?project_id={pid}').json()['boq'] if x['id'] == boq)
    assert row['ordered_qty'] == 9
    assert "boq_item_id: item.id" in (STATIC / 'universal.js').read_text()      # the ordinary form sends the link


# ------------------------------------------------------------------ M14, M63, M49, F18

@needs_node
def test_a_slow_answer_for_the_earlier_client_is_dropped():
    got = node(r'''
const fs = require('node:fs'), vm = require('node:vm');
const ctx = vm.createContext({render() {}, refresh() {}, switchView() {}, document: {addEventListener() {}}, esc: String, pill: String, console});
require('./tests/format_loader.cjs')(ctx);
vm.runInContext(fs.readFileSync('studioos/static/sales.js', 'utf8'), ctx);
const waiting = [];
ctx.api = () => new Promise(resolve => waiting.push(resolve));
const box = {innerHTML: ''}, client = {value: '1'};
const form = {isConnected: true, querySelector: s => s === '[data-sales-billable]' ? box : client, querySelectorAll: () => []};
const book = {companyId: 1};
const row = name => ({expenses: [{id: 1, date: '2026-01-01', description: name, billable_paise: 100}]});
(async () => {
  const first = ctx.salesLoadBillable(form, book);
  client.value = '2';
  const second = ctx.salesLoadBillable(form, book);
  waiting[1](row('Fictional client B'));
  await second;
  waiting[0](row('Fictional client A'));
  await first;
  console.log(JSON.stringify({shown: box.innerHTML, kept: book.billable.map(e => e.description)}));
})();
''')
    assert 'client B' in got['shown'] and 'client A' not in got['shown']
    assert got['kept'] == ['Fictional client B']


def test_a_split_payment_mistake_is_said_in_the_form():
    source = (STATIC / 'money_form.js').read_text()
    assert 'moneyFormError(e.target,err.message)' in source and "box.setAttribute('role','alert')" in source


@needs_node
def test_a_typed_reference_is_never_reworded():
    got = node(r'''
const source = require('node:fs').readFileSync('studioos/static/interaction.js', 'utf8');
eval(source.slice(source.indexOf('function plainChangeCopy('), source.indexOf('\nfunction requestDialog(')));
console.log(JSON.stringify(['Undo FICT-REVERSE-300', 'INV/24-25/REVERSAL reversed', 'Ticket #5 was reversed.'].map(plainChangeCopy)));
''')
    assert got == ['Undo FICT-REVERSE-300', 'INV/24-25/REVERSAL undone', 'change request #5 was undone.']


@needs_node
def test_dialog_preserves_free_text_references_without_rewording_its_prose():
    got = node(r'''
const source = require('node:fs').readFileSync('studioos/static/interaction.js', 'utf8');
eval(source.slice(source.indexOf('function plainChangeCopy('), source.indexOf('\nfunction requestDialog(')));
const refs = ['fictional reverse payment', 'lowercase, ref!', 'FICT-REVERSE-300', 'reverse / committed (ref)'];
console.log(JSON.stringify(refs.map(ref => dialogCopy(['Why reverse ', {literal:ref}, '? Ticket reversed.']))));
''')
    assert got == ['Why undo ' + ref + '? change request undone.' for ref in
                   ['fictional reverse payment', 'lowercase, ref!', 'FICT-REVERSE-300', 'reverse / committed (ref)']]
    assert 'title.textContent = dialogCopy(message)' in (STATIC / 'interaction.js').read_text()
    assert '{literal: ref}' in (STATIC / 'books.js').read_text()
    assert '{literal: ref}' in (STATIC / 'docpreview.js').read_text()


@needs_node
def test_a_save_that_runs_out_of_time_says_it_may_already_be_saved():
    got = node(r'''
const source = require('node:fs').readFileSync('studioos/static/app.js', 'utf8');
const start = source.indexOf('async function api(path');
eval(source.slice(start, source.indexOf('\nconst VIEW_DATA', start)));
globalThis.state = {session: 1};
globalThis.csrf = () => '';
globalThis.fetch = (path, opts) => new Promise((_, reject) => opts.signal.addEventListener('abort', () => {
  const error = new Error('aborted'); error.name = 'AbortError'; reject(error);
}));
const said = async method => { try { await api('/api/tasks', {method, timeoutMs: 5}); } catch (e) { return e.message; } };
(async () => console.log(JSON.stringify([await said('POST'), await said('GET')])))();
''')
    assert 'may already be saved' in got[0] and 'may already be saved' not in got[1]


# ------------------------------------------------------------------ F8, F7

def test_a_review_request_names_the_file_chosen_for_this_round_and_a_replaced_one_reads_replaced(admin):
    architect_id = add_user(admin, 'fictional.old.architect', 'architect')
    pid = project(admin, 'Fictional F8 files')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [architect_id]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional stair drawing',
                                                       'assignee': 'fictional.old.architect'}).json()['id']
    with client_for('fictional.old.architect') as architect:
        first = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': [{'label': 'A-101 R0.pdf', 'url': 'https://example.test/r0'}]}).json()['ticket_id']
        second = write(architect, 'post', f'/api/tasks/{task}/submit-review', {
            'links': [{'label': 'A-101 R1.pdf', 'url': 'https://example.test/r1'}]}).json()['ticket_id']
        newer = architect.get(f'/api/tickets/{second}').json()
        older = architect.get(f'/api/tickets/{first}').json()
        history = architect.get('/api/chat/sessions')
    assert 'A-101 R1.pdf' in newer['summary'] and 'A-101 R0.pdf' not in newer['summary']
    assert older['review_status'] == 'replaced'
    assert history.status_code == 200


@needs_node
def test_a_replaced_request_is_not_waiting_in_the_inbox():
    got = node(r'''
const source = require('node:fs').readFileSync('studioos/static/flows.js', 'utf8');
const start = source.indexOf('function flowInboxSplit(');
eval(source.slice(start, source.indexOf('\n}\n', start) + 3));
const split = flowInboxSplit([{id: 1, status: 'rejected', review_status: 'replaced'}, {id: 2, status: 'draft'}]);
console.log(JSON.stringify([split.needs.map(t => t.id), split.updates.map(t => t.id)]));
''')
    assert got == [[2], [1]]


# ------------------------------------------------------------------ M17, M18, M30, M51, #216, M32

def test_a_repeated_client_does_not_offer_a_payment(admin):
    approved_form(admin, 'post', '/api/clients', {'name': 'Fictional Harbor Homes', 'phone': '9876500011'})
    reply = chat(admin, 'Add a client named Fictional Harbor Homes')
    assert reply['preview']['items'][0]['item_type'] == 'create_client', reply
    assert not any(ask['id'] == 'is_this_a_new_payment' for ask in reply.get('ask') or [])
    assert 'new payment' not in json.dumps(reply.get('ask'))


def test_no_approved_sop_is_not_reported_as_nothing_saved():
    from studioos import agent_chat, agent_pilot
    source = (ROOT / 'studioos' / 'agent_pilot.py').read_text()
    assert 'This does not mean none is ' in source and 'Never say that no step is saved.' in source
    assert 'never say that no SOP or step is saved' in agent_chat.system_prompt(drafts=False)
    assert agent_pilot.FIND_SOP == 'find_sop'


def test_a_trial_balance_question_is_answered_from_books_when_the_ai_is_down(admin, monkeypatch):
    from studioos import main
    from .test_v098_universal_accounting import finance_setup
    finance_setup(admin)

    def down(*args, **kwargs):
        raise RuntimeError('fictional outage')

    monkeypatch.setattr(main, 'extract', down)
    reply = chat(admin, 'What is the trial balance?')
    assert 'straight from Books' in reply['reply'] and 'Trial balance for' in reply['reply'], reply


def test_show_unpaid_invoices_includes_those_not_yet_due(admin, monkeypatch):
    from studioos import chat_actions
    from .test_m3_ui_reports import post_example_invoice
    post_example_invoice(admin)                                    # due 15 Dec 2026
    monkeypatch.setattr(chat_actions, 'local_today', lambda: dt.date(2026, 11, 20))   # not yet due
    unpaid = chat(admin, 'show unpaid invoices')['reply']
    assert 'Unpaid invoices' in unpaid and 'FICT-EXPORT-1' in unpaid, unpaid
    assert 'FICT-EXPORT-1' not in chat(admin, 'show overdue invoices')['reply']
    monkeypatch.setattr(chat_actions, 'local_today', lambda: dt.date(2027, 1, 20))    # now late
    assert 'days late' in chat(admin, 'show unpaid invoices')['reply']


def test_a_reply_of_just_the_invoice_number_keeps_the_receipt(admin):
    from .test_m3_ui_reports import post_example_invoice
    post_example_invoice(admin)
    first = chat(admin, 'Record a client payment of 100 ref UTR778899')
    assert 'Which invoice' in first['reply'], first
    second = chat(admin, 'FICT-EXPORT-1', first['session_id'])
    said = second['reply'] + json.dumps(second.get('preview') or {})
    assert 'FICT-EXPORT-1' in said or 'bank or cash account' in said, second
    assert 'Which invoice' not in second['reply'] and 'How much was received' not in second['reply'], second


def test_leave_is_refused_on_a_day_that_already_has_approved_time(admin, team):  # noqa: F811
    from studioos.time_models import TimeEntry
    site, sid, day = team['site'], team['site_id'], monday(Y, 4)

    def approved_time(when):
        with SessionLocal() as db:
            db.add(TimeEntry(user_id=sid, activity='Fictional site visit', work_date=when.isoformat(), minutes=60,
                             status='approved'))
            db.commit()

    later = day + dt.timedelta(days=1)
    waiting = ask(site, 'Loss of pay', later, later).json()['ticket_id']    # asked before any time was logged
    approved_time(day)
    approved_time(later)
    assert 'Time is already logged' in ask(site, 'Loss of pay', day, day).json()['detail']
    assert decide(team['manager'], waiting).status_code != 200              # and checked again at approval
