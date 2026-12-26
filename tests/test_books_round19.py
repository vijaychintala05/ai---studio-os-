"""Round 19: daily Books paths say what each entry is and start where people expect (fictional data only).

Bank matching listed entries as "Book entry #41" with no date, decided "Un-matched" from only the first 50 matches,
and its messages named a "change request #N" without saying where it waits. A new invoice always started on Net 30
even when the client's record says otherwise (the bill form already used the supplier's own terms). GSTR-1 printed
its dates as 2026-11-10."""
from __future__ import annotations

from tests.format_js import FORMAT_JS
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.db import FinanceBankReconciliation, SessionLocal

from .conftest import write
from .test_m2_bank_feed import evidence_doc
from .test_m2_bill_form import _setup_company_and_vendor
from .test_v098_universal_accounting import save

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _ok(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200


def test_bank_lists_say_what_each_entry_is_and_when(admin, tmp_path, monkeypatch):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    bank_id = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    _ok(admin, write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-R19-1', 'bill_date': '2026-11-10',
        'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': 50_000,
        'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional item', 'amount_paise': 50_000}]}))
    due = admin.get('/api/books/bills-due').json()
    bill_id = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]['bill_id']
    bank_acc = next(a['id'] for a in due['paying_accounts'][str(entity_id)] if a['bank_id'] == bank_id)
    _ok(admin, write(admin, 'post', '/api/books/pay-selected', {
        'entity_id': entity_id, 'paid_through_id': bank_acc, 'payment_date': '2026-11-12',
        'payment_reference': 'UTR-R19-1', 'items': [{'kind': 'direct_bill', 'bill_id': bill_id, 'amount_paise': 50_000}]}))

    uncleared = admin.get(f'/api/books/banks/{bank_id}/brs').json()['uncleared_payments']
    assert [x['what'] for x in uncleared] == ['Supplier bill payment']

    _ok(admin, write(admin, 'post', f'/api/books/bank-feed/{bank_id}/import-csv', {
        'csv_text': 'Date,Reference,Debit,Credit\n2026-11-12,UTR-R19-1,500.00,\n',
        'evidence_document_id': evidence_doc(tmp_path, monkeypatch)}))
    line = admin.get(f'/api/books/bank-feed/{bank_id}').json()['uncategorised'][0]
    _ok(admin, write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reconcile_bank', 'evidence': 'Fictional bank match',
        'data': {'statement_line_id': line['id'], 'journal_id': line['match_suggestions'][0]['journal_id']}}))
    match = admin.get(f'/api/finance-ledger/bank-reconciliations/{bank_id}').json()['matches'][0]
    assert (match['what'], match['booking_date'], match['unmatched']) == ('Supplier bill payment', '2026-11-12', False)

    with SessionLocal() as db:
        rec_id = db.query(FinanceBankReconciliation).one().id
    _ok(admin, write(admin, 'post', '/api/books/bank-unreconcile', {'reconciliation_id': rec_id, 'reason': 'Fictional wrong match'}))
    assert admin.get(f'/api/finance-ledger/bank-reconciliations/{bank_id}').json()['matches'][0]['unmatched'] is True


def test_invoice_form_gets_each_clients_payment_terms(admin):
    draft = write(admin, 'post', '/api/tickets/proposals', {'kind': 'create_client', 'evidence': 'Fictional client',
                  'data': {'name': 'Fictional Lake House Client', 'payment_terms_days': 15}})
    assert draft.status_code == 200, draft.text
    client_id = save(admin, draft.json())['id']
    clients = admin.get('/api/sales/options').json()['clients']
    assert next(c for c in clients if c['id'] == client_id)['payment_terms_days'] == 15


def _fn(src: str, name: str) -> str:
    start = src.index(f'function {name}(')
    return src[start:src.index('\n}\n', start) + 2]


