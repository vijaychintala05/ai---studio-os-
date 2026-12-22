import pytest
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser
from .conftest import write
from .test_m2_bill_form import _setup_company_and_vendor
from .test_m3_invoices import _setup_sales_accounts
from studioos.db import AccountingEntity, Party, Project, SalesCreditNote, SessionLocal

@pytest.mark.parametrize('width', [360,390])
def test_client_credit_invoice_choices(admin,browser,width):
    entity,*_ = _setup_company_and_vendor(admin)
    a = _setup_sales_accounts(entity)
    with SessionLocal() as db:
        p = Party(kind='client',name='Fictional Maple Client')
        db.add(p); db.commit(); other=p.id
    for name, party in [('FICT-ALPHA', a['client_id']), ('FICT-BETA', other), ('FICT-REVERSED', a['client_id'])]:
        _invoice(admin, entity, a, name, party)
    invoices = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices']
    reversed_id = next(i['id'] for i in invoices if i['invoice_number'] == 'FICT-REVERSED')
    reversal = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'sales_reverse_invoice', 'evidence': 'Fictional reversal',
        'data': {'invoice_id': reversed_id, 'reason': 'Fictional correction'}})
    assert reversal.is_success, reversal.text
    assert write(admin, 'post', f"/api/tickets/{reversal.json()['ticket_id']}/approve-and-save", {}).is_success
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as ctx:
        screen=Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        page=screen.page
        screen.open_view('sales')
        page.get_by_role('button',name='New credit note',exact=False).first.click()
        party=page.locator('select[name="party_id"]')
        invoice=page.locator('select[name="invoice_id"]')
        expect(party).to_be_visible()
        posts=[]
        page.on('request', lambda r: posts.append(r.url) if r.method=='POST' else None)
        expect(invoice.locator('option')).to_have_count(1)
        page.locator('input[name="amount"]').fill('123.45')
        page.locator('input[name="reason"]').fill('Fictional service adjustment')
        party.select_option(str(a['client_id']))
        opts=invoice.locator('option').all_text_contents()
        assert not any('FICT-REVERSED' in x for x in opts)
        assert any('FICT-ALPHA' in x for x in opts)
        wrong=any('FICT-BETA' in x for x in opts)
        invoice.select_option(label=next(x for x in opts if 'FICT-ALPHA' in x))
        page.evaluate('render()')
        expect(invoice.locator('option:checked')).to_contain_text('FICT-ALPHA')
        expect(party).to_have_value(str(a['client_id']))
        party.select_option(str(other))
        second=invoice.locator('option').all_text_contents()

        expect(invoice).to_have_value('')
        assert any('FICT-BETA' in x for x in second)
        expect(page.locator('input[name="amount"]')).to_have_value('123.45')
        expect(page.locator('input[name="reason"]')).to_have_value('Fictional service adjustment')
        invoice.select_option(label=next(x for x in second if 'FICT-BETA' in x))
        invoice.select_option('')
        page.evaluate('render()')
        expect(invoice).to_have_value('')
        party.select_option('')
        expect(invoice.locator('option')).to_have_count(1)
        assert not posts
        assert not wrong and not any('FICT-ALPHA' in x for x in second), 'Invoice picker offers another customer’s invoice'

        # Actually submit one fictional, valid linked credit; approval is still required.
        party.select_option(str(other))
        invoice.select_option(label=next(x for x in second if 'FICT-BETA' in x))
        page.locator('[name="number"]').fill(f'FICT-CN-{width}')
        page.locator('[name="date"]').fill('2026-12-20')
        page.locator('[name="income_account_id"]').select_option(str(a['rev_id']))
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/api/sales/credit-notes')) as response:
            page.get_by_role('button', name='Send for approval').click()
        assert response.value.ok, response.value.text()
        assert len(posts) == 1
        with SessionLocal() as db:
            assert db.query(SalesCreditNote).count() == 0
        ticket = response.value.json()['ticket_id']
        assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save', {}).is_success
        with SessionLocal() as db:
            saved = db.query(SalesCreditNote).one()
            assert saved.client_id == other
            assert saved.invoice_id == next(i['id'] for i in invoices if i['invoice_number'] == 'FICT-BETA')
            assert saved.taxable_paise == 12345


def _invoice(admin, entity, accounts, number, party):
    made = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity, 'client_id': party, 'invoice_number': number,
        'invoice_date': '2026-12-05', 'due_date': '2026-12-31', 'supply_type': 'intra',
        'ar_account_id': accounts['ar_id'], 'cgst_account_id': accounts['cgst_id'],
        'sgst_account_id': accounts['sgst_id'],
        'lines': [{'income_account_id': accounts['rev_id'], 'description': 'Fictional design',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100000, 'tax_rate_bps': 0}]})
    assert made.is_success, made.text
    approved = write(admin, 'post', f"/api/tickets/{made.json()['ticket_id']}/approve-and-save", {})
    assert approved.is_success, approved.text


