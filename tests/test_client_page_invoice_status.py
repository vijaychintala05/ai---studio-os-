"""A client's contact page in Books says which invoices were reversed, paid or still owed, and lists the payments
received (fictional data only).

Before this, a reversed invoice showed "Still owed ₹0.00" with no mark, so it read as paid, and the page had no
payments, PDF or details for an invoice. The server already sends each invoice's reversed flag and the payments."""
from __future__ import annotations

from tests.format_js import FORMAT_JS
import json
import shutil
import subprocess
from pathlib import Path

import pytest

BOOKS_SCRIPT = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js'

HARNESS = """
const document = {addEventListener() {}};
const state = {user: {role: 'admin'}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '');
const formRequestKey = () => 'fictional';
const head = () => '';
const empty = () => '';
const pill = (text, tone) => `[${text}|${tone}]`;
const inr = value => `Rs ${value}`;
""" + FORMAT_JS + "\n" + BOOKS_SCRIPT.read_text(encoding='utf-8') + """
state.bk.partyId = 9;
state.bk.party = {party: {id: 9, name: 'Fictional Client', kind: 'client'}, amounts: true, projects: [],
  client_statement: {receivable_paise: 50000, unallocated_advance_paise: 0, advances: [],
    credit_notes: [{id: 4, note_number: 'CN-FICT', note_date: '2026-11-03', total_paise: 1000, reason: 'Fictional discount'}],
    invoices: [
      {id: 1, invoice_number: 'INV-REV', invoice_date: '2026-11-01', due_date: '2026-11-30', total_paise: 90000, owed_paise: 0, reversed: true},
      {id: 2, invoice_number: 'INV-PAID', invoice_date: '2026-11-02', due_date: '2026-11-30', total_paise: 40000, owed_paise: 0, reversed: false},
      {id: 3, invoice_number: 'INV-PART', invoice_date: '2026-11-03', due_date: '2026-11-30', total_paise: 80000, owed_paise: 50000, reversed: false}],
    payments: [{id: 7, invoice_id: 3, invoice_number: 'INV-PART', receipt_date: '2026-11-05', reference: 'UTR-FICT', amount_paise: 27000, tds_paise: 3000}]}};
console.log(JSON.stringify(bkPartyView()));
"""


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_client_page_marks_reversed_invoices_and_lists_payments():
    result = subprocess.run(['node', '-'], input=HARNESS, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    page = json.loads(result.stdout)
    rows = {num: page.split(num, 1)[1].split('</tr>', 1)[0] for num in ('INV-REV', 'INV-PAID', 'INV-PART')}
    assert '[Reversed|gray]' in rows['INV-REV'] and '[Paid|' not in rows['INV-REV']
    assert '[Paid|good]' in rows['INV-PAID']
    assert '[Part-paid|warn]' in rows['INV-PART']
    assert 'data-dp-kind="invoice" data-dp-id="3"' in page and '/api/sales/invoices/3/pdf' in page
    assert 'Payments received' in page and 'UTR-FICT' in page
    assert '/api/sales/credit-notes/4/pdf' in page and 'Fictional discount' in page
