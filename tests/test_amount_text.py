"""Phase 2 of REFACTOR_PLAN.md: one strict amount reader (owner decision 4: more than two decimals is refused, never rounded)."""
from decimal import Decimal

import pytest

from studioos import bank_feed, bank_formats, bookkeeping_find, gst_recon
from studioos.amount_text import AmountError, paise_from_digits


@pytest.mark.parametrize('text, paise', (
    ('0', 0), ('12', 1200), ('1,250.5', 125050), ('1,25,000.00', 12500000), ('0.05', 5), (' 7.25 ', 725),
    (1250, 125000), (Decimal('3.1'), 310), (1234.5, 123450),
))
def test_reads_plain_amounts(text, paise):
    assert paise_from_digits(text) == paise


@pytest.mark.parametrize('text, reason', (
    ('12.345', 'decimals'), (0.1 + 0.2, 'decimals'), ('1e2', 'format'), ('NaN', 'format'), ('', 'format'), ('12.', 'format'),
    ('abc', 'format'), (None, 'format'), (True, 'format'), ('-5', 'negative'), ('9' * 20, 'size'),
))
def test_refuses_everything_else(text, reason):
    with pytest.raises(AmountError) as error:
        paise_from_digits(text)
    assert error.value.reason == reason


def test_negative_only_when_allowed():
    assert paise_from_digits('-12.50', allow_negative=True) == -1250
    assert paise_from_digits('-0', allow_negative=True) == 0


def test_bank_file_amounts_refuse_extra_decimals_and_exponents():
    assert bank_formats._paise('1,250.50') == 125050
    assert bank_formats._paise('-45.5') == -4550
    for bad in ('10.999', '1e3', 'NaN', 'ten'):
        with pytest.raises(ValueError):
            bank_formats._paise(bad)


def test_gstr_amounts_no_longer_round_silently():
    assert gst_recon._paise('1,234.5') == 123450 and gst_recon._paise(None) == 0 and gst_recon._paise('') == 0
    with pytest.raises(ValueError, match='more than two decimals'):
        gst_recon._paise('10.005')
    with pytest.raises(ValueError, match='negative'):
        gst_recon._paise('-1')


def test_statement_csv_marks_still_work():
    assert bank_feed._parse_rupees_to_paise('1,250.00 Cr') == 125000
    assert bank_feed._parse_rupees_to_paise('500.00 Dr') == -50000
    assert bank_feed._parse_rupees_to_paise('(75.5)') == -7550
    assert bank_feed._parse_rupees_to_paise('₹ 10') == 1000
    with pytest.raises(ValueError):
        bank_feed._parse_rupees_to_paise('10.123')


def test_amount_search_still_reads_an_exact_amount():
    assert bookkeeping_find.parse_amount_query('₹1,25,000.50') == 12500050
    assert bookkeeping_find.parse_amount_query('500') == 50000
    assert bookkeeping_find.parse_amount_query('INV-12') is None
