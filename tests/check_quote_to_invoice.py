"""An accepted quote can be approved on the spot and turned into an invoice, and its PDF opens. Fictional data only."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .conftest import write
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts


@pytest.mark.parametrize('width', [360, 390])
def test_accept_approve_then_turn_into_invoice(admin, browser, width):  # noqa: F811
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    line = {'description': 'Fictional consultation', 'rate_paise': 10_000, 'quantity': 1, 'tax_rate_bps': 0}
    drafted = write(admin, 'post', '/api/sales/quotes', {'entity_id': entity, 'client_id': accounts['client_id'], 'project_id': project,
                    'quote_number': f'FICT-Q-{width}', 'quote_date': '2026-11-01', 'valid_until': '2026-12-30', 'lines': [line]}).json()
    assert write(admin, 'post', f"/api/tickets/{drafted['ticket_id']}/approve-and-save", {}).is_success
    quote_id = admin.get('/api/sales/quotes').json()['quotes'][0]['id']
    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('sales')
        pdf = page.get_by_role('link', name='Open PDF')
        expect(pdf).to_have_attribute('href', f'/api/sales/quotes/{quote_id}/pdf')
        assert admin.get(f'/api/sales/quotes/{quote_id}/pdf').headers['content-type'] == 'application/pdf'
        page.get_by_role('button', name='Mark accepted').tap()
        page.get_by_role('button', name='Send for approval').tap()
        approve = page.get_by_role('button', name='Approve & Post')
        expect(approve).to_be_visible()
        approve.tap()
        turn = page.get_by_role('button', name='Turn into invoice')
        expect(turn).to_be_visible()
        turn.tap()
        expect(page.locator('[data-sales-form="invoice"]')).to_be_visible()
        assert not screen.errors