SALES = (STATIC / 'sales.js').read_text(encoding='utf-8')
BANK = (STATIC / 'bankfeed.js').read_text(encoding='utf-8')
APP = (STATIC / 'app.js').read_text(encoding='utf-8')
def _harness() -> str:
    return (
    "const esc = v => String(v ?? '').replace(/\"/g, '&quot;'); const pill = (t, tone) => `[${t}]`;\n"
    "const bfAmountHtml = p => `Rs ${p}`; const money = p => `Rs ${p}`; const bfRs = p => `Rs ${p}`;\n"
    + next(line for line in APP.splitlines() if line.startswith('function dayText(')) + "\nconst bfDay = dayText;\n"
    + SALES[SALES.index('const salesOption '):SALES.index('const salesOptions ')]
    + FORMAT_JS + "\nconst salesAddDays = addDaysIso;\n"   # salesAddDays is now the shared helper from format.js
    + "\n".join(_fn(SALES, n) for n in ('salesClientTerms', 'salesTermsChoices', 'salesApplyClientTerms')) + "\n"
    + "\n".join(_fn(BANK, n) for n in ('bfEntry', 'bfWordsHtml', 'bfMatchedHtml', 'bfStatementHtml')) + """
const state = {bf: {feed: {reconciliations: []},
  matched: {has_more: false, matches: [{id: 3, journal_id: 41, statement_reference: 'UTR-1', signed_amount_paise: -50000,
    booking_date: '2026-11-12', what: 'Supplier bill payment', unmatched: true}]},
  statement: {has_more: false, lines: [{id: 9, booking_date: '2026-11-12', statement_reference: 'UTR-1',
    signed_amount_paise: -50000, matched_journal_id: 41, matched: true}]}}};
const termsSelect = {value: '30', innerHTML: '', get options() { return [0, 7, 15, 30, 45, 60].map(d => ({value: String(d)})); }};
const form = {elements: {client_id: {value: '5'}, payment_terms_days: termsSelect, date: {value: '2026-12-01'}, until: {value: '2026-12-31'}}};
salesApplyClientTerms(form, {options: {clients: [{id: 5, payment_terms_days: 15}]}});
const odd = {value: '30', innerHTML: '', options: [{value: '30'}]};
const form2 = {elements: {client_id: {value: '6'}, payment_terms_days: odd, date: {value: '2026-12-01'}, until: {value: ''}}};
salesApplyClientTerms(form2, {options: {clients: [{id: 6, payment_terms_days: 10}]}});
console.log(JSON.stringify({matched: bfMatchedHtml(), statement: bfStatementHtml(), terms: termsSelect.value,
  due: form.elements.until.value, oddHtml: odd.innerHTML, oddDue: form2.elements.until.value,
  noTerms: salesClientTerms({}), choices: salesTermsChoices(30).length}));
""")


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_bank_screens_and_invoice_terms_in_the_browser_code():
    result = subprocess.run(['node', '-'], input=_harness(), capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert '<td>12 Nov 2026</td>' in out['matched'] and 'Supplier bill payment' in out['matched']
    assert '[Un-matched]' in out['matched'] and 'Book entry #' not in out['matched']
    assert '[Matched]' in out['statement'] and 'Book entry #' not in out['statement']
    assert (out['terms'], out['due']) == ('15', '2026-12-16')
    assert 'Net 10' in out['oddHtml'] and out['oddDue'] == '2026-12-11'
    assert out['noTerms'] == 30 and out['choices'] == 6


def test_bank_and_gst_screens_use_plain_words_and_dates():
    assert not re.search(r'change request #', BANK)
    assert BANK.count('Find it in Inbox → Waiting.') == 5
    assert '<td>${esc(rpDay(x[date]))}</td>' in (STATIC / 'reports.js').read_text(encoding='utf-8')


def test_bill_form_and_party_pages_use_plain_words():
    books = (STATIC / 'books.js').read_text(encoding='utf-8')
    for jargon in ('Asset/COGS', 'unallocated retainers', 'unallocated advances', 'open receivable'):
        assert jargon not in books
    assert 'paid in advance, not yet used on an invoice' in books and 'paid in advance, not yet used on a bill' in books
