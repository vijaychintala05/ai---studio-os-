"""Changing the customer statement safely closes an open retainer allocation form."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import Screen, browser  # noqa: F401
from .conftest import write
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts
from .test_m3_receipts import SessionLocal
from studioos.db import GLAccount, Party, SalesAdvanceAllocation


@pytest.mark.parametrize('width', [360, 390])
def test_mobile_customer_switch_closes_retainer_allocation_without_writing(admin, browser, width):
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    with SessionLocal() as db:
        client_b = Party(kind='client', name='Fictional Client B')
        advance_account = GLAccount(entity_id=entity, code='2210', name='Fictional Client Advances',
                                    kind='liability', active=True, posting_allowed=True)
        bank = db.query(GLAccount).filter_by(entity_id=entity, kind='bank').first()
        db.add_all([client_b, advance_account])
        db.commit()
        client_b_id, advance_account_id, bank_id = client_b.id, advance_account.id, bank.id

    invoice = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity, 'client_id': accounts['client_id'], 'project_id': project,
        'invoice_number': 'FICT-M34-INV-A', 'invoice_date': '2026-12-01', 'due_date': '2026-12-31',
        'supply_type': 'intra', 'ar_account_id': accounts['ar_id'],
        'cgst_account_id': accounts['cgst_id'], 'sgst_account_id': accounts['sgst_id'],
        'lines': [{'income_account_id': accounts['rev_id'], 'description': 'Fictional design work',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 0}],
    })
    assert invoice.status_code == 200, invoice.text
    approved_invoice = write(admin, 'post', f"/api/tickets/{invoice.json()['ticket_id']}/approve-and-save",
                             {'confirmed': [], 'note': 'Fictional owner approval'})
    assert approved_invoice.status_code == 200, approved_invoice.text
    retainer = write(admin, 'post', '/api/sales/advances', {
        'entity_id': entity, 'client_id': accounts['client_id'], 'project_id': project,
        'deposit_account_id': bank_id, 'advance_account_id': advance_account_id,
        'amount_paise': 50_000, 'receipt_date': '2026-12-02', 'reference': 'FICT-M34-RET-A',
    })
    assert retainer.status_code == 200, retainer.text
    approved_retainer = write(admin, 'post', f"/api/tickets/{retainer.json()['ticket_id']}/approve-and-save",
                              {'confirmed': [], 'note': 'Fictional owner approval'})
    assert approved_retainer.status_code == 200, approved_retainer.text
    client_a_url = f"/api/sales/clients/{accounts['client_id']}/statement?entity_id={entity}"
    client_b_url = f"/api/sales/clients/{client_b_id}/statement?entity_id={entity}"
    statement_a_before = admin.get(client_a_url).json()
    assert statement_a_before['receivable_paise'] == 100_000
    assert statement_a_before['unallocated_advance_paise'] == 50_000

    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True, is_mobile=True,
                             service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        post_requests = []
        page.on('request', lambda request: post_requests.append(request.url) if request.method == 'POST' else None)
        screen.open_view('receipts')
        page.get_by_label('Client', exact=True).select_option(str(accounts['client_id']))
        expect(page.get_by_text('FICT-M34-RET-A')).to_be_visible()
        expect(page.locator('#toasts')).not_to_contain_text('Retainer form closed. Check Inbox for any application you sent.')
        page.locator('[data-sales-action="apply"]').click()
        expect(page.locator('[data-sales-form="apply"]')).to_be_visible()
        page.get_by_label('Unpaid invoice').select_option(label='FICT-M34-INV-A · ₹1,000.00 due')
        expect(page.get_by_label('Amount to apply (₹)')).to_have_value('500.00')

        with SessionLocal() as db:
            assert db.query(SalesAdvanceAllocation).count() == 0
        page.get_by_label('Client', exact=True).select_option(str(client_b_id))
        expect(page.locator('[data-sales-form="apply"]')).to_have_count(0)
        expect(page.locator('#toasts')).to_contain_text('Retainer form closed. Check Inbox for any application you sent.')
        expect(page.get_by_label('Client', exact=True)).to_have_value(str(client_b_id))
        expect(page.get_by_text('No invoices in this date range.')).to_be_visible()
        with SessionLocal() as db:
            assert db.query(SalesAdvanceAllocation).count() == 0
        statement_a_after_switch = admin.get(client_a_url).json()
        statement_b_after_switch = admin.get(client_b_url).json()
        assert (statement_a_after_switch['receivable_paise'], statement_a_after_switch['unallocated_advance_paise']) == (100_000, 50_000)
        assert (statement_b_after_switch['receivable_paise'], statement_b_after_switch['unallocated_advance_paise']) == (0, 0)

        # Clearing the selected client while Apply retainer is open closes that form too.
        page.get_by_label('Client', exact=True).select_option(str(accounts['client_id']))
        expect(page.get_by_text('FICT-M34-RET-A')).to_be_visible()
        page.locator('[data-sales-action="apply"]').click()
        expect(page.locator('[data-sales-form="apply"]')).to_be_visible()
        page.get_by_label('Unpaid invoice').select_option(label='FICT-M34-INV-A · ₹1,000.00 due')
        expect(page.get_by_label('Amount to apply (₹)')).to_have_value('500.00')
        page.get_by_label('Client', exact=True).select_option('')
        expect(page.locator('[data-sales-form="apply"]')).to_have_count(0)
        expect(page.locator('#toasts')).to_contain_text('Retainer form closed. Check Inbox for any application you sent.')
        expect(page.get_by_label('Client', exact=True)).to_have_value('')
        with SessionLocal() as db:
            assert db.query(SalesAdvanceAllocation).count() == 0
        statement_a_after_clear = admin.get(client_a_url).json()
        assert (statement_a_after_clear['receivable_paise'], statement_a_after_clear['unallocated_advance_paise']) == (100_000, 50_000)
        assert post_requests == []
        assert not screen.errors, sorted(screen.errors)

        # Returning to A still lets the owner review and approve a correct allocation.
        page.get_by_label('Client', exact=True).select_option(str(accounts['client_id']))
        expect(page.get_by_text('FICT-M34-RET-A')).to_be_visible()
        page.locator('[data-sales-action="apply"]').click()
        page.get_by_label('Unpaid invoice').select_option(label='FICT-M34-INV-A · ₹1,000.00 due')
        expect(page.get_by_label('Amount to apply (₹)')).to_have_value('500.00')
        expect(page.locator('[data-sales-total]')).to_contain_text('Remaining after this payment ₹500.00')
        page.get_by_role('button', name='Send for approval').click()
        tickets = admin.get('/api/tickets?status=pending').json()
        assert len(tickets) == 1, tickets
        assert any(url.endswith('/api/sales/advances/allocate') for url in post_requests), post_requests
        approved = write(admin, 'post', f"/api/tickets/{tickets[0]['id']}/approve-and-save",
                         {'confirmed': [], 'note': 'Fictional owner approval'})
        assert approved.status_code == 200, approved.text
        statement = admin.get(f"/api/sales/clients/{accounts['client_id']}/statement?entity_id={entity}").json()
        assert statement['advances'][0]['remaining_paise'] == 0
        assert statement['invoices'][0]['owed_paise'] == 50_000
        assert not screen.errors, sorted(screen.errors)
