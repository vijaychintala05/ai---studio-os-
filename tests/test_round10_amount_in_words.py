"""Round 10: invoices print the total in words, the Indian way. Fictional amounts only."""
from io import BytesIO

import pytest
from pypdf import PdfReader

from studioos.money_words import rupees_in_words
from studioos.pdf_templates import sample_data
from studioos.sales_invoices import render_sales_invoice_pdf


@pytest.mark.parametrize('paise, words', [
    (0, 'Indian Rupees Zero Only'),
    (100, 'Indian Rupees One Only'),
    (11_800_000, 'Indian Rupees One Lakh Eighteen Thousand Only'),
    (11_800_050, 'Indian Rupees One Lakh Eighteen Thousand and Fifty Paise Only'),
    (1_234_567_899, 'Indian Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight and Ninety Nine Paise Only'),
    (99_999_999_900, 'Indian Rupees Ninety Nine Crore Ninety Nine Lakh Ninety Nine Thousand Nine Hundred Ninety Nine Only'),
    (1_000_000_000_000, 'Indian Rupees One Thousand Crore Only'),
])
def test_rupees_in_words(paise, words):
    assert rupees_in_words(paise) == words


@pytest.mark.parametrize('design', ['a', 'b'])
def test_invoice_pdf_prints_total_in_words(design):
    data = sample_data('sales_invoice')
    pdf = render_sales_invoice_pdf(data, {'design': design})
    text = ' '.join(page.extract_text() for page in PdfReader(BytesIO(pdf)).pages)
    expected = rupees_in_words(data['total_paise'])
    assert ' '.join(expected.split()) in ' '.join(text.split())
