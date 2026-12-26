"""UX-M38: supplier stock invoices require matching dates and whole-day terms on phones."""
import json

import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401 (fixture)


@pytest.mark.parametrize('width', [360, 390])
def test_stock_invoice_dates_are_required_and_touch_submits_matching_terms(admin, browser, width):  # noqa: F811
    proposals = []
    accepted = []
    reject_next = [False]
    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page

        def choose(selector, value):
            page.locator(selector).evaluate(
                '(element, selected) => { element.value = selected; element.dispatchEvent(new Event("change", {bubbles: true})); }',
                str(value),
            )
            expect(page.locator(selector)).to_have_value(str(value))

        def mock_json(route, payload, status=200):
            route.fulfill(status=status, content_type='application/json', body=json.dumps(payload))

        page.route('**/api/books/home', lambda route: mock_json(route, {
            'companies': [{'entity_id': 2, 'name': 'Fictional Studio'}],
        }))
        page.route('**/api/finance-ledger/payables/2', lambda route: mock_json(route, {'bills': []}))
        page.route('**/api/finance-ledger/inventory/2', lambda route: mock_json(route, {
            'stock_tracking': True, 'accounts': ['Stock'], 'in_hand': [], 'orders': [
                {'id': 4, 'po_number': 'FICT-PO-4', 'supplier_id': 6, 'supplier': 'Fictional Supplier', 'items': ['Fictional tiles'],
                 'amount_paise': 140000, 'received': 'All received'}],
        }))
        page.route('**/api/finance-ledger/inventory/po/4', lambda route: mock_json(route, {
            'po_id': 4, 'receipts': [], 'issues': [], 'items': [], 'to_bill_paise': 140000, 'supplier_gstin': True,
            'payment_terms_days': None,
        }))
        page.route('**/api/tickets/81', lambda route: mock_json(route, {
            'items': [], 'can_approve': False, 'status': 'pending',
        }))

        def record_proposal(route):
            proposals.append(route.request.post_data_json)
            if reject_next[0]:
                reject_next[0] = False
                mock_json(route, {'detail': 'Fictional validation rejection; correct and retry.'}, status=422)
            else:
                accepted.append(route.request.post_data_json)
                mock_json(route, {'ticket_id': 81})

        page.route('**/api/finance-ledger/inventory/po/*/bill', record_proposal)
        screen.open_view('findetail')
        page.get_by_role('tab', name='Stock on orders').tap()

        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form).to_be_visible()
        expect(form.locator('xpath=preceding-sibling::p[1]')).to_contain_text('Fill in every box')
        for name in ('bill_date', 'due_date', 'terms'):
            expect(form.locator(f'[name="{name}"]')).to_have_js_property('required', True)
        form.get_by_label('Supplier invoice number').fill('FICT-INV-1400')
        form.get_by_label('Amount before GST (₹)').fill('1400')
        form.get_by_role('button', name='Draft stock invoice').tap()
        expect(form.locator('[name="bill_date"]')).to_be_focused()
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INV-1400')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('1400')
        assert proposals == []

        form.get_by_label('Invoice date').fill('2026-12-10')
        form.get_by_role('button', name='Draft stock invoice').tap()
        expect(form.locator('[name="terms"]')).to_be_focused()
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INV-1400')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('1400')
        expect(form.get_by_label('Invoice date')).to_have_value('2026-12-10')
        assert proposals == []

        # The due date and the payment days fill each other, so they always match.
        form.get_by_label('Payment terms (days)').fill('14')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-24')
        form.get_by_label('Due date').fill('2026-12-25')
        expect(form.get_by_label('Payment terms (days)')).to_have_value('15')
        assert proposals == []

        form.get_by_label('Due date').fill('2026-12-09')
        form.get_by_role('button', name='Draft stock invoice').tap()
        expect(page.get_by_role('alert')).to_contain_text('Due date cannot be before the invoice date')
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INV-1400')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('1400')
        expect(form.get_by_label('Invoice date')).to_have_value('2026-12-10')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-09')
        assert proposals == []
        assert page.evaluate('document.activeElement.name') == 'due_date'

        form.get_by_label('Due date').fill('2026-12-25')
        expect(form.get_by_label('Payment terms (days)')).to_have_value('15')
        expect(page.get_by_role('alert')).to_have_count(0)
        reject_next[0] = True
        with page.expect_request(lambda request: request.url.endswith('/bill')):
            form.get_by_role('button', name='Draft stock invoice').tap()
        expect(page.get_by_role('alert')).to_contain_text('Fictional validation rejection')
        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INV-1400')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('1400')
        expect(form.get_by_label('Invoice date')).to_have_value('2026-12-10')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-25')
        expect(form.get_by_label('Payment terms (days)')).to_have_value('15')
        assert len(proposals) == 1

        with page.expect_request(lambda request: request.url.endswith('/bill')):
            form.get_by_role('button', name='Draft stock invoice').tap()
        assert len(proposals) == 2 and len(accepted) == 1
        assert accepted[0]['bill_date'] == '2026-12-10'
        assert accepted[0]['due_date'] == '2026-12-25'
        assert accepted[0]['payment_terms_days'] == 15
        # One message says where it went, with a way to open it, in place of the old box.
        expect(page.get_by_role('status').filter(has_text='Sent for approval').first).to_be_visible()
        expect(page.get_by_role('button', name='See it')).to_be_visible()
        # On a phone the message lies over the button for a few seconds, so go on once it has left by itself.
        expect(page.get_by_role('button', name='See it')).to_have_count(0, timeout=20_000)

        form = page.locator('form[data-gk-submit="invbill"]')
        form.get_by_label('Supplier invoice number').fill('FICT-INV-SAMEDAY')
        form.get_by_label('Amount before GST (₹)').fill('1400')
        form.get_by_label('Invoice date').fill('2026-12-10')
        form.get_by_label('Due date').fill('2026-12-10')
        form.get_by_label('Payment terms (days)').fill('0')
        with page.expect_request(lambda request: request.url.endswith('/bill')):
            form.get_by_role('button', name='Draft stock invoice').tap()
        assert len(proposals) == 3 and len(accepted) == 2
        assert accepted[1]['payment_terms_days'] == 0
        assert accepted[1]['bill_date'] == accepted[1]['due_date'] == '2026-12-10'
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [360, 390])
def test_invoice_drafts_are_scoped_and_late_results_do_not_leak(admin, browser, width):  # noqa: F811
    attempts = []
    accepted = []
    pending_a = []
    pending_success = []
    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page

        def choose(selector, value):
            page.locator(selector).evaluate(
                '(element, selected) => { element.value = selected; element.dispatchEvent(new Event("change", {bubbles: true})); }',
                str(value),
            )
            expect(page.locator(selector)).to_have_value(str(value))

        def mock_json(route, payload, status=200):
            route.fulfill(status=status, content_type='application/json', body=json.dumps(payload))

        page.route('**/api/books/home', lambda route: mock_json(route, {
            'companies': [{'entity_id': 2, 'name': 'Fictional Studio'}],
        }))
        page.route('**/api/finance-ledger/payables/2', lambda route: mock_json(route, {'bills': []}))
        page.route('**/api/finance-ledger/inventory/2', lambda route: mock_json(route, {
            'stock_tracking': True, 'accounts': ['Stock'], 'in_hand': [], 'orders': [
                {'id': 4, 'po_number': 'FICT-PO-A', 'supplier_id': 6, 'supplier': 'Fictional Supplier A', 'items': [], 'amount_paise': 140000},
                {'id': 5, 'po_number': 'FICT-PO-B', 'supplier_id': 6, 'supplier': 'Fictional Supplier A', 'items': [], 'amount_paise': 210000},
                {'id': 6, 'po_number': 'FICT-PO-C', 'supplier_id': 7, 'supplier': 'Fictional Supplier B', 'items': [], 'amount_paise': 320000}],
        }))
        def inventory_route(po_id):
            def handle(route):
                mock_json(route, {'po_id': po_id, 'receipts': [], 'issues': [], 'items': [], 'to_bill_paise': 140000,
                                  'supplier_gstin': True, 'payment_terms_days': None})
            return handle

        for po_id in (4, 5, 6):
            page.route(f'**/api/finance-ledger/inventory/po/{po_id}', inventory_route(po_id))
        page.route('**/api/tickets/81', lambda route: mock_json(route, {
            'items': [], 'can_approve': False, 'status': 'pending',
        }))

        def record_proposal(route):
            data = route.request.post_data_json
            attempts.append(data)
            invoice = data['invoice_number']
            if invoice == 'FICT-INVOICE-A' and len(pending_a) == 0:
                pending_a.append(route)
            elif invoice == 'FICT-INVOICE-A':
                pending_success.append(route)
                accepted.append(data)
            else:
                accepted.append(data)
                mock_json(route, {'ticket_id': 81})

        page.route('**/api/finance-ledger/inventory/po/*/bill', record_proposal)
        screen.open_view('findetail')
        page.get_by_role('tab', name='Stock on orders').tap()
        choose('select[name="vendor"]', '6')
        choose('select[name="order"]', '4')

        form = page.locator('form[data-gk-submit="invbill"]')
        form.get_by_label('Supplier invoice number').fill('FICT-INVOICE-A')
        form.get_by_label('Amount before GST (₹)').fill('1400')
        form.get_by_label('Invoice date').fill('2026-12-10')
        form.get_by_label('Due date').fill('2026-12-25')
        form.get_by_label('Payment terms (days)').fill('15')
        with page.expect_request(lambda request: request.url.endswith('/bill')):
            form.get_by_role('button', name='Draft stock invoice').tap()
        assert len(pending_a) == 1 and len(attempts) == 1
        expect(page.locator('form[data-gk-submit="invbill"] button[type="submit"]')).to_be_disabled()
        expect(page.locator('form[data-gk-submit="invbill"] button[type="submit"]')).to_have_text('Drafting…')
        for name in ('invoice', 'amount', 'bill_date', 'due_date', 'terms'):
            expect(page.locator(f'form[data-gk-submit="invbill"] [name="{name}"]')).to_be_disabled()

        page.evaluate('document.querySelector(\'form[data-gk-submit="invbill"]\').requestSubmit()')
        expect(page.locator('form[data-gk-submit="invbill"] button[type="submit"]')).to_be_disabled()
        expect(page.locator('form[data-gk-submit="invbill"] button[type="submit"]')).to_have_text('Drafting…')
        assert len(attempts) == 1

        choose('select[name="order"]', '5')
        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form).to_be_visible()
        for label in ('Supplier invoice number', 'Amount before GST (₹)', 'Invoice date', 'Due date', 'Payment terms (days)'):
            expect(form.get_by_label(label)).to_have_value('')
        expect(page.get_by_role('alert')).to_have_count(0)

        form.get_by_label('Supplier invoice number').fill('FICT-INVOICE-B')
        form.get_by_label('Amount before GST (₹)').fill('2100')
        form.get_by_label('Invoice date').fill('2026-12-10')
        form.get_by_label('Payment terms (days)').fill('14')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-24')
        form.get_by_label('Due date').fill('2026-12-09')
        form.get_by_role('button', name='Draft stock invoice').tap()
        expect(page.get_by_role('alert')).to_contain_text('Due date cannot be before the invoice date')
        assert len(attempts) == 1

        choose('select[name="vendor"]', '7')
        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form).to_be_visible()
        for label in ('Supplier invoice number', 'Amount before GST (₹)', 'Invoice date', 'Due date', 'Payment terms (days)'):
            expect(form.get_by_label(label)).to_have_value('')
        expect(page.get_by_role('alert')).to_have_count(0)

        pending_a[0].fulfill(status=422, content_type='application/json',
                             body=json.dumps({'detail': 'Fictional rejection for PO A.'}))
        expect(form.get_by_label('Supplier invoice number')).to_have_value('')
        expect(page.get_by_role('alert')).to_have_count(0)

        choose('select[name="vendor"]', '6')
        form = page.locator('form[data-gk-submit="invbill"]')
        choose('select[name="order"]', '4')
        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INVOICE-A')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('1400')
        expect(form.get_by_label('Invoice date')).to_have_value('2026-12-10')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-25')
        expect(form.get_by_label('Payment terms (days)')).to_have_value('15')
        for name in ('invoice', 'amount', 'bill_date', 'due_date', 'terms'):
            expect(form.locator(f'[name="{name}"]')).to_be_enabled()
        expect(page.get_by_role('alert')).to_contain_text('Fictional rejection for PO A')

        with page.expect_request(lambda request: request.url.endswith('/bill')):
            form.get_by_role('button', name='Draft stock invoice').tap()
        assert len(attempts) == 2 and len(accepted) == 1
        assert len(pending_success) == 1
        for name in ('invoice', 'amount', 'bill_date', 'due_date', 'terms'):
            expect(page.locator(f'form[data-gk-submit="invbill"] [name="{name}"]')).to_be_disabled()
        pending_success[0].fulfill(status=200, content_type='application/json',
                                   body=json.dumps({'ticket_id': 81}))
        for name in ('invoice', 'amount', 'bill_date', 'due_date', 'terms'):
            expect(page.locator(f'form[data-gk-submit="invbill"] [name="{name}"]')).to_be_enabled()
        expect(form.get_by_label('Supplier invoice number')).to_have_value('')
        expect(page.get_by_role('alert')).to_have_count(0)
        # One message says where it went, with a way to open it, in place of the old box.
        expect(page.get_by_role('status').filter(has_text='Sent for approval').first).to_be_visible()
        expect(page.get_by_role('button', name='See it')).to_be_visible()

        choose('select[name="order"]', '5')
        form = page.locator('form[data-gk-submit="invbill"]')
        expect(form.get_by_label('Supplier invoice number')).to_have_value('FICT-INVOICE-B')
        expect(form.get_by_label('Amount before GST (₹)')).to_have_value('2100')
        expect(form.get_by_label('Invoice date')).to_have_value('2026-12-10')
        expect(form.get_by_label('Due date')).to_have_value('2026-12-09')
        expect(form.get_by_label('Payment terms (days)')).to_have_value('14')
        expect(page.get_by_role('alert')).to_contain_text('Due date cannot be before the invoice date')
        assert not screen.errors, sorted(screen.errors)
