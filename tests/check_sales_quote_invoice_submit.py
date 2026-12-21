"""Mobile Sales UI checks for turning active quotes into invoice approval drafts."""
from datetime import date, timedelta
import json
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect
from sqlalchemy import func, select

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import write
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts
from studioos.db import ApprovalTicketItem, GLJournal, SalesInvoice, SalesQuoteAcceptance, SessionLocal


def _fixture_quote(admin, entity_id, client_id, project_id, number, *, accepted):
    today = date.today()
    response = write(admin, 'post', '/api/sales/quotes', {
        'entity_id': entity_id, 'client_id': client_id, 'project_id': project_id,
        'quote_number': number, 'quote_date': (today - timedelta(days=2)).isoformat(),
        'valid_until': (today + timedelta(days=30)).isoformat(),
        'lines': [{'description': 'Fictional design work', 'sac_hsn': '998391', 'quantity': 1,
                   'rate_paise': 125_555, 'tax_rate_bps': 1800}],
    })
    assert response.status_code == 200, response.text
    approved = write(admin, 'post', f'/api/tickets/{response.json()["ticket_id"]}/approve-and-save', {})
    assert approved.status_code == 200, approved.text
    rows = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes']
    quote = next(row for row in rows if row['quote_number'] == number)
    if accepted:
        result = write(admin, 'post', f'/api/sales/quotes/{quote["id"]}/accept', {
            'accepted_date': (today - timedelta(days=1)).isoformat(),
        })
        assert result.status_code == 200, result.text
        reviewed = write(admin, 'post', f'/api/tickets/{result.json()["ticket_id"]}/approve-and-save', {})
        assert reviewed.status_code == 200, reviewed.text
        quote = next(row for row in admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes']
                     if row['id'] == quote['id'])
    return quote


def _assert_inline_native_error(page, form, field_name, value, label):
    field = form.locator(f'[name="{field_name}"]')
    if field.evaluate('(el) => el.tagName') == 'SELECT':
        field.select_option(value)
    else:
        field.fill(value)
    page.evaluate('window.__invalidEvents = []; window.__submitSeen = false;')
    form.get_by_role('button', name='Send for approval').click()
    expect(form.locator('[data-sales-error]')).to_be_visible()
    expect(form.locator('[data-sales-error]')).to_contain_text(label)
    events = page.evaluate('window.__invalidEvents')
    assert events and events[0]['name'] == field_name, events
    assert not page.evaluate('window.__submitSeen || false')
    return events[0]


