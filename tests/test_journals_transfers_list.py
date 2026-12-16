"""Books lists posted manual journals and money moves so each can be reversed from the screen,
like Zoho's manual journal list. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_v018_time_app import staff

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _approve(admin, r):
    assert r.status_code == 200, r.text
    saved = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert saved.status_code == 200, saved.text


def _setup(admin):
    entity_id, _, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        cash = GLAccount(entity_id=entity_id, code='1010', name='Fictional Cash in Hand', kind='cash', active=True, posting_allowed=True)
        db.add(cash); db.commit(); cash_id = cash.id
    opts = admin.get('/api/books/journal-options').json()
    bank_id = next(a['id'] for a in opts['accounts'] if a['entity_id'] == entity_id and a['kind'] == 'bank')
    _approve(admin, write(admin, 'post', '/api/books/transfers', {
        'entity_id': entity_id, 'from_account_id': bank_id, 'to_account_id': cash_id,
        'amount_paise': 25_000, 'transfer_date': '2026-11-15', 'reference': 'FICT-TRF-1'}))
    _approve(admin, write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': '2026-11-16', 'reference': 'FICT-MJ-1', 'narration': 'Fictional site adjustment',
        'lines': [{'account_id': exp_id, 'side': 'debit', 'amount_paise': 40_000, 'project_id': proj_id},
                  {'account_id': cash_id, 'side': 'credit', 'amount_paise': 40_000}]}))
    return entity_id


def test_posted_journals_and_transfers_are_listed_and_drop_off_once_reversed(admin):
    entity_id = _setup(admin)
    data = admin.get('/api/books/journals-and-transfers').json()
    [mj] = [m for m in data['manual_journals'] if m['entity_id'] == entity_id]
    [tr] = [t for t in data['transfers'] if t['entity_id'] == entity_id]
    assert mj['reference'] == 'FICT-MJ-1' and mj['total_paise'] == 40_000 and mj['entry_date'] == '2026-11-16'
    assert mj['narration'] == 'Fictional site adjustment' and mj['company'] and mj['can_reverse'] is True
    assert tr['reference'] == 'FICT-TRF-1' and tr['amount_paise'] == 25_000
    assert tr['from_account'].endswith('Fictional Cash in Hand') is False and 'Fictional Cash in Hand' in tr['to_account']
    assert tr['can_reverse'] is True
    _approve(admin, write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_reverse_manual_journal',
        'data': {'manual_journal_id': mj['id'], 'reason': 'Fictional entry posted twice'}, 'evidence': 'Fictional'}))
    _approve(admin, write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_reverse_transfer',
        'data': {'transfer_id': tr['id'], 'reason': 'Fictional transfer never happened'}, 'evidence': 'Fictional'}))
    after = admin.get('/api/books/journals-and-transfers').json()
    mj2 = next(m for m in after['manual_journals'] if m['id'] == mj['id'])
    tr2 = next(t for t in after['transfers'] if t['id'] == tr['id'])
    assert mj2['reversed'] is True and mj2['can_reverse'] is False
    assert tr2['reversed'] is True and tr2['can_reverse'] is False


def test_journals_and_transfers_need_finance_access(admin):
    site, _ = staff(admin, 'fictional.jt.site', 'site_engineer')
    assert site.get('/api/books/journals-and-transfers').status_code == 403


def _js(name):
    source = (ROOT / 'studioos/static/books.js').read_text()
    start = source.index(f'function {name}(')
    return source[start:source.index('\n}\n', start) + 3]


@needs_node
def test_books_lists_journals_and_transfers_with_reverse_buttons():
    script = ("const esc = s => String(s ?? ''); const bkRs = n => 'Rs ' + n; const bkDay = d => String(d ?? ''); "
              "const BK_WRITE_ROLES = ['admin']; const state = {user: {role: 'admin'}};\n") + _js('bkJournalsTransfersHtml') + r"""
const html = bkJournalsTransfersHtml({
  manual_journals: [{id: 4, company: 'Fictional A', entry_date: '2026-11-16', reference: 'FICT-MJ-1', narration: 'Adj', total_paise: 40000, reversed: false, can_reverse: true},
                    {id: 5, company: 'Fictional A', entry_date: '2026-11-17', reference: 'FICT-MJ-2', narration: 'Old', total_paise: 100, reversed: true, can_reverse: false}],
  transfers: [{id: 7, company: 'Fictional A', transfer_date: '2026-11-15', reference: 'FICT-TRF-1', from_account: '1000 Bank', to_account: '1010 Cash', amount_paise: 25000, reversed: false, can_reverse: true}]});
state.user.role = 'viewer';
const readOnly = bkJournalsTransfersHtml({manual_journals: [{id: 4, can_reverse: true, total_paise: 1}], transfers: []});
process.stdout.write(JSON.stringify({html, readOnly, empty: bkJournalsTransfersHtml({manual_journals: [], transfers: []})}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    html = out['html']
    assert 'FICT-MJ-1' in html and 'FICT-TRF-1' in html and '1000 Bank' in html
    assert html.count('data-bk-reverse-entry') == 2
    assert 'data-kind="journal" data-id="4"' in html and 'data-kind="transfer" data-id="7"' in html
    assert 'Reversed' in html
    assert 'data-bk-reverse-entry' not in out['readOnly']
    assert 'No manual journals or money moves' in out['empty']


def test_a_manager_who_can_draft_reversals_can_see_the_list(admin):
    manager, _ = staff(admin, 'fictional.jt.manager', 'manager')
    assert manager.get('/api/books/journals-and-transfers').status_code == 200


@pytest.mark.parametrize(("collection", "kind", "field", "reference"), [
    ("manual_journals", "finance_reverse_manual_journal", "manual_journal_id", "FICT-MJ-1"),
    ("transfers", "finance_reverse_transfer", "transfer_id", "FICT-TRF-1"),
])
def test_reversal_review_identifies_the_original_money_record(admin, collection, kind, field, reference):
    _setup(admin)
    original = admin.get('/api/books/journals-and-transfers').json()[collection][0]
    draft = write(admin, 'post', '/api/universal/proposals', {
        'kind': kind,
        'data': {field: original['id'], 'reason': 'Fictional duplicate recorded'},
        'evidence': 'Fictional reversal check',
    })
    assert draft.status_code == 200, draft.text
    ticket = admin.get(f'/api/tickets/{draft.json()["ticket_id"]}').json()
    review = ticket['items'][0]
    assert review['shared_review']
    assert reference in review['display_values'][field]
    assert str(original['id']) in review['display_values'][field]
    assert review['after'][field] == original['id']
    assert review['status'] == 'pending'
