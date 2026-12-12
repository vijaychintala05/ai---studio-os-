"""Opening balances can be entered from the Books manual journal panel, once, before the first entry.
Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .conftest import write
from .test_v0914_chart_of_accounts import books

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _company(admin, eid):
    return next(c for c in admin.get('/api/books/journal-options').json()['companies'] if c['id'] == eid)


def test_journal_options_say_when_opening_balances_are_still_allowed(admin):
    _, eid = books(admin)
    assert _company(admin, eid)['opening_allowed'] is True
    chart = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{eid}').json()['accounts']}
    p = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_opening_balances', 'data': {
        'entity_id': eid, 'as_of': '2026-01-01', 'balances': [
            {'account_id': chart['1000']['id'], 'signed_paise': 500000},
            {'account_id': chart['OWNER_CAPITAL']['id'], 'signed_paise': -500000}]},
        'evidence': 'Fictional cutover balances'})
    assert p.status_code == 200, p.text
    saved = write(admin, 'post', f'/api/tickets/{p.json()["ticket_id"]}/approve-and-save', {})
    assert saved.status_code == 200, saved.text
    assert _company(admin, eid)['opening_allowed'] is False


def test_payable_opening_message_is_plain(admin):
    _, eid = books(admin)
    chart = {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{eid}').json()['accounts']}
    ap = next(a for a in chart.values() if a.get('kind') == 'payable' and a.get('postable', True) and not a.get('is_group'))
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_opening_balances', 'data': {
        'entity_id': eid, 'as_of': '2026-01-01', 'balances': [
            {'account_id': chart['1000']['id'], 'signed_paise': 500000},
            {'account_id': ap['id'], 'signed_paise': -500000}]},
        'evidence': 'Fictional cutover balances'})
    assert r.status_code == 422
    assert 'subledger' not in r.text and 'supplier bill' in r.text.lower()


def _js(name):
    source = (ROOT / 'studioos/static/books.js').read_text()
    start = source.index(f'function {name}(')
    return source[start:source.index('\n}\n', start) + 3]


@needs_node
def test_opening_balance_lines_become_signed_balances():
    script = _js('bkOpeningBalances') + r"""
const out = {ok: bkOpeningBalances([
  {account_id: 1, side: 'debit', amount_paise: 1000, project_id: null},
  {account_id: 2, side: 'credit', amount_paise: 1000, project_id: null}])};
for (const [k, lines] of Object.entries({
  dup: [{account_id: 1, side: 'debit', amount_paise: 5}, {account_id: 1, side: 'credit', amount_paise: 5}],
  project: [{account_id: 1, side: 'debit', amount_paise: 5, project_id: 3}, {account_id: 2, side: 'credit', amount_paise: 5}],
})) { try { bkOpeningBalances(lines); out[k] = 'no error'; } catch (e) { out[k] = e.message; } }
process.stdout.write(JSON.stringify(out));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    assert out['ok'] == [{'account_id': 1, 'signed_paise': 1000}, {'account_id': 2, 'signed_paise': -1000}]
    assert 'once' in out['dup']
    assert 'project' in out['project'].lower()


@needs_node
def test_journal_panel_offers_opening_balances_only_when_allowed():
    prelude = ("const esc = s => String(s ?? ''); const formRequestKey = () => 'k'; "
               "const bkJournalLineRow = () => '<div class=\"bk-jr-line\"></div>';\n")
    script = prelude + _js('bkManualJournalFormHtml') + r"""
const base = {today: '2026-12-12', accounts: [], projects: []};
const state = {bk: {journalOpts: {...base, companies: [{id: 1, name: 'Fictional A', opening_allowed: true}]}}};
const allowed = bkManualJournalFormHtml();
state.bk.journalOpts = {...base, companies: [{id: 1, name: 'Fictional A', opening_allowed: false}]};
process.stdout.write(JSON.stringify({allowed, closed: bkManualJournalFormHtml()}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    assert 'name="opening"' in out['allowed'] and 'Opening balances' in out['allowed']
    assert 'name="opening"' not in out['closed']