def test_quote_to_invoice_submit_validation_retry_and_totals(admin, browser, monkeypatch):
    entity_id, _, _, _, project_id = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity_id)
    tax = write(admin, 'post', '/api/books/tax/settings', {
        'entity_id': entity_id, 'gstin': '29ABCDE1234F1Z5', 'state_code': '29',
        'tds_deductor_active': False, 'composition_scheme': False,
    })
    assert tax.status_code == 200, tax.text
    tax_review = write(admin, 'post', f'/api/tickets/{tax.json()["ticket_id"]}/approve-and-save', {})
    assert tax_review.status_code == 200, tax_review.text

    quote_pairs = {}
    for width in (360, 390):
        quote_pairs[width] = (
            _fixture_quote(admin, entity_id, accounts['client_id'], project_id,
                           f'FICT-QT-{width}-ACCEPTED', accepted=True),
            _fixture_quote(admin, entity_id, accounts['client_id'], project_id,
                           f'FICT-QT-{width}-OPEN', accepted=False),
        )
    with SessionLocal() as db:
        journals_before = db.scalar(select(func.count()).select_from(GLJournal))
        invoice_items_before = db.scalar(select(func.count()).select_from(ApprovalTicketItem)
                                          .where(ApprovalTicketItem.item_type == 'sales_invoice'))

    invoice_attempts = []
    server_statuses = []
    request_counts = {'fail_once': True}
    original_request = admin.request

    def relay_request(method, url, *args, **kwargs):
        if method.upper() == 'POST' and urlsplit(str(url)).path == '/api/sales/invoices':
            body = kwargs.get('content') or b''
            invoice_attempts.append(json.loads(body))
            response = original_request(method, url, *args, **kwargs)
            server_statuses.append(response.status_code)
            # The draft is accepted by the server, but its first response is lost to the form.
            # Retrying the same form must return that draft instead of creating another ticket.
            if request_counts['fail_once']:
                request_counts['fail_once'] = False
                return httpx.Response(503, json={'detail': 'Fictional temporary response interruption.'})
            return response
        return original_request(method, url, *args, **kwargs)

    monkeypatch.setattr(admin, 'request', relay_request)
    for width in (360, 390):
        accepted_quote, open_quote = quote_pairs[width]
        with browser.new_context(viewport={'width': width, 'height': 900}, is_mobile=True,
                                 has_touch=True, service_workers='block') as context:
            screen = Screen(context, admin)
            page = screen.page
            invoice_posts = []
            page.on('request', lambda req: invoice_posts.append(req)
                    if req.method == 'POST' and urlsplit(req.url).path == '/api/sales/invoices' else None)
            page.evaluate("""() => {
              window.__invalidEvents = [];
              window.__submitSeen = false;
              document.addEventListener('invalid', e => window.__invalidEvents.push({
                name:e.target.name, value:e.target.value, message:e.target.validationMessage
              }), true);
              document.addEventListener('submit', () => { window.__submitSeen = true; }, true);
            }""")
            screen.open_view('sales')
            page.locator(f'[data-sales-action="convert"][data-id="{accepted_quote["id"]}"]').click()
            form = page.locator('[data-sales-form="invoice"]')
            expect(form).to_be_visible()
            today = page.locator('[name="date"]').input_value()
            accepted_min = page.locator('[name="date"]').get_attribute('min')
            assert accepted_min == accepted_quote['accepted_date']
            assert today >= accepted_min
            assert page.locator('[name="number"]').input_value()
            assert page.locator('[name="until"]').input_value() >= today
            assert page.locator('[name="site_state"]').input_value() == '29'
            assert page.locator('[name="line_income_account_id"]').input_value() == str(accounts['rev_id'])
            expect(form.locator('[data-sales-total]')).to_contain_text('Subtotal ₹1,255.55 + CGST ₹113.00 + SGST ₹113.00 · Rounding ₹0.45 · Total ₹1,482.00')

            assert _assert_inline_native_error(page, form, 'number', '', 'Invoice number')['message']
            page.locator('[name="number"]').fill(f'INV/TEST/{width}-ACCEPTED')
            assert _assert_inline_native_error(page, form, 'date', (date.fromisoformat(accepted_min) - timedelta(days=1)).isoformat(), 'Invoice date')['message']
            page.locator('[name="date"]').fill(today)
            assert _assert_inline_native_error(page, form, 'site_state', '', 'Site state')['message']
            page.locator('[name="site_state"]').select_option('29')
            assert _assert_inline_native_error(page, form, 'description', '', 'Description')['message']
            page.locator('[name="description"]').fill('Fictional design work')
            page.locator('[name="line_income_account_id"]').select_option('')
            page.evaluate('window.__invalidEvents = []; window.__submitSeen = false;')
            form.get_by_role('button', name='Send for approval').click()
            expect(form.locator('[data-sales-error]')).to_be_visible()
            expect(form.locator('[data-sales-error]')).to_contain_text('Income account')
            assert page.evaluate('window.__invalidEvents')[0]['name'] == 'line_income_account_id'
            assert not page.evaluate('window.__submitSeen || false')
            assert not invoice_posts
            page.locator('[name="line_income_account_id"]').select_option(str(accounts['rev_id']))
            assert page.locator('[name="site_state"]').input_value() == '29'
            assert page.locator('[name="date"]').input_value() == today
            assert page.locator('[name="line_income_account_id"]').input_value() == str(accounts['rev_id'])
            expect(form.locator('[data-sales-total]')).to_contain_text('Total ₹1,482.00')

            if width == 360:
                # First request creates one pending approval draft but the UI receives a transient failure.
                form.get_by_role('button', name='Send for approval').click()
                expect(form.locator('[data-sales-error]')).to_be_visible()
                expect(form.locator('[data-sales-error]')).to_contain_text('The connection timed out')
                expect(form.locator('[data-sales-error]')).to_contain_text('may already be saved')
                assert page.locator('[data-sales-form="invoice"]').count() == 1
                assert len(invoice_posts) == 1
                first_body = invoice_attempts[-1]
                assert first_body['quote_id'] == accepted_quote['id']
                assert first_body['invoice_date'] == today and first_body['supply_type'] == 'intra'
                assert first_body['lines'][0]['rate_paise'] == 125_555
                assert first_body['lines'][0]['tax_rate_bps'] == 1800
                form.get_by_role('button', name='Send for approval').click()
                expect(page.locator('[data-sales-form="invoice"]')).to_have_count(0)
                assert len(invoice_posts) == 2
                assert invoice_attempts[-1] == first_body
            else:
                form.get_by_role('button', name='Send for approval').click()
                expect(page.locator('[data-sales-form="invoice"]')).to_have_count(0)
            if page.locator('#senseDrawer.open').count():
                page.locator('#senseDrawerClose').click()

            # An open quote uses the same valid defaults and preserves its quote link on the draft.
            page.locator(f'[data-sales-action="convert"][data-id="{open_quote["id"]}"]').click()
            open_form = page.locator('[data-sales-form="invoice"]')
            expect(open_form).to_be_visible()
            expect(open_form.locator('[data-sales-accept-note]')).to_be_visible()
            open_posts_before = len(invoice_posts)
            open_min = page.locator('[name="date"]').get_attribute('min')
            assert open_min == open_quote['quote_date']
            assert _assert_inline_native_error(
                page, open_form, 'date',
                (date.fromisoformat(open_min) - timedelta(days=1)).isoformat(), 'Invoice date')['message']
            assert len(invoice_posts) == open_posts_before
            page.locator('[name="date"]').fill(open_min)
            assert page.locator('[name="site_state"]').input_value() == '29'
            assert page.locator('[name="line_income_account_id"]').input_value() == str(accounts['rev_id'])
            expect(open_form.locator('[data-sales-total]')).to_contain_text('Total ₹1,482.00')
            open_form.get_by_role('button', name='Send for approval').click()
            expect(page.locator('[data-sales-form="invoice"]')).to_have_count(0)
            assert len(invoice_posts) == open_posts_before + 1
            assert screen.errors <= {'503 POST /api/sales/invoices'}, sorted(screen.errors)

    with SessionLocal() as db:
        invoice_items = db.scalars(select(ApprovalTicketItem).where(
            ApprovalTicketItem.item_type == 'sales_invoice')).all()
        assert len(invoice_items) == invoice_items_before + 4
        assert all(item.status == 'pending' for item in invoice_items)
        assert db.scalar(select(func.count()).select_from(SalesInvoice)) == 0
        assert db.scalar(select(func.count()).select_from(GLJournal)) == journals_before
        accepted_ids = {quote[0]['id'] for quote in quote_pairs.values()}
        open_ids = {quote[1]['id'] for quote in quote_pairs.values()}
        assert len(db.scalars(select(SalesQuoteAcceptance).where(
            SalesQuoteAcceptance.quote_id.in_(accepted_ids))).all()) == 2
        assert len(db.scalars(select(SalesQuoteAcceptance).where(
            SalesQuoteAcceptance.quote_id.in_(open_ids))).all()) == 0
    final_quotes = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes']
    assert {row['id'] for row in final_quotes} == accepted_ids | open_ids
    assert all(row['invoice_id'] is None for row in final_quotes)
    assert {row['id'] for row in final_quotes if row['accepted']} == accepted_ids

    retry_body_pair = invoice_attempts[:2]
    assert len(retry_body_pair) == 2 and retry_body_pair[0] == retry_body_pair[1]
    assert len(invoice_attempts) == 5 and server_statuses == [200] * 5
    assert retry_body_pair[0]['request_key'] == retry_body_pair[1]['request_key']
    assert {item.after_data['quote_id'] for item in invoice_items} == accepted_ids | open_ids
