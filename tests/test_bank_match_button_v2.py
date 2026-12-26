"""Round 19: the bank screen's Match and Un-match buttons use bank matching version 2 (fictional data only).

The old one-to-one matching refused to match a statement line or entry again after an un-match was approved, so a
wrong match could be undone but never put right. Matching version 2 (from the chart of accounts work) already allows
it with no database change, so the bank screen now drafts its matches there, lists them, and undoes them there.
The places that ask "is this matched" also stop treating an undone old match as matched."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from studioos.db import FinanceBankMatch, FinanceBankReconciliation, FinanceBankUnmatch, SessionLocal

from .conftest import write
from .test_bank_reconciliation_batch import prepared

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
APPROVE = {'confirmed': [], 'note': 'Fictional review'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    saved = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', APPROVE)
    assert saved.status_code == 200, saved.text
    return saved


def _matched_list(admin, bank):
    return admin.get(f'/api/finance-ledger/bank-reconciliations/{bank}').json()


def test_ticked_pairs_are_one_change_request_with_one_new_match_each(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    r = write(admin, 'post', '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': pairs, 'request_key': 'fx-pairs-1'})
    assert r.status_code == 200, r.text
    assert r.json()['to_review'] == 2
    items = admin.get(f'/api/tickets/{r.json()["ticket_id"]}').json()['items']
    assert [i['item_type'] for i in items] == ['finance_bank_match', 'finance_bank_match']
    again = write(admin, 'post', '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': pairs, 'request_key': 'fx-pairs-1'})
    assert again.json()['ticket_id'] == r.json()['ticket_id']          # a double tap gives back the same request
    twice = write(admin, 'post', '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': [pairs[0], pairs[0]]})
    assert twice.status_code == 422
    _approve(admin, r)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceBankMatch)) == 2
        assert db.scalar(select(func.count()).select_from(FinanceBankReconciliation)) == 0
    lines = admin.get(f'/api/finance-ledger/bank-statement-lines/{bank}').json()['lines']
    assert all(l['matched'] for l in lines)
    shown = _matched_list(admin, bank)
    assert shown['total'] == 2 and {m['statement_line_id'] for m in shown['matches']} == {p['statement_line_id'] for p in pairs}
    assert all(m['match_id'] and m['journal_ids'] and m['unmatched'] is False for m in shown['matches'])
    book = admin.get(f'/api/finance-ledger/bank-book/{bank}').json()['movements']
    assert {m['journal_id'] for m in book if m['bank_reconciled']} == {p['journal_id'] for p in pairs}


def test_a_line_undone_on_the_old_matching_can_be_matched_again(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    _approve(admin, write(admin, 'post', f'/api/finance-ledger/banks/{bank}/reconciliation-draft', {'matches': pairs[:1]}))
    with SessionLocal() as db:
        rec_id = db.scalar(select(FinanceBankReconciliation.id))
    _approve(admin, write(admin, 'post', '/api/books/bank-unreconcile', {'reconciliation_id': rec_id, 'reason': 'Fictional wrong match'}))
    line = next(l for l in admin.get(f'/api/finance-ledger/bank-statement-lines/{bank}').json()['lines']
                if l['id'] == pairs[0]['statement_line_id'])
    assert line['matched'] is False                                      # the screen must not call it matched
    _approve(admin, write(admin, 'post', '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': pairs[:1]}))
    shown = _matched_list(admin, bank)['matches']
    assert [m['unmatched'] for m in shown] == [True, False]              # the old undone match, then the new one


def test_unmatch_of_a_new_match_frees_the_line_and_shows_as_undone(admin, tmp_path, monkeypatch):
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    _approve(admin, write(admin, 'post', '/api/books/bank-matches/pairs', {'bank_id': bank, 'matches': pairs[:1]}))
    mid = _matched_list(admin, bank)['matches'][0]['match_id']
    _approve(admin, write(admin, 'post', '/api/books/bank-matches/undo', {'match_id': mid, 'reason': 'Fictional wrong match'}))
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceBankUnmatch)) == 1
    assert _matched_list(admin, bank)['matches'][0]['unmatched'] is True
    feed = admin.get(f'/api/books/bank-feed/{bank}').json()['uncategorised']
    assert pairs[0]['statement_line_id'] in {l['id'] for l in feed}


def test_old_undone_matches_do_not_count_as_matched_for_notices_or_reversals(admin, tmp_path, monkeypatch):
    import datetime as dt
    from studioos.business_notices import bank_lines_unmatched
    from studioos.bank_matching import matched_journal_ids
    bank, pairs, _ = prepared(admin, tmp_path, monkeypatch)
    _approve(admin, write(admin, 'post', f'/api/finance-ledger/banks/{bank}/reconciliation-draft', {'matches': pairs}))
    with SessionLocal() as db:
        rec_id = db.scalar(select(FinanceBankReconciliation.id).order_by(FinanceBankReconciliation.id))
    _approve(admin, write(admin, 'post', '/api/books/bank-unreconcile', {'reconciliation_id': rec_id, 'reason': 'Fictional wrong match'}))
    with SessionLocal() as db:
        assert bank_lines_unmatched(db, dt.date(2026, 12, 13)) >= 1        # the freed line is open again
    src = (Path(__file__).resolve().parents[1] / 'studioos' / 'books_routes.py').read_text(encoding='utf-8')
    assert 'matched_ids = matched_journal_ids(db)' in src
    with SessionLocal() as db:
        assert pairs[0]['journal_id'] not in matched_journal_ids(db)


def _fn(src: str, name: str) -> str:
    start = src.index(f'function {name}(')
    if src[start - 6:start] == 'async ':
        start -= 6
    return src[start:src.index('\n}\n', start) + 2]


BANK = (STATIC / 'bankfeed.js').read_text(encoding='utf-8')
APP = (STATIC / 'app.js').read_text(encoding='utf-8')


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_match_and_unmatch_buttons_post_to_the_new_matching():
    script = (
        "const esc = v => String(v ?? ''); const pill = (t) => `[${t}]`; const bfAmountHtml = p => `Rs ${p}`;\n"
        "const bfDay = d => String(d ?? ''); const calls = []; let reason = 'Fictional wrong match';\n"
        "const api = async (url, opts) => { calls.push([url, JSON.parse(opts?.body || 'null')]); return {ticket_id: 7, to_review: 1}; };\n"
        "const notify = m => calls.push(['notify', m]); const bfReview = () => {}; const refresh = () => {};\n"
        "const askText = async () => reason; const bfKey = () => 'k'; const bfLoadTab = async () => {};\n"
        "const hasFinance = () => true;\n"
        + "\n".join(_fn(BANK, n) for n in ('bfEntry', 'bfWordsHtml', 'bfDraftMatches', 'bfUnmatch', 'bfMatchedHtml', 'bfStatementHtml'))
        + "\n" + _fn(APP, 'bankBatchReview') + """
