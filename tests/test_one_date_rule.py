"""One rule for typed dates: a day is written YYYY-MM-DD and nothing else (REFACTOR_PLAN.md section 6).

Python 3.11+ `date.fromisoformat` also takes 20260430 and week dates such as 2026-W18-4. These entry points used
to accept them, so the same date was accepted here and refused on other screens. Fictional data only."""
import datetime as dt

import pytest

from studioos import chart_of_accounts as coa
from studioos import expense_tools, graph_core
from studioos import universal_engine as ue

ODD_FORMS = ['20260430', '2026-W18-4', '2026W184', '2026-120']


@pytest.mark.parametrize('text', ODD_FORMS)
def test_chart_date_slot_refuses_odd_forms(text):
    with pytest.raises(ValueError):
        coa.coerce_slot('date', text)


def test_chart_date_slot_still_takes_a_real_day():
    assert coa.coerce_slot('date', '2026-04-30') == '2026-04-30'


@pytest.mark.parametrize('text', ODD_FORMS)
def test_chat_query_date_refuses_odd_forms(text):
    with pytest.raises(graph_core.GraphError):
        graph_core.resolve_date(text, dt.date(2026, 5, 1))


def test_chat_query_date_still_takes_a_real_day_and_relative_words():
    today = dt.date(2026, 5, 1)
    assert graph_core.resolve_date('2026-04-30', today) == '2026-04-30'
    assert graph_core.resolve_date('today-1', today) == '2026-04-30'


@pytest.mark.parametrize('text', ODD_FORMS)
def test_record_type_date_field_refuses_odd_forms(text):
    fields = [{'name': 'due', 'type': 'date'}]
    with pytest.raises(ValueError):
        ue.normalize_values(fields, {'due': text})


def test_record_type_date_field_still_takes_a_real_day():
    fields = [{'name': 'due', 'type': 'date'}]
    assert ue.normalize_values(fields, {'due': '2026-04-30'})['due'] == '2026-04-30'


@pytest.mark.parametrize('text', ODD_FORMS)
def test_expense_csv_refuses_odd_dates(text):
    with pytest.raises(ValueError):
        expense_tools.parse_csv(f'date,amount\n{text},100\n')


def test_expense_csv_still_takes_a_real_day():
    rows = expense_tools.parse_csv('date,amount\n2026-04-30,100\n')
    assert len(rows) == 1
