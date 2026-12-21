"""A delayed customer-statement read cannot replace the latest date filter."""
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import write
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts


@pytest.mark.parametrize('width', [360, 390])
def test_statement_ignores_stale_reads_and_preserves_invalid_range(admin, browser, width):
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    client = accounts['client_id']
    created = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity, 'client_id': client, 'project_id': project,
        'invoice_number': 'FICT-STATEMENT-1', 'invoice_date': '2026-12-05', 'due_date': '2026-12-31',
        'supply_type': 'intra', 'ar_account_id': accounts['ar_id'], 'cgst_account_id': accounts['cgst_id'],
        'sgst_account_id': accounts['sgst_id'],
        'lines': [{'income_account_id': accounts['rev_id'], 'description': 'Fictional studio work',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 0}],
    })
    assert created.is_success, created.text
    assert write(admin, 'post', f"/api/tickets/{created.json()['ticket_id']}/approve-and-save", {}).is_success

    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin, timeout=20000, wait_until="domcontentloaded")
        page = screen.page
        # Open through the shell with the Screen instance's normal view navigation.
        screen.open_view("receipts")
        page.get_by_label('Client', exact=True).select_option(str(client))
        expect(page.get_by_role('link', name='Statement PDF')).to_be_visible()
        pending = {}
        posts = []
        page.on('request', lambda req: posts.append(req.url) if req.method == 'POST' else None)

        def controlled(route):
            req = route.request
            day = parse_qs(urlsplit(req.url).query).get('date_to', [None])[0]
            if day in ('2026-12-02', '2026-12-19'):
                pending[day] = route
            else:
                route.fallback()

        page.route('**/statement?*', controlled)

        def set_day(name, day):
            page.locator(f'[name="{name}"]').evaluate(
                "(el, day) => { el.value = day; el.dispatchEvent(new Event('change', {bubbles: true})); }", day)

        def settle(day, *, timeout=False):
            route = pending.pop(day)
            if timeout:
                route.fulfill(status=503, json={'detail': 'Fictional earlier timeout'})
            else:
                url = urlsplit(route.request.url)
                reply = admin.get(url.path + '?' + url.query)
                assert reply.is_success
                route.fulfill(json=reply.json())
            page.wait_for_load_state('networkidle')

        set_day('stmt_from', '2026-12-01')
        expect(page.get_by_role('link', name='Statement PDF')).to_be_visible()
        with page.expect_request(lambda req: 'date_to=2026-12-02' in req.url):
            set_day('stmt_to', '2026-12-02')
        set_day('stmt_to', '2026-12-18')
        expect(page.get_by_text('FICT-STATEMENT-1', exact=True)).to_be_visible()
        settle('2026-12-02')
        expect(page.get_by_text('FICT-STATEMENT-1', exact=True)).to_be_visible()
        pdf = page.get_by_role('link', name='Statement PDF')
        assert parse_qs(urlsplit(pdf.get_attribute('href')).query)['date_to'] == ['2026-12-18']

        with page.expect_request(lambda req: 'date_to=2026-12-19' in req.url):
            set_day('stmt_to', '2026-12-19')
        set_day('stmt_to', '2026-11-30')
        warning = page.get_by_text('The From date must be on or before the To date.', exact=True)
        expect(warning).to_be_visible()
        settle('2026-12-19', timeout=True)
        expect(warning).to_be_visible()
        expect(pdf).to_have_count(0)
        set_day('stmt_to', '')
        expect(pdf).to_be_visible()
        assert 'date_to' not in parse_qs(urlsplit(pdf.get_attribute('href')).query)
        assert not posts
