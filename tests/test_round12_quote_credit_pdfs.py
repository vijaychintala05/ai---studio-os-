"""Round 12: quotes and credit notes read like Zoho's (fictional data only).

- Quotes and credit notes print the total in words, as invoices do since round 10.
- A credit note not tied to an invoice said it "reduces the amount payable on the invoice named above".
- Credit note design B printed the internal journal and approval ticket numbers on a document sent to the client.
"""
import pytest
from reportlab import rl_config

from studioos.money_words import rupees_in_words
from studioos.pdf_templates import Look, render_credit_note, render_quote, sample_data

from .test_pdf_templates import text_of


@pytest.fixture(autouse=True)
def _readable(monkeypatch):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)


def _look(doc, design):
    return Look({}, 'Fictional Studio', '', doc, design=design)


@pytest.mark.parametrize('design', ['a', 'b'])
def test_quote_prints_total_in_words(design):
    data = sample_data('quote')
    text = text_of(render_quote(data, _look('quote', design)))
    assert 'TOTAL IN WORDS' in text and rupees_in_words(data['total_paise']) in text


@pytest.mark.parametrize('design', ['a', 'b'])
def test_credit_note_prints_total_in_words(design):
    data = sample_data('credit_note')
    text = text_of(render_credit_note(data, _look('credit_note', design)))
    assert 'TOTAL IN WORDS' in text and rupees_in_words(data['total_paise']) in text


@pytest.mark.parametrize('design', ['a', 'b'])
def test_a_credit_note_without_an_invoice_says_it_credits_the_account(design):
    data = {**sample_data('credit_note'), 'invoice_number': None, 'invoice_date': None, 'invoice_total_paise': None,
            'balance_before_paise': None, 'balance_after_paise': None}
    text = text_of(render_credit_note(data, _look('credit_note', design)))
    assert 'invoice named above' not in text
    assert "lowers the balance on the client's account" in text


def test_credit_note_b_keeps_internal_numbers_off_the_client_copy():
    text = text_of(render_credit_note(sample_data('credit_note'), _look('credit_note', 'b')))
    assert 'Approval ticket' not in text and 'ACCOUNTING REFERENCES' not in text.upper()
