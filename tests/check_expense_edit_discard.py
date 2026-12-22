"""Full-page expense correction must not lose typed work on Close or Cancel."""
import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser  # noqa: F401
from .test_finance_expense import expense_data
from .test_money_document_dates import draft
from .test_v098_universal_accounting import finance_setup, save


@pytest.mark.parametrize("width", [360, 390])
def test_expense_correction_discard_confirmation(admin, browser, width):
    entity = finance_setup(admin)
    entry = save(admin, draft(admin, 'finance_expense',
                             expense_data(admin, entity, amount_paise=12345)).json())
    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin, timeout=20000, wait_until='domcontentloaded')
        page = screen.page
        screen.open_view('expenses')
        page.locator(f'[data-ml-row="{entry["id"]}"] .ml-open').click()
        edit = page.locator('[data-bk-expense-action="edit"]')
        form = page.locator('#bkExpenseEditForm')
        note = form.locator('[name="note"]')
        reason = form.locator('[name="reason"]')
        close = page.locator('[data-bk-exp-edit-cancel]').first
        cancel = form.get_by_role('button', name='Cancel', exact=True)
        dialogs = []
        accept = False

        def answer(dialog):
            dialogs.append(dialog.message)
            (dialog.accept if accept else dialog.dismiss)()

        page.on('dialog', answer)
        edit.click()
        expect(note).to_be_visible()
        close.click()
        expect(form).to_have_count(0)
        assert dialogs == []

        edit.click()
        expect(note).to_be_visible()
        note.fill('Fictional pending corrected note')
        reason.fill('Fictional correction')
        expect(form).to_have_attribute('data-edited', 'true')
        for button in (close, cancel):
            button.click()
            expect(note).to_have_value('Fictional pending corrected note')
            expect(reason).to_have_value('Fictional correction')
        assert dialogs == ['Discard what you typed?'] * 2
        accept = True
        cancel.click()
        expect(form).to_have_count(0)
        assert dialogs == ['Discard what you typed?'] * 3
        assert admin.get('/api/tickets?status=pending').json() == []
        detail = admin.get(f'/api/books/expenses/{entry["id"]}/details').json()
        assert detail['expense']['note'] == 'Fictional site supplies'
        assert detail['expense']['amount_paise'] == 12345

        edit.click()
        expect(note).to_have_value('Fictional site supplies')
        note.fill('Fictional real correction draft')
        reason.fill('Fictional correction reason')
        form.get_by_role('button', name='Send change for approval').click()
        expect(form).to_have_count(0)
        assert len(dialogs) == 3
        pending = admin.get('/api/tickets?status=pending').json()
        assert len(pending) == 1
        detail = admin.get(f'/api/books/expenses/{entry["id"]}/details').json()
        assert detail['expense']['note'] == 'Fictional site supplies'
        assert not screen.errors, screen.errors
