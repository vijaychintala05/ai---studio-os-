"""A reversed supplier bill is marked Reversed on the supplier page and the supplier statement PDF, not shown as
paid (fictional data only).

Before this, a reversed bill showed "Paid" on the supplier page and "Owed 0.00" on the statement, so a duplicate
bill that was undone read as one the studio had paid the supplier for."""
from __future__ import annotations

import pytest
from reportlab import rl_config

from studioos.pdf_branding import DEFAULT_BRAND
from studioos.pdf_templates import Look, render_statement

from .conftest import write
from .test_integrity_direct_bills import _bill
from .test_pdf_templates import text_of
from .test_v098_universal_accounting import save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def test_the_supplier_page_says_which_bills_were_reversed(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    _bill(admin, entity, vid, pid, cement, number='REV-KEEP')
    gone = _bill(admin, entity, vid, pid, cement, number='REV-GONE')
    r = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill', 'data': {'bill_id': gone, 'reason': 'Fictional duplicate bill'},
        'evidence': 'Fictional reversal'})
    assert r.status_code == 200, r.text
    save(admin, r.json())
    bills = {b['invoice_number']: b for b in admin.get(f'/api/books/parties/{vid}').json()['bills']}
    assert bills['REV-GONE']['reversed'] is True and bills['REV-GONE']['owed_paise'] == 0
    assert bills['REV-KEEP']['reversed'] is False


@pytest.mark.parametrize('design', ['a', 'b'])
def test_the_supplier_statement_pdf_marks_a_reversed_bill(monkeypatch, design):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)
    data = {'as_of': '2026-05-01', 'party': {'id': 3, 'name': 'Fictional Alder Works', 'kind': 'vendor'},
            'bills': [{'id': 1, 'invoice_number': 'FB-GONE', 'amount_paise': 590_000, 'paid_paise': 0,
                       'owed_paise': 0, 'reversed': True, 'due_date': '2026-05-10'}],
            'payments': [], 'owed_paise': 0, 'unallocated_advance_paise': 0, 'ageing': {}}
    body = text_of(render_statement(data, Look(DEFAULT_BRAND, 'Fictional Co', '', 'vendor_statement', design=design)))
    assert 'FB-GONE' in body and '(Reversed)' in body


def test_the_supplier_page_row_shows_reversed_not_paid():
    import json
    import subprocess

    from .test_books_render import BOOKS_SCRIPT
    from .format_js import FORMAT_JS
    script = """
const state = {user: {role: 'admin'}};
""" + FORMAT_JS + """
const document = {addEventListener() {}};
let render = () => {};
let switchView = () => {};
const esc = value => String(value ?? '');
const formRequestKey = () => 'fictional';
const head = () => '';
const empty = () => '';
const pill = text => text;
const inr = value => `Rs ${value}`;
""" + BOOKS_SCRIPT.read_text(encoding='utf-8') + """
console.log(JSON.stringify(bkPartyBillRow({id: 2, invoice_number: 'REV-GONE', amount_paise: 590000, paid_paise: 0,
  owed_paise: 0, reversed: true, direct_bill: true, bill_date: '2026-04-01'})));
"""
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    row = json.loads(result.stdout)
    assert 'Reversed' in row and 'Paid' not in row
