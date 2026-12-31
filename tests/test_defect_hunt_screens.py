"""The screens added after the defect hunt send what the server expects. The real page scripts run in node; the requests they
build are then sent to the server and approved. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import write

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'studioos' / 'static'
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')

SETUP = r'''
const fs = require('fs'), dir = process.argv[1];
const read = n => fs.readFileSync(dir + '/' + n, 'utf8');
global.window = global; global.state = {bm: {}, nw: {}}; global.render = () => {};
global.document = {addEventListener(){}, getElementById(){return null;}, querySelector(){return null;}, querySelectorAll(){return [];}};
global.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const app = read('app.js'), pick = name => app.split('\n').find(l => l.startsWith('function ' + name + '('));
'''


def _node(script):
    r = subprocess.run(['node', '-e', SETUP + script, str(STATIC)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _approve(admin, r):
    assert r.status_code == 200, r.text
    ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': ['duplicate', 'amount'], 'note': 'Fictional approval'})
    assert ok.status_code == 200, ok.text


@needs_node
def test_record_type_forms_build_requests_the_server_accepts(admin):
    _approve(admin, write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_type', 'evidence': 'Fictional', 'data': {
        'key': 'glare_survey', 'title': 'Glare survey', 'fields': [{'name': 'room', 'type': 'text', 'required': True}, {'name': 'floor', 'type': 'integer'}, {'name': 'cost', 'type': 'money'}]}}))
    chosen = admin.get('/api/universal/types/glare_survey').json()
    asked = _node('const chosen = ' + json.dumps(chosen) + r''';
global.uSelected = chosen; global.uCalculations = [];
eval([pick('plainFieldKey'), pick('plainKey'), read('universal_forms.js').replace("'use strict';", ''), `
const run = (kind, v) => uBuilderRequest({kind}, n => v[n], n => v[n] || []);
const bad = (kind, v) => { try { run(kind, v); return ''; } catch (e) { return e.message; } };
console.log(JSON.stringify({good: [
  run('extend-type', {field_name_0: 'Status', field_type_0: 'text', field_name_1: 'Level!', field_type_1: 'enum', field_list_1: 'Low, High', field_name_2: 'Finance note', field_type_2: 'text', field_name_3: 'Checked by', field_type_3: 'system.user'}),
  run('new-calculation', {title: 'Cost with tax', left: 'cost', op: 'mul', right: '', constant: '1.18', output: 'money'}),
  run('new-view', {title: 'Upper floors', columns: ['room', 'floor'], filter_field: 'floor', filter_op: 'gte', filter_value: '2'}),
  run('new-workflow', {title: 'Check it', event: 'record_created', message: 'Please check this survey'}),
  run('new-workflow', {title: 'Chase it', event: 'daily', message: 'Please follow up this survey', filter_field: 'room', filter_op: 'not_empty', task_title: 'Follow up {room}', task_days: '2'})],
  refused: [bad('new-workflow', {title: 'X', event: 'record_created', message: 'Hello there', filter_field: 'room', filter_op: 'not_empty', task_title: 'Follow up'}), bad('new-workflow', {title: 'X', event: 'daily', message: 'Hello there', task_title: 'Follow up'}), bad('extend-type', {field_name_0: 'Level', field_type_0: 'enum'}), bad('new-calculation', {title: 'X', left: 'cost', op: 'mul', constant: 'lots'}), bad('new-view', {title: 'X', columns: []})]}));
`].join('\n'));''')
    for ask in asked['good']:
        _approve(admin, write(admin, 'post', '/api/universal/proposals', ask))
    assert all(asked['refused'])
    names = {f['name'] for f in admin.get('/api/universal/types/glare_survey').json()['fields']}
    assert {'our_status', 'level', 'our_finance_note', 'checked_by'} <= names


def test_nobody_is_asked_to_type_program_text():
    text = (STATIC / 'universal.js').read_text(encoding='utf-8')
    for old in ('JSON array', 'JSON.parse(raw)', 'Safe formula', 'lower_snake_case', 'using JSON'):
        assert old not in text, old


@needs_node
def test_the_running_difference_of_a_bank_match():
    got = _node(r'''
const src = read('books_more.js'), from = src.indexOf('function bmMatchTotals('), to = src.indexOf('function bmMatchSection(');
eval(src.slice(from, to) + `
state.bm.book = {movements: [{journal_id: 1, side: 'credit', amount_paise: 300}, {journal_id: 1, side: 'debit', amount_paise: 100}, {journal_id: 2, side: 'debit', amount_paise: 50, bank_reconciled: true}]};
console.log(JSON.stringify({t: bmMatchTotals([-501180], [-300000, -200000], -1180), e: bmBookEntries()}));`);''')
    assert got['t'] == {'statement': -501180, 'books': -501180, 'difference': 0}
    assert [(e['id'], e['paise']) for e in got['e']] == [(1, -200)]


def test_every_new_screen_is_reachable():
    js = {n: (STATIC / f'{n}.js').read_text(encoding='utf-8') for n in ('chat', 'books_more', 'chart_tools', 'newwork', 'improve', 'app')}
    assert 'cx-setup-company' not in js['chat'] and 'data-view="ledger">Set up company' in js['chat']
    for tool in ("b('tds'", 'bmMatchForm', '/api/books/tags/assign'):
        assert tool in js['books_more']
    for tool in ("b('bulk'", "b('opening'"):
        assert tool in js['chart_tools']
    for form in ('nwBudgetForm', 'nwBudgetOffForm', 'nwUnlinkForm', 'nwStageTemplateForm', 'budget-ack'):
        assert form in js['newwork']
    assert 'imSummaryForm(im)' in js['improve']
    assert 'id="agentReviewInput" aria-label=' in js['app']
