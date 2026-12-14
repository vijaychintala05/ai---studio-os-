"""Phase 0 of REFACTOR_PLAN.md: pin what the duplicated date and phone rules do today, using fictional values only.

Two kinds of test live here:
- plain tests pin today's behaviour, so the later consolidation cannot change it by accident;
- `xfail(strict=True)` tests state the owner's decided rule (dates must be written YYYY-MM-DD, never 20260430).
  They fail today. When phase 1 makes every helper strict, strict mode fails them until the marker is removed there.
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


STRICT = [_task_panel, _bank_periods, _fixed_assets, _report_engine, _finance_assurance, _sales]
LENIENT = [_party_reports, _work_rules, _time_rules]   # call date.fromisoformat with no round-trip check
EVERY = STRICT + LENIENT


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


@pytest.mark.parametrize('fn', STRICT)
@pytest.mark.parametrize('value', SLOPPY)
def test_strict_helpers_refuse_other_spellings(fn, value):
    assert not _accepts(fn, value)


@pytest.mark.xfail(strict=True, reason='owner decision 1: refuse 20260430 and week dates everywhere (phase 1 removes this marker)')
@pytest.mark.parametrize('fn', LENIENT)
@pytest.mark.parametrize('value', ('20260430', '2026-W01-1'))
def test_lenient_helpers_should_refuse_other_spellings(fn, value):
    assert not _accepts(fn, value)


@pytest.mark.parametrize('fn', LENIENT)
def test_lenient_helpers_today_accept_compact_dates(fn):
    """Pins the gap, so it is visible in the test list. Delete this test in phase 1 together with the xfail above."""
    assert _accepts(fn, '20260430')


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


@pytest.mark.parametrize('value', ('+91 98765 43210', '9876543210', '(044) 2345-6789', '12'))
def test_form_phone_today_accepts_digits_with_punctuation(value):
    assert _detail('tel', value) == {'field': value}


@pytest.mark.parametrize('value', ('call me', '98765x43210'))
def test_form_phone_today_refuses_letters(value):
    with pytest.raises(ValueError):
        _detail('tel', value)


@pytest.mark.xfail(strict=True, reason='owner decision 2: Indian mobile, 10 digits, optional +91 (phase 1 removes this marker)')
@pytest.mark.parametrize('value', ('12', '(044) 2345-6789', '12345'))
def test_form_phone_should_need_an_indian_mobile_number(value):
    with pytest.raises(ValueError):
        _detail('tel', value)


@pytest.mark.parametrize('value', ('+91 98765 43210', '9876543210', '+919876543210', '98765-43210'))
def test_form_phone_must_keep_accepting_real_mobiles(value):
    """The decided rule still accepts these, so this must pass before and after phase 1."""
    assert _detail('tel', value) == {'field': value}


def test_form_email_rule_is_pinned():
    assert _detail('email', 'asha@example.com') == {'field': 'asha@example.com'}
    for bad in ('asha', 'asha@', 'asha@example', 'a b@example.com'):
        with pytest.raises(ValueError):
            _detail('email', bad)