@pytest.mark.parametrize('width', [360,390])
def test_client_credit_project_company_and_late_read(admin,browser,width):
    from urllib.parse import urlsplit
    from time import monotonic
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    a = _setup_sales_accounts(entity)
    with SessionLocal() as db:
        first = db.get(AccountingEntity, entity)
        second = AccountingEntity(name='Fictional Second Studio', created_ticket_id=first.created_ticket_id)
        db.add(second)
        db.flush()
        second_id = second.id
        db.commit()
    b = _setup_sales_accounts(second_id)
    config = write(admin, 'post', '/api/books/tax/settings', {
        'entity_id': second_id, 'gstin': '', 'state_code': '29',
        'tds_deductor_active': False, 'composition_scheme': False,
    })
    assert config.is_success, config.text
    assert write(admin, 'post', f"/api/tickets/{config.json()['ticket_id']}/approve-and-save", {}).is_success
    with SessionLocal() as db:
        p = db.get(Project, project)
        p.company_id = second_id
        p.client_id = b['client_id']
        db.commit()
    _invoice(admin, entity, a, 'FICT-A', a['client_id'])
    _invoice(admin, entity, a, 'FICT-OTHER-COMPANY-B', b['client_id'])
    _invoice(admin, second_id, b, 'FICT-SECOND', b['client_id'])
    with browser.new_context(viewport={'width':width,'height':820},has_touch=True,is_mobile=True,service_workers='block') as ctx:
        screen = Screen(ctx,admin,timeout=20000,wait_until='domcontentloaded')
        page = screen.page
        screen.open_view('sales')
        company = page.locator('[name="sales_company"]')
        expect(company).to_have_value(str(entity))
        page.get_by_role('button',name='New credit note',exact=False).first.click()
        party = page.locator('[name="party_id"]')
        invoice = page.locator('[name="invoice_id"]')
        project_field = page.locator('[name="project_id"]')
        party.select_option(str(a['client_id']))
        invoice.select_option(label=next(t for t in invoice.locator('option').all_text_contents() if 'FICT-A' in t))
        page.locator('[name="reason"]').fill('Fictional correction retained')
        page.locator('[name="amount"]').fill('123.45')
        pending = []
        posts = []
        page.on('request', lambda r: posts.append(r.url) if r.method == 'POST' else None)
        pattern = f'**/api/sales/invoices?entity_id={second_id}'
        page.route(pattern, lambda route: pending.append(route))

        def take_pending():
            # Request notification can precede the intercepted route callback.
            deadline = monotonic() + 5
            while not pending and monotonic() < deadline:
                page.wait_for_timeout(20)
            assert pending, 'Expected the actual intercepted read'
            return pending.pop(0)
        with page.expect_request(lambda req: req.url.endswith(f'/api/sales/invoices?entity_id={second_id}')):
            project_field.select_option(str(project))
        expect(invoice).to_be_disabled()
        expect(party).to_have_value(str(b['client_id']))
        project_field.select_option('')
        expect(party).to_have_value(str(a['client_id']))
        expect(invoice).to_be_enabled()
        expect(invoice.locator('option')).to_have_count(2)
        # The old cross-company reply cannot replace the current client's options.
        late = take_pending()
        u = urlsplit(late.request.url)
        late.fulfill(json=admin.get(u.path+'?'+u.query).json())
        page.wait_for_load_state('networkidle')
        expect(invoice.locator('option').last).to_contain_text('FICT-A')
        expect(invoice).to_have_value('')
        # Fail once, then retry with the current company's real local response.
        with page.expect_request(lambda req: req.url.endswith(f'/api/sales/invoices?entity_id={second_id}')):
            project_field.select_option(str(project))
        take_pending().fulfill(status=503,json={'detail':'Fictional timeout'})
        expect(page.get_by_role('button',name='Try again')).to_be_visible()
        with page.expect_request(lambda req: req.url.endswith(f'/api/sales/invoices?entity_id={second_id}')):
            page.get_by_role('button',name='Try again').click()
        retry = take_pending()
        u = urlsplit(retry.request.url)
        retry.fulfill(json=admin.get(u.path+'?'+u.query).json())
        expect(invoice).to_be_enabled()
        expect(invoice.locator('option')).to_have_count(2)
        expect(invoice.locator('option').last).to_contain_text('FICT-SECOND')
        expect(invoice).to_have_value('')
        invoice.select_option(label=invoice.locator('option').last.text_content())
        page.evaluate('render()')
        expect(invoice.locator('option:checked')).to_contain_text('FICT-SECOND')
        expect(party).to_have_value(str(b['client_id']))
        project_field.select_option('')
        expect(party).to_have_value(str(a['client_id']))
        expect(invoice).to_have_value('')
        page.unroute(pattern)
        company.select_option(str(second_id))
        expect(party).to_have_value(str(a['client_id']))
        expect(invoice.locator('option')).to_have_count(1)
        party.select_option(str(b['client_id']))
        expect(invoice.locator('option').last).to_contain_text('FICT-SECOND')
        expect(page.locator('[name="reason"]')).to_have_value('Fictional correction retained')
        expect(page.locator('[name="amount"]')).to_have_value('123.45')
        assert not posts
