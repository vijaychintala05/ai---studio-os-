"""Single source of truth, round 3: one studio day and time zone everywhere, one GST rate list, one TDS rule set, and
the same figures on every screen. Fictional data only."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.db import FinanceDirectBill, Party, SessionLocal

from .conftest import write
from .test_books_projects_one_truth import _new_project, ok
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
NEW_YEAR_IN_INDIA = dt.datetime(2026, 12, 31, 20, 0, tzinfo=dt.timezone.utc)   # 1:30 am on 1 Jan 2027 in India


@pytest.fixture
def india_new_year(monkeypatch):
    from studioos import runtime_clock
    monkeypatch.setattr(runtime_clock, 'utc_now', lambda: NEW_YEAR_IN_INDIA)
    monkeypatch.delenv('STUDIOOS_TIMEZONE', raising=False)


def test_every_day_and_month_helper_uses_the_studio_day(india_new_year):
    from studioos import ai_usage, mcp_routes, other_review
    from studioos.chart_of_accounts import local_today
    assert local_today() == dt.date(2027, 1, 1)
    assert other_review._month(None) == '2027-01'            # was the server clock's month
    assert ai_usage._day() == '2027-01-01'                   # the AI daily cap was counted on the UTC day
    assert mcp_routes._today() == dt.date(2027, 1, 1)        # its own copy ignored the test clock


def test_approvals_this_month_and_quiet_hours_follow_the_time_zone_setting(monkeypatch):
    from studioos import notification_core
    from studioos.tickets import approved_this_month_paise
    when = dt.datetime(2026, 12, 1, 2, 0, tzinfo=dt.timezone.utc)     # 7:30 am in India, 2 am in London
    assert not notification_core.is_quiet(when, 21, 7)
    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Europe/London')
    assert notification_core.is_quiet(when, 21, 7)
    with SessionLocal() as db:                                         # runs in the setting's zone without error
        assert approved_this_month_paise(db, 987654, at=when) == 0   # a user no other test approves for


def test_daily_jobs_and_the_calendar_feed_use_the_studio_zone(monkeypatch):
    from studioos import improve_wiring
    monkeypatch.delenv('STUDIOOS_TZ_OFFSET_MINUTES', raising=False)
    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Asia/Dubai')
    assert improve_wiring._studio_local(dt.datetime(2026, 12, 1, 4, 0, tzinfo=dt.timezone.utc)) == dt.datetime(2026, 12, 1, 8, 0)
    monkeypatch.setenv('STUDIOOS_TZ_OFFSET_MINUTES', '330')            # the older setting still wins where it is set
    assert improve_wiring._studio_local(dt.datetime(2026, 12, 1, 4, 0)) == dt.datetime(2026, 12, 1, 9, 30)
    src = (Path(improve_wiring.__file__).parent / 'calendar_feed.py').read_text()
    assert 'X-WR-TIMEZONE:Asia/Kolkata' not in src


def test_studio_facts_are_the_server_lists(admin, monkeypatch):
    from studioos.books_details import DUE_SOON_DAYS
    from studioos.business_notices import BILL_WARNING_DAYS
    from studioos.project_budget import PROJECT_STAGES
    from studioos.tax_engine import GST_RATES_BPS, TDS_SECTION_CODES
    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata')
    facts = admin.get('/api/studio-facts').json()
    assert facts['time_zone'] == 'Asia/Kolkata'
    assert facts['gst_rates_bps'] == list(GST_RATES_BPS)
    assert [s['code'] for s in facts['tds_sections']] == list(TDS_SECTION_CODES)
    assert facts['project_stages'] == list(PROJECT_STAGES)
    assert facts['due_soon_days'] == DUE_SOON_DAYS == BILL_WARNING_DAYS


def test_screens_read_the_shared_lists_and_the_studio_day():
    app = (STATIC / 'app.js').read_text()
    books = (STATIC / 'books.js').read_text()
    assert "'studio-facts'" in app and "timeZone:studioZone()" in app
    for name in ('books.js', 'reports.js', 'money_form.js', 'sales.js'):
        js = (STATIC / name).read_text()
        assert '<option value="2800">28%</option>' not in js and '[0, 5, 12, 18, 28]' not in js, name
    assert 'BK_TDS_RATES_BPS' not in books and '/api/books/tds-suggest' in books
    assert 'Commission 5%' not in books + (STATIC / 'reports.js').read_text()
    for name in ('reports.js', 'taxrules.js'):
        assert 'new Date().toISOString().slice(0, 10)' not in (STATIC / name).read_text(), name
    assert 'new Date().getFullYear()' not in (STATIC / 'books_more.js').read_text()   # budgets start on the financial year


def test_tds_rules_cover_every_offered_section():
    from studioos.tax_engine import TDS_SECTION_CODES, compute_tds, payee_type_from_pan
    for code in TDS_SECTION_CODES:                       # every section a form offers can be worked out
        compute_tds(code, 10_000_000)
    assert compute_tds('194H', 2_500_000)['rate_bps'] == 200
    assert not compute_tds('194H', 1_500_000)['applicable']
    assert payee_type_from_pan('ABCPE1234F') == 'individual'
    assert payee_type_from_pan('ABCHE1234F') == 'huf'
    assert payee_type_from_pan('ABCCE1234F') == 'company'


def test_the_bill_form_tds_uses_the_tax_rules_and_bills_take_only_known_rates(admin):
    entity, _, vid = _setup_with_chart(admin)
    with SessionLocal() as db:
        person = Party(kind='vendor', name='Fictional Carpenter Ravi', pan='ABCPE1234F')
        nopan = Party(kind='vendor', name='Fictional No PAN Works')
        db.add_all([person, nopan]); db.commit()
        person_id, nopan_id = person.id, nopan.id
    q = {'entity_id': entity, 'section': '194C', 'taxable_paise': 5_000_000, 'bill_date': '2026-06-01'}
    assert admin.get('/api/books/tds-suggest', params={**q, 'supplier_id': person_id}).json()['tds_paise'] == 50_000
    assert admin.get('/api/books/tds-suggest', params={**q, 'supplier_id': vid}).json()['tds_paise'] == 100_000
    assert admin.get('/api/books/tds-suggest', params={**q, 'supplier_id': nopan_id}).json()['tds_paise'] == 1_000_000
    small = admin.get('/api/books/tds-suggest', params={**q, 'supplier_id': person_id, 'taxable_paise': 1_000_000}).json()
    assert small['tds_paise'] == 0 and 'starts above ₹30,000' in small['reason']
    assert admin.get('/api/books/tds-suggest', params={**q, 'supplier_id': person_id, 'section': '194X'}).status_code == 422

    cement = _acc_by_code(entity, 'CEMENT')
    villa = _new_project(admin, 'Fictional Truth Villa', company_id=entity)
    base = {'entity_id': entity, 'supplier_id': vid, 'bill_date': '2026-04-10', 'due_date': '2026-05-10',
            'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0}
    odd = write(admin, 'post', '/api/books/bills', {**base, 'invoice_number': 'TRUTH-0', 'amount_paise': 103_000, 'lines': [
        {'account_id': cement.id, 'project_id': villa, 'description': 'Fictional cement', 'amount_paise': 100_000, 'tax_rate_bps': 300}]})
    assert odd.status_code in (400, 422) and 'GST rate must be one of' in odd.text
    bad_tds = write(admin, 'post', '/api/books/bills', {**base, 'invoice_number': 'TRUTH-1', 'tds_section': '194Z', 'tds_paise': 1_000,
                    'amount_paise': 99_000, 'lines': [{'account_id': cement.id, 'project_id': villa, 'description': 'Fictional cement',
                                                       'amount_paise': 100_000, 'tax_rate_bps': 0}]})
    assert bad_tds.status_code in (400, 422) and 'TDS section the app knows' in bad_tds.text
    r = write(admin, 'post', '/api/books/bills', {**base, 'invoice_number': 'TRUTH-2', 'amount_paise': 118_000, 'lines': [
        {'account_id': cement.id, 'project_id': villa, 'description': 'Fictional cement', 'amount_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    # The bill is for one project, so the due list names it, as it does for a bill against a purchase order.
    from studioos.books_routes import bill_rows
    with SessionLocal() as db:
        bill = db.scalar(select(FinanceDirectBill).where(FinanceDirectBill.invoice_number == 'TRUTH-2'))
        row = next(x for x in bill_rows(db, dt.date(2026, 6, 1)) if x.get('direct_bill') and x['id'] == bill.id)
    assert row['project_id'] == villa


def test_rupee_text_uses_indian_grouping_everywhere():
    from studioos.bookkeeping_share import _rs
    from studioos.books_extras import _rupees
    from studioos.money_format import inr_decimal
    from studioos.rhythm_summaries import _rupees as summary_rupees
    assert _rupees(125_000_050) == '₹12,50,000.50'
    assert _rs(125_000_000) == 'Rs. 12,50,000.00'
    assert summary_rupees(125_000_000) == 'Rs 12,50,000'
    from decimal import Decimal
    assert inr_decimal(Decimal('1250000.5')) == '₹12,50,000.50'


def test_team_board_says_which_overload_rule_it_used(admin):
    body = admin.get('/api/work-mgmt/capacity')
    assert body.status_code == 200, body.text
    for row in body.json()['capacity']:
        assert row['overload_basis'] in ('hours', 'not known, the tasks have no hours')
