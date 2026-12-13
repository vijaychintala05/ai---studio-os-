"""Plan 18.3: filter reports by account or contact, and choose and order columns. Fictional data."""
import pytest
from studioos.report_engine import apply_columns, _column_list
from tests.conftest import write
from tests.test_finance_expense import expense_data
from tests.test_money_document_dates import draft
from tests.test_v098_universal_accounting import finance_setup, save


def test_apply_columns_orders_hides_and_keeps_totals():
    data = {'rows': [{'a': 1, 'b': 2, 'c': 3}], 'total_paise': 9, 'report': {'k': 1}, 'groups': {'x': [{'a': 1, 'z': 5}], 'y': [{'q': 1}]}}
    out = apply_columns(data, ['c', 'a'])
    assert list(out['rows'][0]) == ['c', 'a'] and out['total_paise'] == 9 and out['report'] == {'k': 1}
    assert out['groups']['x'] == [{'a': 1}] and out['groups']['y'] == [{'q': 1}]   # a table with none of the columns is left alone
    assert _column_list('a, b') == ['a', 'b'] and _column_list('') is None
    for bad in ('a,a', 'A', 'a;drop', ','.join(f'c{i}' for i in range(41))):
        with pytest.raises(ValueError):
            _column_list(bad)


def test_filter_by_account_and_contact_and_columns_over_http(admin):
    company = finance_setup(admin)
    base = expense_data(admin, company, amount_paise=12_345)
    first = save(admin, draft(admin, 'finance_expense', base).json())
    ent = company
    url = f'/api/books/reports/run?entity_id={ent}&date_from=2026-01-01&date_to=2026-12-31'
    full = admin.get(url + '&kind=expense_details').json()
    assert full['expenses'] and 'note' in full['expenses'][0]
    vendor = full['expenses'][0]['vendor_id']
    mine = admin.get(url + f'&kind=expense_details&party_id={vendor}').json()
    assert len(mine['expenses']) == len(full['expenses'])
    none = admin.get(url + '&kind=expense_details&party_id=999999').json()
    assert none['expenses'] == []
    cut = admin.get(url + '&kind=expense_details&columns=amount_paise,date').json()
    assert list(cut['expenses'][0]) == ['amount_paise', 'date'] and cut['total_paise'] == full['total_paise']
    assert admin.get(url + '&kind=expense_details&columns=NOT+OK').status_code == 422
    assert admin.get(url + '&kind=trial_balance&party_id=1').status_code == 422
    db_ = admin.get(url + f'&kind=day_book&party_id=999999').json()
    assert db_['journals'] == []
    assert admin.get(url + '&kind=day_book').json()['journals']
    assert admin.get(f'/api/books/reports/run.pdf?entity_id={ent}&kind=expense_details&columns=amount_paise').content[:4] == b'%PDF'


def test_a_new_data_source_joins_the_runner_with_one_call(admin):
    from studioos import report_engine as re_
    company = finance_setup(admin)
    seen = {}

    def build(db, entity_id, a, b, params, kw):
        seen['kw'] = kw
        return {'items': [{'name': 'Fictional item', 'amount_paise': 12_300, 'extra_note': 'x'}], 'total_paise': 12_300}
    with pytest.raises(ValueError):
        re_.register_kind('pnl', 'Clash', build)
    with pytest.raises(ValueError):
        re_.register_kind('Bad Name', 'Bad', build)
    re_.register_kind('fictional_source', 'Fictional source', build)
    try:
        r = admin.get(f'/api/books/reports/run?entity_id={company}&kind=fictional_source&preset=this_year&columns=amount_paise,name')
        assert r.status_code == 200, r.text
        assert list(r.json()['items'][0]) == ['amount_paise', 'name'] and r.json()['report']['title'] == 'Fictional source'
        assert 'project_ids' in seen['kw']
        assert admin.get(f'/api/books/reports/run.pdf?entity_id={company}&kind=fictional_source').content[:4] == b'%PDF'
        assert admin.get(f'/api/books/reports/run?entity_id={company}&kind=fictional_source&project_id=1').status_code == 422
    finally:
        for d in (re_.MORE_KINDS, re_.ALL_KINDS, re_.REGISTERED):
            d.pop('fictional_source', None)
