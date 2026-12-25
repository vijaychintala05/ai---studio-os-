"""Paying suppliers and recording an expense are drawn like the New task box, and still send for approval. Fictional data only."""
import os
from datetime import timedelta

from playwright.sync_api import expect

from studioos.books_routes import _today
from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m2_pay_bills import _create_approved_bill


def _shot(page, name):
    if os.environ.get('SHOTS'):
        page.screenshot(path=os.path.join(os.environ['SHOTS'], name + '.png'), full_page=True)


def test_supplier_payment_forms_send_for_approval(admin, browser):  # noqa: F811
    entity, vendor, account, _, project = _setup_company_and_vendor(admin)
    today = _today()
    for number in ('FICT-CHIP-1', 'FICT-CHIP-2'):
        _create_approved_bill(admin, entity, vendor, account, project, number, today.isoformat(),
                              (today + timedelta(days=3)).isoformat(), 3, 50_000)
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=15000)
        page = screen.page

        page.evaluate("state.bk.activePanel = 'due'; openBooksDue()")
        form = page.locator('#bkPaySelectedForm')
        expect(form.locator('.fchip')).to_have_count(3)
        expect(form.locator('.fchip-value').nth(1)).to_have_text('Today')   # the date chip shows its words
        _shot(page, 'bills-due')
        form.locator('#bkDueSelectAll').check()
        form.locator('[name="paid_through_id"]').select_option(index=1)
        form.locator('[name="payment_reference"]').fill('FICT-UTR-1')
        with page.expect_response(lambda r: r.url.endswith('/api/books/pay-selected')) as sent:
            form.get_by_role('button', name='Pay selected').click()
        assert sent.value.ok, sent.value.text()

        _create_approved_bill(admin, entity, vendor, account, project, 'FICT-CHIP-3', today.isoformat(),
                              (today + timedelta(days=3)).isoformat(), 3, 50_000)
        page.evaluate("""async (entity) => { closeSenseDrawer(); const box = document.createElement('div'); box.id = 'uLedgerOutput';
            document.body.append(box); await showVendorPayment(entity, box); }""", entity)
        one = page.locator('#uVendorPayForm')
        expect(one.locator('.fchip')).to_have_count(4)
        one.locator('[name="amount"]').fill('100')
        one.locator('[name="paid_through_id"]').select_option(index=1)
        one.locator('[name="payment_reference"]').fill('FICT-UTR-2')
        _shot(page, 'one-payment')
        with page.expect_response(lambda r: r.url.endswith('/api/finance-ledger/proposals')) as sent:
            one.get_by_role('button', name='Send payment for approval').click()
        assert sent.value.ok, sent.value.text()

        page.evaluate('openMoneyEntry(null)')
        expect(page.locator('#moneyEntryForm .fchip').first).to_be_visible()
        _shot(page, 'expense-phone')
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert not screen.errors, sorted(screen.errors)
