"""Round 18: Books screens read the way people read (fictional data only).

Books printed dates as 2026-11-10 while the rest of the app shows 10 Nov 2026, and several drafts said only
"Bill draft #41 sent for approval." without saying that nothing is saved yet or where to find the draft."""
from __future__ import annotations

from tests.format_js import FORMAT_JS
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
APP = (STATIC / 'app.js').read_text(encoding='utf-8')
DAY_TEXT = next(line for line in APP.splitlines() if line.startswith('function dayText('))

HARNESS = """
const document = {addEventListener() {}};
const state = {user: {role: 'admin'}, bk: {}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '').replace(/"/g, '&quot;');
const formRequestKey = () => 'fictional-key';
const head = () => '';
const empty = () => '';
const pill = text => text;
const inr = value => `Rs ${value}`;
const api = async () => ({});
const notify = () => {};
""" + FORMAT_JS + "\n" + DAY_TEXT + "\n" + (STATIC / 'books.js').read_text(encoding='utf-8') + """
const bills = bkAllBillsHtml({bills: [{id: 4, kind: 'direct_bill', supplier_id: 2, supplier_name: 'Fictional Timber',
  invoice_number: 'FT-9', bill_date: '2026-11-10', due_date: '2026-12-01', status: 'Open', amount_paise: 100000,
  owed_paise: 100000}], counts: {Open: 1}, total: 1});
console.log(JSON.stringify({bills, sent: bkSent('The bill'), blank: dayText(''), odd: dayText('soon')}));
"""


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_books_lists_show_dates_people_read_and_drafts_say_where_they_wait():
    result = subprocess.run(['node', '-'], input=HARNESS, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert '<td>10 Nov 2026</td>' in out['bills'] and 'Due 1 Dec 2026' in out['bills']
    assert '2026-11-10' not in out['bills']
    assert out['sent'] == 'The bill sent for approval. It is not saved yet. Find it in Inbox → Waiting.'
    assert out['blank'] == '' and out['odd'] == 'soon'


def test_no_books_draft_message_is_only_a_ticket_number():
    for name in ('books.js', 'sales.js', 'reports.js'):
        text = (STATIC / name).read_text(encoding='utf-8')
        assert not re.search(r"draft #\$\{", text), name


def test_books_home_without_a_bank_offers_to_add_one():
    text = (STATIC / 'books.js').read_text(encoding='utf-8')
    assert 'No bank account registered' not in text
    assert 'data-sense-new="account">+ Add a bank account</button>' in text
