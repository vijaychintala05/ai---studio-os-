"""A new tax invoice can be started from the Sales screen on a phone, and a missing company has a way forward. Fictional data only."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)
from .test_v098_universal_accounting import finance_setup


def _phone(width):
    return dict(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True, service_workers='block')


@pytest.mark.parametrize('width', [360, 390])
def test_new_tax_invoice_is_offered_on_the_first_sales_tab(admin, browser, width):  # noqa: F811
    finance_setup(admin)
    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('sales')
        button = page.get_by_role('button', name='New tax invoice')
        expect(button).to_be_visible()
        box = button.bounding_box()
        assert box['height'] >= 40 and box['x'] >= 0 and box['x'] + box['width'] <= width
        button.tap()
        expect(page.locator('[data-sales-form="invoice"]')).to_be_visible()
        assert not screen.errors


@pytest.mark.parametrize('width', [360, 390])
def test_no_company_offers_setup_not_a_dead_end(admin, browser, width):  # noqa: F811
    with browser.new_context(**_phone(width)) as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('sales')
        expect(page.get_by_text('before you can create an invoice')).to_be_visible()
        page.get_by_role('button', name='Set up company').tap()
        expect(page.locator('[data-u="setup-finance"], form:has(input[name="name"])').first).to_be_visible(timeout=10000)
        assert not screen.errors