const state = {bf: {bankId: 51, picked: {11: 31}, feed: {reconciliations: []},
  matched: {has_more: false, matches: [
    {id: null, match_id: 4, journal_ids: [31, 32], statement_reference: 'UTR-2', signed_amount_paise: -100, what: 'Expense', unmatched: false},
    {id: 8, journal_id: 29, statement_reference: 'UTR-1', signed_amount_paise: -50, what: 'Expense', unmatched: false}]},
  statement: {has_more: false, lines: [{id: 1, matched: false, matched_journal_id: 29}, {id: 2, matched: true}]}}};
(async () => {
  await bfDraftMatches();
  await bfUnmatch(null, '4');
  await bfUnmatch('8');
  const batch = bankBatchReview({status: 'draft', can_approve: true, id: 9, items: [{item_type: 'finance_bank_match', status: 'pending'}]});
  console.log(JSON.stringify({calls, matched: bfMatchedHtml(), statement: bfStatementHtml(), batch}));
})();
""")
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    posts = [c for c in out['calls'] if c[0] != 'notify']
    assert posts[0] == ['/api/books/bank-matches/pairs', {'bank_id': 51, 'matches': [{'statement_line_id': 11, 'journal_id': 31}], 'request_key': 'k'}]
    assert posts[1] == ['/api/books/bank-matches/undo', {'match_id': 4, 'reason': 'Fictional wrong match', 'request_key': 'k'}]
    assert posts[2][0] == '/api/books/bank-unreconcile' and posts[2][1]['reconciliation_id'] == 8
    assert 'data-match="4"' in out['matched'] and '#31, #32' in out['matched'] and 'data-id="8"' in out['matched']
    assert out['statement'].count('[Matched]') == 1 and out['statement'].count('[To match]') == 1
    assert 'Approve and save bank matches' in out['batch']
