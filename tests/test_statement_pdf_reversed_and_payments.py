"""The client statement PDF marks a reversed invoice and lists the payments received (fictional data only).

Before this, the table design of the statement showed a reversed invoice with "Still owed 0.00", which reads to the
client as an invoice they paid, and it never listed the payments the client made, though Zoho's statement does and
the Sales screen already shows them."""
from __future__ import annotations

import pytest
from reportlab import rl_config

from studioos.pdf_branding import DEFAULT_BRAND
from studioos.pdf_templates import Look, render_client_statement

from .test_pdf_templates import text_of

DATA = {
    'as_of': '2026-05-01',
    'client': {'id': 1, 'name': 'Fictional Birch Studio', 'gstin': ''},
    'invoices': [
        {'id': 1, 'invoice_number': 'FICT-INV-OPEN', 'invoice_date': '2026-04-01', 'due_date': '2026-04-30',
         'total_paise': 1_180_000, 'owed_paise': 180_000, 'reversed': False},
        {'id': 2, 'invoice_number': 'FICT-INV-GONE', 'invoice_date': '2026-04-02', 'due_date': '2026-05-02',
         'total_paise': 590_000, 'owed_paise': 0, 'reversed': True},
    ],
    'payments': [{'id': 7, 'invoice_id': 1, 'invoice_number': 'FICT-INV-OPEN', 'receipt_date': '2026-04-20',
                  'reference': 'FICT-UTR-77', 'amount_paise': 1_000_000, 'tds_paise': 0}],
    'advances': [], 'credit_notes': [], 'receivable_paise': 180_000, 'unallocated_advance_paise': 0,
}


@pytest.fixture(autouse=True)
def _readable(monkeypatch):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)


def _pdf(design):
    return text_of(render_client_statement(DATA, Look(DEFAULT_BRAND, 'Fictional Co', '', 'client_statement', design=design)))


def test_the_table_statement_marks_a_reversed_invoice_and_lists_payments():
    body = _pdf('b')
    assert 'FICT-INV-GONE' in body and 'Reversed' in body
    assert 'PAYMENTS RECEIVED' in body and 'FICT-UTR-77' in body


def test_the_card_statement_lists_payments_received_too():
    body = _pdf('a')
    assert 'FICT-INV-GONE' not in body                 # only open invoices are shown in this design
    assert 'PAYMENTS RECEIVED' in body and 'FICT-UTR-77' in body
