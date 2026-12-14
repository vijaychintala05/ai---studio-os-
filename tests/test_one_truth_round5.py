"""Single source of truth, round 5: quotes and invoices take only the real GST rates, one default rate, the company's
GST state asked for instead of assumed to be Karnataka, chat amounts read by the one money reader, the money form's GST
list from the server, and times shown in the studio's time zone. Fictional data only."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from studioos.db import FinanceTaxSetting, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
SRC = STATIC.parent


def _invoice(entity_id, sa, proj_id, number, bps):
    return {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': number, 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional concept design', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': bps}],
    }


def test_quotes_and_invoices_take_only_the_real_gst_rates(admin):
    from studioos.tax_engine import GST_RATES_BPS, check_gst_rate
    assert [check_gst_rate(b) for b in GST_RATES_BPS] == list(GST_RATES_BPS)
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    odd = write(admin, 'post', '/api/sales/invoices', _invoice(entity_id, sa, proj_id, 'INV-R5-1', 1000))
    assert odd.status_code == 422 and '18%' in odd.text and '10%' not in odd.text, odd.text
    ok = write(admin, 'post', '/api/sales/invoices', _invoice(entity_id, sa, proj_id, 'INV-R5-2', 1200))
    assert ok.status_code == 200, ok.text
    quote = write(admin, 'post', '/api/sales/quotes', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_number': 'Q-R5-1',
        'quote_date': '2026-11-15', 'valid_until': '2026-12-15',
        'lines': [{'description': 'Fictional joinery', 'quantity': 1, 'rate_paise': 90_000, 'tax_rate_bps': 2500}]})
    assert quote.status_code == 422 and 'GST rate must be one of' in quote.text, quote.text
    calc = write(admin, 'post', '/api/books/tax/preview', {'firm_state_code': '29', 'taxable_paise': 100_000,
                                                          'gst_rate_bps': 1500})
    assert calc.status_code == 422, calc.text


def test_one_default_gst_rate():
    from studioos.studio_facts import studio_facts
    from studioos.tax_engine import DEFAULT_GST_RATE_BPS
    assert studio_facts()['default_gst_rate_bps'] == DEFAULT_GST_RATE_BPS == 1800
    assert 'function defaultGstRateBps' in (STATIC / 'app.js').read_text()
    sales = (STATIC / 'sales.js').read_text()
    assert '?? 1800)}' not in sales and "|| 18)" not in sales and 'tax_rate_bps: 1800}' not in sales
    assert 'gstRateOptions(1800)' not in (STATIC / 'reports.js').read_text()
    for name in ('sales_routes.py', 'books_routes.py'):
        assert 'default=1800' not in (SRC / name).read_text(), name


def test_company_setup_asks_for_the_gst_state(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)   # the shared setup now gives state 29
    with SessionLocal() as db:
        ts = db.scalar(select(FinanceTaxSetting).where(FinanceTaxSetting.entity_id == entity_id))
        assert ts.state_code == '29' and ts.tds_deductor_active is True and ts.gstin == ''
    bad = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_setup', 'evidence': 'Fictional second company',
        'data': {'entity_name': 'Fictional Wrong State Co', 'state_code': '99', 'expense_code': '5000',
                 'ap_code': '2100', 'bank_code': '1000', 'bank_name': 'Fictional Bank', 'bank_masked': '****0001'}})
    assert bad.status_code == 422 and 'state' in bad.text.casefold(), bad.text
    assert 'name="state_code" required' in (STATIC / 'universal.js').read_text()


def test_a_company_without_a_state_is_asked_not_assumed_karnataka(admin):
    _setup_company_and_vendor(admin)
    # A second company set up without a state (as an older request or the chat could): nothing is assumed for it.
    second = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_setup', 'evidence': 'Fictional second company',
        'data': {'entity_name': 'Fictional No State Co', 'expense_code': '5000', 'ap_code': '2100',
                 'bank_code': '1000', 'bank_name': 'Fictional Bank', 'bank_masked': '****0002'}})
    assert second.status_code == 200, second.text
    saved = write(admin, 'post', f'/api/tickets/{second.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert saved.status_code == 200, saved.text
    entity_id = max(c['id'] for c in admin.get('/api/books/bill-options').json()['companies'])
    sa = _setup_sales_accounts(entity_id)
    proj_id = None
    from studioos.expense_lines import STATE_NOT_SET, company_state
    with SessionLocal() as db:
        assert company_state(db, entity_id) == ''
    r = write(admin, 'post', '/api/sales/invoices', _invoice(entity_id, sa, proj_id, 'INV-R5-3', 1800))
    assert r.status_code == 422 and 'GST state' in r.text, r.text
    assert 'no longer guesses' in STATE_NOT_SET
    opts = admin.get('/api/books/bill-options').json()
    assert [c['state_code'] for c in opts['companies'] if c['id'] == entity_id] == ['']
    calc = write(admin, 'post', '/api/books/tax/preview', {'taxable_paise': 100_000, 'gst_rate_bps': 1800})
    assert calc.status_code == 422
    for name in ('sales_routes.py', 'tax_engine.py', 'expense_lines.py', 'books_routes.py'):
        assert "'29'" not in (SRC / name).read_text(), name
    for name in ('money_form.js', 'reports.js'):
        assert "'29'" not in (STATIC / name).read_text(), name


def test_chat_payments_read_lakh_and_crore_without_float_rounding():
    from studioos.providers import parse_money
    src = (SRC / 'chat_actions.py').read_text()
    assert "float(str(fields['amount_rupees'])" not in src and 'parse_money(fields' in src
    assert parse_money('1.5 lakh') == 15_000_000 and parse_money('1,234.56') == 123_456


def test_money_form_gst_list_comes_from_the_server():
    src = (STATIC / 'money_form.js').read_text()
    assert "['12','12%']" not in src and "ZX_NO_RATES().map(b=>[String(b/100)" in src


def test_times_show_in_the_studio_time_zone():
    assert 'timeZone:studioZone()' in (STATIC / 'app.js').read_text()
    assert "state.zone) || undefined" in (STATIC / 'portal.js').read_text()
    assert "typeof studioZone === 'function' ? studioZone()" in (STATIC / 'portal_admin.js').read_text()
    assert "'time_zone'" in (SRC / 'client_portal_routes.py').read_text()
