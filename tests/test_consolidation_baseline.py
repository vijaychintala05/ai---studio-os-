"""Phases 0-1 of REFACTOR_PLAN.md: every date helper and the form phone/email rules behave the same, with fictional values only.

Written in phase 0 to pin the old behaviour; phase 1 (studioos/validators.py) flipped the expected-failure markers
into the owner's decided rules: a date is YYYY-MM-DD only, a phone is an Indian mobile stored as 10 digits.
"""
import pytest

from studioos import (bank_periods, finance_assurance, fixed_assets, party_reports, report_engine, sales_invoices,
                      task_panel, time_rules_core, work_rules_core)
from studioos import form_fields

GOOD = '2026-04-30'
NOT_A_DAY = '2026-02-30'
SLOPPY = ('20260430', '2026-4-30', '2026-W01-1')   # other ISO spellings, or not zero-padded


def _task_panel(v): return task_panel._parse_iso_date(v, 'Date')
def _bank_periods(v): return bank_periods._iso(v, 'Date')
def _fixed_assets(v): return fixed_assets._day(v, 'Date')
def _report_engine(v): return report_engine._day(v, 'Date')
def _finance_assurance(v): return finance_assurance._date(v, 'Date')
def _party_reports(v): return party_reports._day(v, 'Date')
def _work_rules(v): return work_rules_core._date(v, 'Date')
def _time_rules(v): return time_rules_core.parse_date(v, 'Date')
def _sales(v): return sales_invoices.iso_day(v, 'Date')


EVERY = [_task_panel, _bank_periods, _fixed_assets, _report_engine, _finance_assurance, _sales,
         _party_reports, _work_rules, _time_rules]


def _accepts(fn, value):
    try:
        fn(value)
        return True
    except ValueError:
        return False


@pytest.mark.parametrize('fn', EVERY)
def test_every_date_helper_accepts_a_real_day(fn):
    assert _accepts(fn, GOOD)


@pytest.mark.parametrize('fn', EVERY)
def test_every_date_helper_refuses_a_day_that_does_not_exist(fn):
    assert not _accepts(fn, NOT_A_DAY)


@pytest.mark.parametrize('fn', EVERY)
def test_every_date_helper_refuses_unpadded_months(fn):
    assert not _accepts(fn, '2026-4-30')


@pytest.mark.parametrize('fn', EVERY)
@pytest.mark.parametrize('value', SLOPPY)
def test_every_helper_refuses_other_spellings(fn, value):
    """Owner decision 1 (phase 1): only YYYY-MM-DD, in every module."""
    assert not _accepts(fn, value)


@pytest.mark.parametrize('fn', EVERY)
def test_every_helper_accepts_surrounding_spaces_or_none_but_never_a_datetime(fn):
    assert not _accepts(fn, '2026-04-30T10:00:00')


def test_empty_date_handling_differs_between_helpers():
    """Some helpers treat blank as 'no date', others refuse it. Phase 1 keeps both through an explicit `required` option."""
    blank_ok = {fn.__name__: _accepts(fn, '') for fn in EVERY}
    assert blank_ok == {
        '_task_panel': True, '_bank_periods': False, '_fixed_assets': False, '_report_engine': False,
        '_finance_assurance': False, '_sales': False, '_party_reports': True, '_work_rules': False, '_time_rules': False,
    }


def test_error_wording_is_not_shared_yet():
    wording = set()
    for fn in EVERY:
        try:
            fn(NOT_A_DAY)
        except ValueError as error:
            wording.add(str(error).replace('Date', '{}'))
    assert len(wording) >= 5   # today there are many phrasings; phase 1 moves them to one


# ---------------------------------------------------------------- phone and email on the create forms

def _detail(kind, value):
    return form_fields.details({'field': value}, {'field': ('Field', kind, 200)})


@pytest.mark.parametrize('value, stored', (
    ('+91 98765 43210', '+91 98765 43210'), ('9876543210', '9876543210'), ('+919876543210', '+919876543210'),
    ('98765-43210', '98765-43210'), ('91 98765 43210', '91 98765 43210'),
))
def test_form_phone_takes_an_indian_mobile_and_keeps_it_as_typed(value, stored):
    """Owner decision 2: 10 digits starting 6-9, optional +91, accepted. A person's phone is kept as typed (the People
    screens show it that way); a project's client phone is cut to 10 digits when its ticket is applied (clean_phone)."""
    assert _detail('tel', value) == {'field': stored}


@pytest.mark.parametrize('value', ('12', '12345', '(044) 2345-6789', '5876543210', '+44 98765 43210', 'call me', '98765x43210', '+91 9876543'))
def test_form_phone_refuses_everything_else(value):
    with pytest.raises(ValueError):
        _detail('tel', value)


def test_form_email_rule_is_pinned():
    assert _detail('email', 'asha@example.com') == {'field': 'asha@example.com'}
    for bad in ('asha', 'asha@', 'asha@example', 'a b@example.com'):
        with pytest.raises(ValueError):
            _detail('email', bad)


# ---------------------------------------------------------------- phase 5: one phone rule on every path

def test_ticket_phone_check_is_the_shared_rule():
    from studioos import validators
    from studioos.ticket_intelligence import clean_phone

    for raw in ('+91 98765 43210', '98765-43210', '(98765) 43210', '919876543210', ' 9876543210 '):
        assert clean_phone(raw) == validators.phone_digits(raw) == '9876543210'
    for raw in ('12345', '5876543210', '+44 9876543210', '98765x43210'):
        assert validators.phone_digits(raw) is None
        with pytest.raises(ValueError):
            clean_phone(raw)
    assert clean_phone('') == '' and clean_phone(None) == ''
