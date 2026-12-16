"""Books reports refuse a From date after the To date, or a date that is not a real day (fictional data only).

Before this, asking for a Profit and Loss from 1 May to 1 April quietly showed every account at zero, which reads as
"no income and no spending", and a date typed as 2026-4-1 was compared as text, so it dropped the wrong entries."""
from __future__ import annotations

import pytest

from .test_zoho_bookkeeping import _setup_with_chart

RANGE_REPORTS = ['pnl', 'cash-flow', 'trial-balance', 'project-profitability', 'sales-by-client',
                 'purchases-by-supplier', 'gstr1', 'gstr3b', 'tds-register']
AS_OF_REPORTS = ['balance-sheet', 'ap-ageing', 'ar-ageing']


@pytest.mark.parametrize('report', RANGE_REPORTS)
def test_from_date_after_to_date_is_refused_with_a_plain_message(admin, report):
    entity, _, _ = _setup_with_chart(admin)
    r = admin.get(f'/api/books/reports/{report}', params={'entity_id': entity, 'date_from': '2026-05-01',
                                                            'date_to': '2026-04-01'})
    assert r.status_code == 422, r.text
    assert 'From date' in r.json()['detail'] and 'To date' in r.json()['detail']
    ok = admin.get(f'/api/books/reports/{report}', params={'entity_id': entity, 'date_from': '2026-04-01',
                                                             'date_to': '2026-05-01'})
    assert ok.status_code == 200, ok.text


@pytest.mark.parametrize('report', RANGE_REPORTS)
def test_a_date_that_is_not_a_real_day_is_refused(admin, report):
    entity, _, _ = _setup_with_chart(admin)
    r = admin.get(f'/api/books/reports/{report}', params={'entity_id': entity, 'date_from': '2026-4-1'})
    assert r.status_code == 422, r.text


@pytest.mark.parametrize('report', AS_OF_REPORTS)
def test_an_as_of_date_that_is_not_a_real_day_is_refused(admin, report):
    entity, _, _ = _setup_with_chart(admin)
    r = admin.get(f'/api/books/reports/{report}', params={'entity_id': entity, 'as_of': '2026-02-30'})
    assert r.status_code == 422, r.text


def test_the_csv_export_refuses_a_backwards_range_too(admin):
    entity, _, _ = _setup_with_chart(admin)
    r = admin.get('/api/books/reports/export.csv', params={'entity_id': entity, 'kind': 'pnl',
                                                          'date_from': '2026-05-01', 'date_to': '2026-04-01'})
    assert r.status_code == 422, r.text


def test_the_to_date_box_cannot_be_set_before_the_from_date():
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'reports.js').read_text()
    assert 'needsFrom && state.rp.dateFrom ? ` min="${esc(state.rp.dateFrom)}"`' in js


def test_csv_filename_identifies_the_selected_period(admin):
    entity, _, _ = _setup_with_chart(admin)
    url = '/api/books/reports/export.csv'
    dated = admin.get(url, params={'entity_id': entity, 'kind': 'trial-balance',
                                   'date_from': '2026-04-01', 'date_to': '2026-04-30'})
    assert dated.status_code == 200
    assert '2026-04-01_to_2026-04-30' in dated.headers['content-disposition']
    as_of = admin.get(url, params={'entity_id': entity, 'kind': 'balance-sheet', 'as_of': '2026-04-30'})
    assert as_of.status_code == 200
    assert 'as_of_2026-04-30' in as_of.headers['content-disposition']
