import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser
from .test_m2_bill_form import _setup_company_and_vendor
from studioos.db import Party, SessionLocal

@pytest.mark.parametrize("width", [360,390])
def test_supplier_credit_contact_handoff(admin, browser, width):
    _, target, *_ = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        alternative = Party(kind='vendor', name='Fictional Different Supplier')
        db.add(alternative)
        db.commit()
        alternative_id = alternative.id
    with browser.new_context(viewport={'width':width, 'height':820}, has_touch=True, is_mobile=True, service_workers='block') as ctx:
        screen = Screen(ctx, admin, timeout=20000, wait_until='domcontentloaded')
        page = screen.page
        screen.open_view('books')
        page.get_by_role('button', name='Contacts', exact=True).first.click()
        page.locator(f'[data-sense-open-party="{target}"]').click()
        expect(page.get_by_text('Fictional Tile House', exact=True).first).to_be_visible()
        requests=[]
        page.on('request', lambda r: requests.append(r.url) if r.method == 'POST' else None)
        page.get_by_role('button', name='Supplier credit', exact=True).click()
        supplier = page.locator('select[name="party_id"]')
        expect(supplier).to_be_visible()
        assert supplier.locator(f'option[value="{target}"]').count() == 1
        assert supplier.input_value() == str(target)
        supplier.select_option(str(alternative_id))
        page.evaluate('render()')
        expect(supplier).to_have_value(str(alternative_id))

        # Repaint with refreshed options where the current contact is no longer offered.
        page.evaluate('''id => {
          const book = salesBook();
          book.options.vendors = book.options.vendors.filter(row => Number(row.id) !== id);
          render();
        }''', alternative_id)
        expect(supplier).to_have_value('')
        expect(supplier.locator('option:checked')).to_have_text('Selected supplier is unavailable. Choose a supplier.')

        page.get_by_role('button', name='Close', exact=True).click()
        screen.open_view('books')
        page.locator('.money-more summary').click()
        page.get_by_role('button', name='+ Supplier credit', exact=True).click()
        expect(supplier).to_have_value('')
        expect(supplier.locator('option:checked')).to_have_text('Choose a contact')
        assert not requests
