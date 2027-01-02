"""Exercise production screens in Chromium against an in-process fictional app."""
import json
import os
from pathlib import Path
import re
import socket
from threading import Event, Thread
import time
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
import pytest
import uvicorn
from studioos import intake_core, intake_wiring
from studioos.ai_usage import last_call
from studioos import providers, turn_worker
from studioos.db import ChatMessage, SessionLocal, SiteReport, User

from .conftest import approved_form, write
from .test_chat_conversation_mode import ai, make_records, tickets  # noqa: F401  (fixture)
from .provider_replies import Reply, use_provider
from .test_chat_search import upload as upload_search_document
from .test_intake_document_files import PNG as CHAT_PHOTO
from .test_m3_ui_reports import post_example_invoice
from .test_snag_photos import png
from .test_stagea_new_types import park
from .test_v0100_one_graph import add_user, client_for, install
from .test_v0120_views_app import _issue
from .test_v098_universal_accounting import finance_setup
from .test_v0914_chart_of_accounts import books
from .test_v098_universal_accounting import vendor
from .test_v0910_inventory_reconciliation import evidence_doc


ORIGIN = 'https://studioos.test'
ROLES = ('admin', 'manager', 'accounts', 'architect', 'site_engineer', 'viewer')
REPORT_EXPORTS = {
    'pnl': 'pnl', 'bs': 'balance-sheet', 'tb': 'trial-balance', 'proj': 'project-profitability',
    'cf': 'cash-flow', 'ar': 'ar-ageing', 'ap': 'ap-ageing', 'sbc': 'sales-by-client', 'pbs': 'purchases-by-supplier', 'gstr1': 'gstr1', 'gstr3b': 'gstr3b',
    'tds': 'tds-register', 'bva': 'budget-vs-actual',
}
FORM_FAILURES: set[str] = set()


@pytest.mark.parametrize('width', [390, 1280])
def test_home_hub_opens_project_and_covers_home_tabs(admin, browser, width):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Courtyard'}).json()
    approved_form(admin, 'post', '/api/tasks', {
        'title': 'Review courtyard plans', 'project_id': project['id'],
        'assignee': 'StudioOS Administrator', 'due_date': '2020-01-01',
    })
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block',
                             reduced_motion='reduce') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        expect(page.get_by_role('region', name='Studio snapshot')).to_be_visible()
        expect(page.get_by_role('heading', name='Project health')).to_be_visible()
        expect(page.get_by_role('heading', name='Active projects')).to_be_visible()
        page.get_by_role('button', name='Fictional Courtyard', exact=True).click()
        expect(page.locator('#mainContent').get_by_role('heading', name='Fictional Courtyard').first).to_be_visible()

        screen.open_view('home')
        page.get_by_role('button', name='Jump to', exact=True).click()
        pin = page.get_by_role('button', name='Pin Tasks', exact=True)
        pin.click()
        expect(pin).to_have_attribute('aria-pressed', 'true')
        page.keyboard.press('Escape')
        page.get_by_role('button', name='Jump to', exact=True).click()
        expect(page.locator('.studio-destination [data-view]').first).to_have_text('Tasks')
        page.get_by_role('searchbox', name='Search destinations').fill('courtyard')
        page.locator('#studio-jump').get_by_role('button', name='Fictional Courtyard', exact=True).click()
        expect(page.locator('#mainContent').get_by_role('heading', name='Fictional Courtyard').first).to_be_visible()
        screen.open_view('home')
        expect(page.get_by_role('button', name='Resume Fictional Courtyard')).to_be_visible()
        for figure in ('Active projects', 'Open tasks', 'Approvals waiting', 'Budget alerts'):
            expect(page.locator('.hub-home-snapshot .hub-metric').filter(has_text=figure)).to_have_count(1)
        # the phone's bottom bar now has the same name, so say which of the two is meant
        page.locator('[data-home="ask"]').click()
        drawer = page.get_by_role('dialog', name='Ask Sensy')
        expect(drawer.get_by_role('textbox', name='Message')).to_be_visible()
        drawer.get_by_role('button', name='Close panel').click()
        expect(drawer).to_be_hidden()

        tabs = page.get_by_role('navigation', name='Home screens')

        def home_screen(name):                # a phone lists an area's screens from the round button, not along the top
            if width < 600:
                page.get_by_role('button', name='Screens here').click()
                page.locator('#subMenu').get_by_role('button', name=name, exact=True).click()
            else:
                tabs.get_by_role('button', name=name, exact=True).click()

        home_screen('Today')
        agenda = page.get_by_role('group', name='Filter agenda')
        page.get_by_role('textbox', name='Your evening status').fill('Fictional update to keep')
        agenda.get_by_role('button', name='Overdue 1').click()
        expect(page.get_by_role('textbox', name='Your evening status')).to_have_value('Fictional update to keep')
        task = page.get_by_role('button', name='Review courtyard plans', exact=True)
        expect(task).to_be_visible()
        task.click()
        expect(page.get_by_role('dialog', name=re.compile('Review courtyard plans'))).to_be_visible()
        page.locator('#senseDrawerClose').click()
        agenda.get_by_role('button', name='Due today 0').click()
        expect(task).to_have_count(0)
        home_screen('Home')
        page.get_by_role('button', name='Finish evening update').click()
        expect(page.get_by_role('textbox', name='Your evening status')).to_have_value('Fictional update to keep')

        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/time/entries') as entries:
            home_screen('My time')
        assert parse_qs(urlsplit(entries.value.url).query)['user_id'] == [str(admin.get('/api/auth/me').json()['user']['id'])]
        expect(page.get_by_role('region', name='Time summary')).to_be_visible()
        expect(page.get_by_role('button', name='Start timer')).to_be_visible()
        expect(page.get_by_role('tab', name='Add time')).to_be_visible()
        page.get_by_role('tablist', name='Related screens').get_by_role('tab', name='Expense claims', exact=True).click()
        expect(page.get_by_role('heading', name='My claims', exact=True)).to_be_visible()

        expect(tabs.get_by_role('button', name='Overview', exact=True)).to_have_count(0)   # Overview was folded into Home
        home_screen('Home')
        expect(page.get_by_role('region', name='Studio snapshot')).to_be_visible()
        home_screen('Dashboards')
        expect(page.get_by_role('heading', name='Ask about your records')).to_be_visible()
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/views/ask') as response:
            page.get_by_role('button', name='Expenses this month by project', exact=True).click()   # what someone who works with money is offered
        assert response.value.ok
        expect(page.get_by_role('textbox', name='Your question')).to_have_value('Expenses this month by project')
        expect(page.get_by_role('region', name='Saved dashboards')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [320, 360, 390, 430, 768, 1024, 1280, 1440, 1920])
def test_home_shortcuts_are_reachable_across_screen_sizes(admin, browser, width):
    with browser.new_context(viewport={'width': width, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('home')
        page = screen.page
        rail = page.get_by_role('complementary', name='Home actions')
        quick = rail.get_by_role('region', name='Quick studio actions')
        jump = rail.get_by_role('region', name='Jump to')
        trigger = rail.get_by_role('button', name='Quick actions', exact=True)
        expect(trigger).to_be_in_viewport()
        tabs = page.get_by_role('navigation', name='Home screens')
        if width < 600:                       # no tabs along the top of a phone: the round button lists the Home screens
            expect(tabs).to_be_hidden()
            page.get_by_role('button', name='Screens here').click()
            expect(page.locator('#subMenu').get_by_role('button', name='Dashboards')).to_be_in_viewport()
            page.keyboard.press('Escape')
            expect(page.locator('#subMenu')).to_be_hidden()
        else:
            expect(tabs.get_by_role('button', name='Dashboards')).to_be_in_viewport()
            assert tabs.evaluate('strip => strip.scrollWidth <= strip.clientWidth')
        expect(page.locator('.hub-metric').first).to_be_in_viewport()
        if width <= 430:
            assert rail.evaluate('el => el.offsetHeight <= 60')
            # Tiles are compact rows on a phone (the strip grows with the number of figures, not with a fixed height).
            assert page.locator('.hub-home-snapshot .hub-metric').evaluate_all('tiles => tiles.every(t => t.offsetHeight <= 80)')
            assert page.locator('.studio-focus').evaluate('el => el.getBoundingClientRect().bottom <= 720')
            expect(rail.get_by_role('button', name='Ask Sensy')).to_be_in_viewport()
        trigger.click()
        expect(quick.get_by_role('button', name='New task')).to_be_in_viewport()
        page.keyboard.press('Escape')
        expect(quick).to_be_hidden()
        expect(trigger).to_be_focused()
        assert rail.locator('button:visible').evaluate_all(
            '(buttons) => buttons.every(b => b.offsetHeight >= 44 && b.scrollWidth <= b.clientWidth)')
        primary = page.locator('.studio-focus .btn-primary')
        expect(primary).to_have_text('Open Today')
        assert 44 <= primary.evaluate('button => button.offsetHeight') <= 64
        card = page.locator('.hub-metric').filter(has_text='Active projects')
        expect(card).to_be_visible()
        assert card.evaluate('''el => {
            el.scrollIntoView({block: "center"});
            const box = el.getBoundingClientRect();
            return document.elementFromPoint(box.left + 14, box.top + 14)?.closest("button")?.dataset.view === "projects";
        }''')
        page.locator('.studio-tools').scroll_into_view_if_needed()
        jump_button = rail.get_by_role('button', name='Jump to', exact=True)
        expect(jump_button).to_be_in_viewport()
        jump_button.click()
        expect(jump.get_by_role('button', name='Projects', exact=True)).to_be_in_viewport()
        search = rail.get_by_role('searchbox')
        expect(search).to_be_focused()
        search.fill('zzz')
        expect(rail.get_by_role('status')).to_have_text('No matches')
        search.fill('proj')
        expect(jump.get_by_role('button', name='Projects', exact=True)).to_be_visible()
        search.press('ArrowDown')
        expect(jump.get_by_role('button', name='Projects', exact=True)).to_be_focused()
        expect(quick).to_be_hidden()
        page.keyboard.press('Escape')
        expect(jump).to_be_hidden()
        trigger.click()
        expect(quick.get_by_role('button', name='New task')).to_be_in_viewport()
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('role', ROLES)
def test_home_role_destinations_and_small_screen_layout(admin, browser, role):
    username = f'fictional.hub.{role}'
    if role != 'admin':
        add_user(admin, username, role)
    client = admin if role == 'admin' else client_for(username)
    try:
        with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
            screen = Screen(context, client)
            screen.open_view('home')
            page = screen.page
            expect(page.locator('.studio-home')).to_be_visible()
            if role == 'viewer':
                expect(page.locator('#senseQuickNewBtn')).to_be_hidden()
                expect(page.locator('#ovButtons [data-kind="newform"]')).to_have_count(0)
            page.evaluate("document.documentElement.dataset.theme = 'dark'")
            page.get_by_role('button', name='Jump to', exact=True).click()
            expect(page.get_by_role('searchbox', name='Search destinations')).to_be_visible()
            assert page.locator('#studio-jump [data-view]').evaluate_all(
                '(links) => links.length > 0 && links.every(link => navCanOpen(link.dataset.view))')
            page.keyboard.press('Escape')
            assert page.locator('.studio-home').evaluate('el => el.scrollWidth <= el.clientWidth')
            assert not screen.errors, sorted(screen.errors)
    finally:
        if client is not admin:
            client.close()


@pytest.mark.parametrize('width', [320, 390, 599, 600, 768, 1024, 1280, 1440])
def test_compact_shell_navigation(admin, browser, width):
    with browser.new_context(viewport={'width': width, 'height': 820}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        header = page.locator('.topbar')
        assert header.evaluate('el => el.offsetHeight <= 60 && el.scrollWidth <= el.clientWidth')
        expect(header.locator('#envLabel')).to_be_in_viewport()
        expect(header.get_by_role('button', name='Choose project')).to_be_in_viewport()
        header.get_by_role('button', name=re.compile('^Notices')).click()
        expect(page.locator('.notify-panel')).to_be_in_viewport()
        page.keyboard.press('Escape')
        expect(page.locator('.notify-panel')).to_be_hidden()
        header.get_by_role('button', name='Search', exact=True).click()
        expect(page.locator('#ovQuery')).to_be_visible()
        page.keyboard.press('Escape')
        page.locator('#senseQuickNewBtn').click()
        expect(page.locator('#senseQuickNewMenu').get_by_role('menuitem', name='Task', exact=True)).to_be_in_viewport()
        page.keyboard.press('Escape')
        if width < 600:
            page.locator('[data-shell-tab="projects"]').click()
            page.get_by_role('button', name='Screens here').click()
            page.locator('#subMenu [data-view="site"]').click()
            expect(page.locator('#breadcrumb')).to_have_text('Site reports')
            assert page.locator('#tabBar').evaluate('el => el.offsetHeight === 56')
            page.locator('[data-shell-tab="me"]').click()
            expect(page.locator('.me-actions')).to_be_visible()
        elif width >= 1280:
            page.locator('[popovertarget="studio-jump"]').first.click()
            page.get_by_role('button', name='Pin Tasks', exact=True).click()
            page.get_by_role('button', name='Pin Projects', exact=True).click()
            page.keyboard.press('Escape')
            page.get_by_role('button', name='Move Projects up').click()
            expect(page.locator('#shellPins [data-view]').first).to_have_text('Projects')
            page.keyboard.press('Control+k')
            expect(page.locator('#ovResults [data-nav-go]').first).to_contain_text('Projects')
            expect(page.locator('#ovResults [data-ov="new"]').first).to_be_visible()
            page.keyboard.press('Escape')
            page.locator('#mainNav [data-section="projects"]').click()
            page.locator('#sectionTabs [data-view="site"]').click()
            page.locator('#mainNav [data-section="home"]').click()
            page.locator('#mainNav [data-section="projects"]').click()
            expect(page.locator('#sectionTabs [aria-current="page"]')).to_have_text('Site reports')
            page.locator('#navCollapse').click()
            expect(page.locator('#sidebar')).to_have_class(re.compile('rail'))
            page.locator('#navCollapse').click()
        assert not screen.errors, sorted(screen.errors)


def test_home_prioritizes_pending_approvals(admin, browser):
    assert write(admin, 'post', '/api/projects', {'name': 'Fictional Pavilion'}).is_success
    with browser.new_context(viewport={'width': 360, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('home')
        page = screen.page
        primary = page.locator('.studio-focus .btn-primary')
        expect(primary).to_have_text('Review approvals')
        expect(primary).to_be_in_viewport()
        expect(page.locator('.studio-focus')).to_contain_text('Approvals waiting')
        expect(page.locator('.hm-clear')).to_contain_text('Nothing waiting')
        expect(page.locator('.hm-clear-pill').first).to_be_visible()
        primary.click()
        page.wait_for_function("state.view === 'tickets'")
        assert not screen.errors, sorted(screen.errors)


def test_home_quick_actions_open_the_existing_forms_and_destinations(admin, browser):
    books(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        actions = page.get_by_role('region', name='Quick studio actions')
        page.get_by_role('button', name='Quick actions', exact=True).click()
        actions.get_by_role('button', name='New task', exact=True).click()
        expect(page.get_by_role('dialog', name='Create task')).to_be_visible()
        page.keyboard.press('Escape')
        for label, destination in (
            ('Supplier bill', '#bkBillForm'),
            ('New supplier', '#bkVendorForm'),
        ):
            page.get_by_role('button', name='Quick actions', exact=True).click()
            actions.get_by_role('button', name=label, exact=True).click()
            expect(page.locator(destination)).to_be_visible()
            page.locator('#senseDrawerClose').click()
            expect(page.locator('#senseDrawer')).to_be_hidden()
        page.get_by_role('button', name='Quick actions', exact=True).click()
        actions.get_by_role('button', name='Pay bills due', exact=True).click()             # a page of its own, not a panel over Home
        expect(page.get_by_role('heading', name='Bills due & Pay', exact=True)).to_be_visible()
        expect(page.locator('#mainContent .bk-due-page')).to_be_visible()
        screen.open_view('home')
        page.get_by_role('button', name='Quick actions', exact=True).click()
        actions.get_by_role('button', name='New project', exact=True).click()
        expect(page.locator('#entryDialog #f-name')).to_be_visible()
        page.keyboard.press('Escape')
        page.get_by_role('button', name='Quick actions', exact=True).click()
        actions.get_by_role('button', name='Review inbox', exact=True).click()
        expect(page.get_by_role('heading', name='Change requests', exact=True)).to_be_visible()
        screen.open_view('home')
        page.get_by_role('button', name='Quick actions', exact=True).click()
        actions.get_by_role('button', name='Open Books', exact=True).click()
        expect(page.locator('#mainContent').get_by_role('heading', name=re.compile('Books')).first).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_home_site_actions_open_the_forms_and_send_a_photo_to_inbox(browser, site, tmp_path, monkeypatch):
    _, _, engineer, _, _ = site
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path))
    monkeypatch.setattr(intake_wiring, 'SCANNER', intake_core.FakeScanner())
    with browser.new_context(viewport={'width': 390, 'height': 820}, service_workers='block') as context:
        screen = Screen(context, engineer)
        screen.open_view('home')
        page = screen.page
        actions = page.get_by_role('region', name='Site actions')
        for label, field in (('Log site report', 'Work done'), ('Record expense', 'What was it for?')):
            page.get_by_role('button', name='Quick actions', exact=True).click()
            actions.get_by_role('button', name=label, exact=True).click()
            expect(page.locator('dialog[open]').get_by_role('textbox', name=field, exact=False)).to_be_visible()
            page.keyboard.press('Escape')
        with page.expect_file_chooser() as chooser:
            page.get_by_role('button', name='Quick actions', exact=True).click()
            actions.get_by_role('button', name='Take photo', exact=True).click()
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/intake/upload') as upload:
            chooser.value.set_files({'name': 'fictional-courtyard-photo.png', 'mimeType': 'image/png', 'buffer': png()})
        assert upload.value.ok
        expect(page.get_by_text('Photo added to your inbox.', exact=True)).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [1280, 1600])
def test_ask_drawer_on_home_shows_sent_message_and_reply(admin, browser, width):
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('home')
        page = screen.page
        page.get_by_role('button', name='Ask', exact=True).click()
        drawer = page.get_by_role('dialog', name='Ask Sensy')
        question = 'List my projects.'
        message = drawer.get_by_role('textbox', name='Message')
        message.fill(question)
        if width >= 1440:
            expect(drawer).to_have_attribute('aria-modal', 'false')
            drawer.get_by_role('button', name='Wider').click()
            expect(drawer).to_have_css('width', '540px')
            assert page.locator('.shell').bounding_box()['width'] <= width - 540
            page.locator('#sectionTabs [data-view="today"]').click()
            expect(message).to_have_value(question)
        drawer.get_by_role('button', name='Send', exact=True).click()

        conversation = drawer.get_by_role('log', name='Conversation')
        expect(conversation.get_by_text(question, exact=True)).to_be_visible()
        expect(conversation.locator('.cx-msg.ai')).to_contain_text('No projects')
        expect(message).to_have_value('')
        assert not screen.errors, sorted(screen.errors)


def test_chat_company_followup_reopens_and_opens_chart(admin, browser, monkeypatch):
    from .test_v098_universal_accounting import propose, save

    monkeypatch.delenv('STUDIOOS_CHAT_CARDS', raising=False)
    _, entity_id = books(admin)
    save(admin, propose(admin, 'finance_setup', {
        'state_code': '29', 'entity_name': 'Fictional Other Studio', 'expense_code': '5000', 'ap_code': '2100',
        'bank_code': '1000', 'bank_name': 'Fictional Other Bank', 'bank_masked': '****1234',
    }))
    companies = admin.get('/api/finance-ledger/entities').json()
    company = next(row['name'] for row in companies if row['id'] == entity_id)
    account = admin.get(f'/api/finance-ledger/chart/{entity_id}').json()['accounts'][0]['name']
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('show chart of accounts')
        page.locator('#chatSend').click()
        expect(page.get_by_text('Which company?', exact=False)).to_be_visible()
        page.locator('#chatInput').fill(company)
        page.locator('#chatSend').click()
        expect(page.locator('.cx-msg.ai').last.get_by_text(account, exact=False)).to_be_visible()
        page.locator('[data-action="cx-open-session"]').first.click()      # a wide screen keeps past chats beside the chat
        expect(page.locator('.cx-msg.ai').last.get_by_text(account, exact=False)).to_be_visible()
        page.locator('.cx-msg.ai').last.get_by_role('button', name='Open Chart of accounts').click()
        expect(page.locator('#mainContent').get_by_text('Chart of accounts', exact=False).first).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as playwright:
        options = {'args': ['--use-fake-device-for-media-stream']}
        if os.environ.get('STUDIOOS_CHROMIUM'):
            options['executable_path'] = os.environ['STUDIOOS_CHROMIUM']
        else:
            # Playwright's default headless build cannot record audio ("Not supported"); this runs full Chromium headless.
            options['channel'] = 'chromium'
        instance = playwright.chromium.launch(**options)
        yield instance
        instance.close()


def give_email(client):
    """Everyone needs an email address, and a finished profile, before StudioOS opens; tests that are not about that start with both."""
    me = client.get('/api/auth/me')
    if me.status_code == 200 and me.json().get('email_needed'):
        assert write(client, 'post', '/api/auth/email', {'email': f'person{me.json()["user"]["id"]}@example.com'}).status_code == 200
    if me.status_code == 200 and me.json().get('profile_needed'):
        profile = client.get('/api/me/profile').json()
        assert write(client, 'put', '/api/me/profile', {'display_name': profile['display_name'] or profile['username'],
                                                        'phone': '9876543210'}).status_code == 200


class Screen:
    def __init__(self, context, client, timeout=5000, wait_until='load'):
        self.client = client
        self.errors = set()
        self.page = context.new_page()
        self.page.set_default_timeout(timeout)
        self.page.set_default_navigation_timeout(timeout)
        self.page.on('pageerror', lambda error: self.errors.add(f'JavaScript: {error}'))
        self.page.on('console', self.console)
        self.page.on('response', self.response)
        self.page.route('**/*', self.relay)
        give_email(client)
        self.page.goto(ORIGIN, wait_until=wait_until, timeout=timeout)
        expect(self.page.locator('#mainContent :is(h1, #chatInput)').first).to_be_visible(timeout=timeout)

    def relay(self, route):
        request = route.request
        url = urlsplit(request.url)
        if f'{url.scheme}://{url.netloc}' != ORIGIN:
            route.abort()
            return
        headers = {'X-CSRF-Token': self.client.cookies.get('studioos_csrf', '')}
        if content_type := request.headers.get('content-type'):
            headers['Content-Type'] = content_type
        if language := request.headers.get('x-studioos-language'):
            headers['X-StudioOS-Language'] = language
        path = url.path + ('?' + url.query if url.query else '')
        response = self.client.request(request.method, path, content=request.post_data_buffer, headers=headers)
        route.fulfill(status=response.status_code, body=response.content, headers={
            name: response.headers[name] for name in ('content-type', 'content-security-policy')
            if name in response.headers
        })

    def console(self, message):
        # HTTP errors have structured response events with the method and URL.
        if message.type == 'error' and not re.fullmatch(
            r'Failed to load resource: the server responded with a status of \d{3}.*', message.text,
        ):
            self.errors.add(f'Console: {message.text}')

    def response(self, response):
        if response.status == 404 or response.status >= 500:
            self.errors.add(f'{response.status} {response.request.method} {urlsplit(response.url).path}')

    def open_view(self, view):
        self.page.evaluate('(view) => switchView(view)', view)
        self.ready()

    def ready(self):
        expect(self.page.locator('.loading:visible')).to_have_count(0)


def test_admin_can_view_ai_usage_and_save_a_priced_model(admin, browser, ai, monkeypatch):
    make_records(admin)
    monkeypatch.setenv('STUDIOOS_MODEL_RATES', json.dumps({
        'openai:fictional-fast': {'input': '0.10', 'output': '0.20'},
    }))
    context = browser.new_context(viewport={'width': 430, 'height': 900}, service_workers='block')
    try:
        screen = Screen(context, admin)
        screen.open_view('settings')
        screen.page.get_by_role('button', name='View AI usage and quality').click()
        expect(screen.page.get_by_text('No metered calls in this period.')).to_be_visible()
        model = screen.page.get_by_label('Model for simple messages')
        model.select_option('fictional-fast')
        with screen.page.expect_response(lambda response: response.url.endswith('/ai-experience/routing')) as saved:
            screen.page.get_by_role('button', name='Save model choices').click()
        assert saved.value.status == 200
        with screen.page.expect_response(lambda response: response.url.endswith('/ai-experience')) as refreshed:
            screen.page.get_by_role('button', name='Refresh usage').click()
        assert refreshed.value.status == 200
        expect(model).to_have_value('fictional-fast')
        assert not screen.errors
    finally:
        context.close()


@pytest.mark.parametrize('width', [360, 390])
def test_work_mgmt_rfi_draft_survives_status_recovery_and_pending_save(admin, browser, width):
    from tests.test_work_management import _make_project

    first_project = _make_project('Fictional M36 Current First Project')
    second_project = _make_project('Fictional M36 Current Second Project')
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('workmgmt')
        page.get_by_role('button', name='RFIs & BOQ').click()

        form = page.locator('#wmRfiForm')
        new = page.get_by_role('button', name='New RFI or submittal')
        new.click()
        form.locator('[name=project_id]').select_option(str(first_project))
        form.locator('[name=rfi_no]').fill('M36-RFI-001')
        form.locator('[name=title]').fill('Fictional first RFI')
        with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/api/work-mgmt/rfis')):
            form.get_by_role('button', name='Save RFI').click()
        expect(page.locator('#mainContent tr').filter(has_text='M36-RFI-001')).to_be_visible()
        expect(form).to_have_count(0)                          # saved: the form is gone, and the next one starts empty
        new.click()
        expect(form.locator('[name=title]')).to_have_value('')
        form.locator('[name=project_id]').select_option(str(second_project))
        form.locator('[name=rfi_no]').fill('M36-SUB-002')
        form.locator('[name=kind]').select_option('submittal')
        form.locator('[name=title]').fill('Fictional pending material submittal')
        form.locator('[name=due_date]').fill('2026-12-24')

        page.keyboard.press('Escape')                          # closed half way: what was typed is kept for the next opening
        expect(form).to_have_count(0)
        first_row = page.locator('#mainContent tr').filter(has_text='M36-RFI-001')
        status = first_row.get_by_role('combobox', name='Change status')
        status_endpoint = '/api/work-mgmt/rfis/' + status.get_attribute('data-wm-status').split(':')[1]
        status.evaluate('(node) => { window.__m36OldStatus = node; }')
        with page.expect_response(lambda response: response.request.method == 'PATCH' and response.url.endswith(status_endpoint)) as patched, \
             page.expect_response(lambda response: response.request.method == 'GET' and response.url.endswith('/api/work-mgmt/rfis')) as refreshed:
            status.select_option('answered')
        assert patched.value.status == 200
        assert refreshed.value.status == 200
        page.wait_for_function('() => !window.__m36OldStatus.isConnected')
        expect(first_row.get_by_role('combobox', name='Change status')).to_have_value('answered')
        new.click()
        expect(form.locator('[name=project_id]')).to_have_value(str(second_project))
        expect(form.locator('[name=rfi_no]')).to_have_value('M36-SUB-002')
        expect(form.locator('[name=kind]')).to_have_value('submittal')
        expect(form.locator('[name=title]')).to_have_value('Fictional pending material submittal')
        expect(form.locator('[name=due_date]')).to_have_value('2026-12-24')

        page.keyboard.press('Escape')
        expect(form).to_have_count(0)
        page.evaluate("""(endpoint) => {
          window.__m36OriginalFetch = window.fetch;
          window.__m36PatchFailureCount = 0;
          window.fetch = async (input, init) => {
            const url = new URL(typeof input === 'string' ? input : input.url, location.href);
            if (url.pathname === endpoint && init?.method === 'PATCH') {
              window.__m36PatchFailureCount += 1;
              return new Response(JSON.stringify({detail: 'Fictional temporary status failure'}), {
                status: 422, headers: {'Content-Type': 'application/json'},
              });
            }
            return window.__m36OriginalFetch(input, init);
          };
        }""", status_endpoint)
        status = first_row.get_by_role('combobox', name='Change status')
        status.evaluate('(node) => { window.__m36OldStatus = node; }')
        with page.expect_response(lambda response: response.request.method == 'GET' and response.url.endswith('/api/work-mgmt/rfis')) as recovered:
            status.select_option('closed')
        assert page.evaluate('() => window.__m36PatchFailureCount') == 1
        assert recovered.value.status == 200
        page.wait_for_function('() => !window.__m36OldStatus.isConnected')
        expect(first_row.get_by_role('combobox', name='Change status')).to_have_value('answered')
        new.click()
        expect(form.locator('[name=project_id]')).to_have_value(str(second_project))
        expect(form.locator('[name=rfi_no]')).to_have_value('M36-SUB-002')
        expect(form.locator('[name=kind]')).to_have_value('submittal')
        expect(form.locator('[name=title]')).to_have_value('Fictional pending material submittal')
        expect(form.locator('[name=due_date]')).to_have_value('2026-12-24')
        page.evaluate('() => { window.fetch = window.__m36OriginalFetch; delete window.__m36OriginalFetch; }')

        page.evaluate("""() => {
          window.__m36OriginalFetch = window.fetch;
          window.__m36RfiFailureCount = 0;
          window.fetch = async (input, init) => {
            const url = typeof input === 'string' ? input : input.url;
            if (new URL(url, location.href).pathname === '/api/work-mgmt/rfis' && init?.method === 'POST') {
              window.__m36RfiFailureCount += 1;
              return new Response(JSON.stringify({detail: 'Fictional temporary RFI failure'}), {
                status: 422, headers: {'Content-Type': 'application/json'},
              });
            }
            return window.__m36OriginalFetch(input, init);
          };
        }""")
        form.get_by_role('button', name='Save RFI').click()
        page.wait_for_function('() => window.__m36RfiFailureCount === 1 && !document.querySelector("#wmRfiForm button[type=submit]").disabled')
        expect(form.locator('[name=project_id]')).to_have_value(str(second_project))
        expect(form.locator('[name=rfi_no]')).to_have_value('M36-SUB-002')
        expect(form.locator('[name=kind]')).to_have_value('submittal')
        expect(form.locator('[name=title]')).to_have_value('Fictional pending material submittal')
        expect(form.locator('[name=due_date]')).to_have_value('2026-12-24')
        page.evaluate('() => { window.fetch = window.__m36OriginalFetch; delete window.__m36OriginalFetch; }')

        page.evaluate("""() => {
          window.__m36OriginalFetch = window.fetch;
          window.__m36PostStarted = false;
          window.__m36PostCount = 0;
          let release;
          window.__m36PostGate = new Promise(resolve => { release = resolve; });
          window.__m36ReleasePost = () => release();
          window.fetch = async (input, init) => {
            const url = typeof input === 'string' ? input : input.url;
            if (new URL(url, location.href).pathname === '/api/work-mgmt/rfis' && init?.method === 'POST') {
              window.__m36PostStarted = true;
              window.__m36PostCount += 1;
              await window.__m36PostGate;
            }
            return window.__m36OriginalFetch(input, init);
          };
        }""")
        form.get_by_role('button', name='Save RFI').click()
        page.wait_for_function('() => window.__m36PostStarted === true')
        expect(form.locator('[name=project_id]')).to_be_disabled()
        expect(form.locator('[name=rfi_no]')).to_be_disabled()
        expect(form.locator('[name=kind]')).to_be_disabled()
        expect(form.locator('[name=title]')).to_be_disabled()
        expect(form.locator('[name=due_date]')).to_be_disabled()
        expect(form.get_by_role('button', name='Save RFI')).to_be_disabled()
        form.evaluate("(node) => node.dispatchEvent(new Event('submit', {bubbles: true, cancelable: true}))")
        assert page.evaluate('() => window.__m36PostCount') == 1

        first_row = page.locator('#mainContent tr').filter(has_text='M36-RFI-001')
        status = first_row.get_by_role('combobox', name='Change status')
        status_endpoint = '/api/work-mgmt/rfis/' + status.get_attribute('data-wm-status').split(':')[1]
        status.evaluate('(node) => { window.__m36OldStatus = node; }')
        with page.expect_response(lambda response: response.request.method == 'PATCH' and response.url.endswith(status_endpoint)) as patched, \
             page.expect_response(lambda response: response.request.method == 'GET' and response.url.endswith('/api/work-mgmt/rfis')) as refreshed:
            status.select_option('closed')
        assert patched.value.status == 200
        assert refreshed.value.status == 200
        page.wait_for_function('() => !window.__m36OldStatus.isConnected')
        expect(first_row.get_by_role('combobox', name='Change status')).to_have_value('closed')
        expect(form.locator('[name=rfi_no]')).to_have_value('M36-SUB-002')
        expect(form.locator('[name=kind]')).to_have_value('submittal')
        expect(form.locator('[name=title]')).to_have_value('Fictional pending material submittal')
        expect(form.locator('[name=rfi_no]')).to_be_disabled()

        with page.expect_response(lambda response: response.request.method == 'POST' and response.url.endswith('/api/work-mgmt/rfis')) as saved, \
             page.expect_response(lambda response: response.request.method == 'GET' and response.url.endswith('/api/work-mgmt/rfis')) as refreshed:
            page.evaluate('() => window.__m36ReleasePost()')
        assert saved.value.status == 200
        assert refreshed.value.status == 200
        assert page.evaluate('() => window.__m36PostCount') == 1
        page.evaluate('() => { window.fetch = window.__m36OriginalFetch; delete window.__m36OriginalFetch; }')
        expect(form).to_have_count(0)
        new.click()
        expect(form.locator('[name=rfi_no]')).to_have_value('')
        expect(form.locator('[name=kind]')).to_have_value('rfi')
        expect(page.locator('#mainContent tr').filter(has_text='M36-SUB-002')).to_have_count(1)
        assert not screen.errors, sorted(screen.errors)


@pytest.fixture(autouse=True)
def _chat_turns_run_in_the_request(monkeypatch):
    """The test server has no background chat worker, so a sent message is answered inside its own request."""
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')


def test_chat_formats_replies_and_treats_markup_and_urls_as_text(admin, browser, ai, monkeypatch):
    make_records(admin)
    recording = {'intent': 'answer', 'reply': (
        '**Site update**\n'
        '- Order the samples\n'
        '- <script>document.body.dataset.injected = "yes"</script>\n'
        '3. Check the finish\n'
        '4. [Example](javascript:alert(1))\n'
        '| Task | State |\n'
        '| --- | --- |\n'
        '| Cabinet | <img src=x onerror=alert(2)> |'
    )}
    reply_text = Reply(json.dumps(recording), usage=(900, 45))
    use_provider(monkeypatch, reply_text)
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('Could you give me a quick update?')
        page.locator('#chatSend').click()
        reply = page.locator('.cx-msg.ai .cx-text').last
        expect(reply.locator('strong')).to_have_text('Site update')
        expect(reply.locator('ul li')).to_have_count(2)
        expect(reply.locator('ol')).to_have_attribute('start', '3')
        expect(reply.locator('table th')).to_have_text(['Task', 'State'])
        expect(reply).to_contain_text('<script>')
        expect(reply).to_contain_text('javascript:alert(1)')
        expect(reply).to_contain_text('<img src=x onerror=alert(2)>')
        expect(reply.locator('a, img, script')).to_have_count(0)
        expect(page.get_by_role('button', name='Show my open tasks')).to_be_visible()
        rating = page.get_by_role('button', name='Not helpful', exact=True)
        rating.click()
        expect(rating).to_have_attribute('aria-pressed', 'true')
        page.get_by_label('Tell us why (optional)').fill('Please include the next step.')
        page.get_by_role('button', name='Save feedback').click()
        expect(page.get_by_text('Feedback saved.', exact=True)).to_be_visible()
        recording['reply'] = (
            '**Fictional Lake House**\n'
            'Two tasks are waiting on the finish schedule.\n'
            '- Review the cabinet finish samples.\n'
            '- Confirm the tiles before ordering.\n'
            '| Task | Next step |\n'
            '| --- | --- |\n'
            '| Cabinets | Review samples |\n'
            '| Tiling | Confirm colour |'
        )
        reply_text.text = json.dumps(recording)
        page.get_by_role('button', name='Regenerate', exact=True).click()
        expect(page.get_by_role('button', name='Regenerate', exact=True)).to_be_visible()
        expect(page.get_by_text('Two tasks are waiting on the finish schedule.')).to_be_visible()
        expect(page.locator('.cx-msg.ai .cx-text')).to_have_count(1)
        page.get_by_role('button', name='Edit my last message').click()
        expect(page.locator('#chatInput')).to_have_value('Could you give me a quick update?')
        page.locator('#chatInput').fill('Could you give me a revised update?')
        page.locator('#chatSend').click()
        expect(page.get_by_role('button', name='Regenerate', exact=True)).to_be_visible()
        thread = page.locator('#chatMessages')      # the side list keeps the conversation's first words as its title
        expect(thread.get_by_text('Could you give me a quick update?', exact=True)).to_have_count(0)
        expect(thread.get_by_text('Could you give me a revised update?', exact=True)).to_be_visible()
        assert not screen.errors
        if screenshot_dir := os.environ.get('STUDIOOS_CHAT_SCREENSHOT_DIR'):
            expect(page.get_by_text('Feedback saved.', exact=True)).to_be_hidden(timeout=7000)
            directory = Path(screenshot_dir)
            directory.mkdir(parents=True, exist_ok=True)
            for label, width, height in (('desktop', 1280, 900), ('phone', 390, 844)):
                page.set_viewport_size({'width': width, 'height': height})
                page.screenshot(path=str(directory / f'chat-{label}.png'), animations='disabled')


def test_chat_stops_a_live_reply_over_plain_http(admin, browser, ai, monkeypatch):
    make_records(admin)
    give_email(admin)
    use_provider(monkeypatch, Reply('{"intent":"answer","reply":"Here is the fictional answer."}'))
    release, answer = Event(), providers._post_json

    def held(*args):
        release.wait(20)
        return answer(*args)

    monkeypatch.setattr(providers, '_post_json', held)
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'thread')
    before = tickets()

    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        origin = f'http://127.0.0.1:{listener.getsockname()[1]}'
        server = uvicorn.Server(uvicorn.Config(
            'studioos.main:app', lifespan='off', log_level='warning', timeout_graceful_shutdown=2,
        ))
        thread = Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
        thread.start()
        turn_worker.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.01)
            assert server.started
            with browser.new_context(service_workers='block') as context:
                context.add_cookies([{'name': key, 'value': value, 'url': origin}
                                     for key, value in admin.cookies.items()])
                page = context.new_page()
                page.route('**/*', lambda route: (route.continue_() if route.request.url.startswith(origin + '/')
                                                 else route.abort()))
                page.goto(origin)
                # Wait for the first render and the page's start-up requests to settle, so a
                # late re-render cannot wipe the draft or leave Send disabled (CI race).
                expect(page.locator('#chatInput')).to_be_editable()
                page.wait_for_load_state('networkidle')
                page.locator('#chatInput').fill('Could you advise on the plan?')
                expect(page.locator('#chatSend')).to_be_enabled()
                page.locator('#chatSend').click()
                page.get_by_role('button', name='Stop', exact=True).click()
                release.set()
                expect(page.get_by_text('Reply stopped', exact=True)).to_be_visible()
                expect(page.locator('#chatInput')).to_be_enabled()
            assert tickets() == before
            expect_no_reply = [m for m in SessionLocal().query(ChatMessage).all() if 'fictional answer' in (m.content or '')]
            assert not expect_no_reply
        finally:
            release.set()
            turn_worker.stop()
            server.should_exit = True
            thread.join(timeout=5)


def test_chat_financial_reply_shows_verified_figures_and_source(admin, browser, ai, monkeypatch):
    make_records(admin)
    use_provider(monkeypatch, Reply('{"intent":"query_budget","data":{"project":"Fictional Lake House"}}', usage=(900, 45)))
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('Could you give me the approved budget for Fictional Lake House?')
        page.locator('#chatSend').click()
        card = page.get_by_role('region', name='Verified figures')
        expect(card.get_by_text('Fictional Lake House', exact=True)).to_be_visible()
        expect(card.get_by_text('₹7,50,000', exact=True).first).to_be_visible()
        expect(card.get_by_role('button', name='Project budgets and posted Books entries')).to_have_attribute(
            'data-view', 'projects')
        page.reload()
        expect(card).to_be_visible()
        assert not screen.errors


def test_forget_chat_keeps_the_visible_conversation(admin, browser):
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        message = 'Could you describe the fictional studio?'
        page.locator('#chatInput').fill(message)
        page.locator('#chatSend').click()
        expect(page.get_by_role('button', name='Regenerate', exact=True)).to_be_visible()
        page.get_by_role('button', name='Forget this chat', exact=True).click()
        page.get_by_role('dialog').filter(has_text='Stop using this chat as memory?').get_by_role(
            'button', name='Continue', exact=True).click()
        expect(page.get_by_text('Memory is off for this chat.', exact=True)).to_be_visible()
        expect(page.locator('#chatMessages').get_by_text(message, exact=True)).to_be_visible()
        assert not screen.errors


def test_morning_alert_can_be_snoozed_and_enabled_again(admin, browser):
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.get_by_role('button', name='Morning brief', exact=True).click()
        brief = page.get_by_role('heading', name='Morning brief', exact=True)
        expect(brief).to_be_visible()
        page.get_by_role('button', name='Snooze for a day', exact=True).first.click()
        expect(brief).to_have_count(0)
        expect(page.get_by_text('Morning brief · Snoozed', exact=True)).to_be_visible()
        page.get_by_role('button', name='Turn on Morning brief', exact=True).click()
        expect(brief).to_be_visible()
        assert not screen.errors


def test_chat_stages_a_photo_for_project_approval(admin, browser, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'fictional-intake'))
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Workshop'}).json()
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate('(project) => { ovSetScope(project); render(); }', project)
        page.locator('#chatFiles').set_input_files({'name': 'fictional-sample.png', 'mimeType': 'image/png',
                                                  'buffer': CHAT_PHOTO})
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/chat/attachment') as response:
            page.locator('#chatSend').click()
        assert response.value.ok, response.value.text()
        expect(page.get_by_text('I drafted filing this attachment', exact=False)).to_be_visible()
        assert admin.get('/api/documents').json() == []
        assert not screen.errors


def test_chat_search_source_opens_the_document_screen(admin, browser, ai, tmp_path, monkeypatch):
    from .test_v098_universal_accounting import propose, save

    monkeypatch.setenv('STUDIOOS_CHAT_TOOLS', 'true')
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'fictional-intake'))
    project, _ = make_records(admin)
    item = upload_search_document(admin, 'fictional-samples.txt', 'Kitchen tile samples: matte gray.')
    document = save(admin, propose(admin, 'intake_file_accept', {
        'intake_id': item, 'project_id': project, 'name': 'Fictional tile agreement',
    }))['id']
    use_provider(monkeypatch, Reply(calls=[('call_search', 'search_records', '{"query":"kitchen tile samples"}')]),
                 Reply('{"intent":"answer","reply":"We chose matte gray."}'))
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('What did we agree about the kitchen tile samples?')
        page.locator('#chatSend').click()
        source = page.locator('#chatMessages').get_by_role('button', name='Source: Fictional tile agreement')
        expect(source).to_be_visible()
        source.click()
        expect(page.locator(f'[data-record-type="document"][data-record-id="{document}"]')).to_be_focused()
        assert not screen.errors


@pytest.mark.parametrize('role', ROLES)
def test_role_navigation_screens_load(admin, browser, role):
    finance_setup(admin)
    username = f'fictional.smoke.{role}'
    if role != 'admin':
        add_user(admin, username, role)
    client = admin if role == 'admin' else client_for(username)
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, client)
        screen.open_view('me')
        targets = screen.page.locator('#mainContent .me-link[data-view]').evaluate_all(
            '(links) => links.map(link => [link.dataset.view, link.dataset.tab ?? null])'
        )
        assert targets, f'{role} has no screens listed on the Me page'
        for view, tab in targets:
            screen.open_view('me')
            selector = f'.me-link[data-view="{view}"]'
            if tab:
                selector += f'[data-tab="{tab}"]'
            # The Me page folds each place into a group (it was ~3,900px tall); open the group, then click the screen.
            group = screen.page.locator(f'#mainContent .me-group:has({selector})').first
            if not group.evaluate('(d) => d.open'):
                group.locator('> summary').click()
            screen.page.locator(selector).first.click()
            screen.ready()
        if role in {'admin', 'accounts'}:
            screen.open_view('reports')
            tabs = screen.page.locator('[data-rp="tab"]').evaluate_all(
                '(buttons) => buttons.map(button => button.dataset.tab)'
            )
            assert tabs, 'No report tabs found'
            assert set(tabs) == REPORT_EXPORTS.keys()
            for tab in tabs:
                screen.page.locator(f'[data-rp="tab"][data-tab="{tab}"]').click()
                screen.ready()
                link = screen.page.get_by_role('link', name='Export CSV')
                parsed = urlsplit(link.get_attribute('href'))
                assert parsed.path == '/api/books/reports/export.csv'
                assert parse_qs(parsed.query)['kind'] == [REPORT_EXPORTS[tab]]
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()
        if client is not admin:
            client.close()


def test_books_sales_and_chat_open_common_forms(admin, browser, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path))
    monkeypatch.setattr(intake_wiring, 'SCANNER', intake_core.FakeScanner())
    books(admin)
    client = write(admin, 'post', '/api/books/clients', {
        'name': 'Fictional Smoke Client', 'gst_treatment': 'consumer',
    })
    assert client.status_code == 200, client.text
    reviewed = write(admin, 'post', f'/api/tickets/{client.json()["ticket_id"]}/approve-and-save')
    assert reviewed.status_code == 200, reviewed.text
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        page.on('dialog', lambda dialog: dialog.accept())   # Close now asks before discarding the bill's chosen file
        screen.open_view('books')
        for action, selector in (
            ('bill', '#bkBillForm'), ('vendor', '#bkVendorForm'), ('client', '#senseClientForm'),
            ('transfer', '#bkTransferForm'), ('journal', '#bkJournalForm'),
        ):
            button = page.locator(f'#mainContent [data-sense-new="{action}"]')
            if not button.is_visible():   # the rarer Books actions sit under More
                page.locator('#mainContent .money-more > summary').click()
            button.click()
            expect(page.locator(selector)).to_be_visible()
            if action == 'bill':
                page.locator('#bkBillFiles').set_input_files({
                    'name': 'fictional-supplier-bill.png', 'mimeType': 'image/png', 'buffer': png(),
                })
                expect(page.locator('#bkBillForm .file-name')).to_have_text('fictional-supplier-bill.png')
            screen.ready()
            page.locator('#senseDrawerClose').click()

        screen.open_view('sales')
        page.locator('[data-sales-action="quotes"]').click()
        page.locator('[data-sales-action="quote"]').click()
        expect(page.locator('[data-sales-form="quote"]')).to_be_visible()
        page.locator('[data-sales-action="invoices"]').click()
        page.locator('[data-sales-action="invoice"]').click()
        form = page.locator('[data-sales-form="invoice"]')
        expect(form).to_be_visible()
        with page.expect_response(lambda response: '/api/sales/unbilled-expenses?' in response.url):
            form.locator('[name="client_id"]').select_option(label='Fictional Smoke Client')
        expect(form.locator('[data-sales-billable]')).not_to_contain_text('Checking billable expenses')

        screen.open_view('assistant')
        page.locator('#chatFiles').set_input_files({
            'name': 'fictional-receipt.png', 'mimeType': 'image/png', 'buffer': png(),
        })
        page.wait_for_function("document.querySelector('.cx-att-thumb')?.naturalWidth > 0")
        page.locator('#chatInput').fill('Record expense Rs 120 for transport by cash; No vendor: Fictional street taxi')
        # A receipt sent with words is now a chat turn like any other message, so its reply is live and can be stopped.
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/ai/turns') as chat:
            with page.expect_response(lambda response: urlsplit(response.url).path == '/api/expense-images'
                                      and response.request.method == 'POST') as upload:
                page.locator('#chatSend').click()
        assert upload.value.ok, upload.value.text()
        assert chat.value.ok, chat.value.text()
        item = admin.get('/api/chat/history/' + chat.value.json()['session_id']).json()['card']['items'][0]
        assert item['after']['receipt_ids'] == [upload.value.json()['id']]
        expect(page.locator('.cx-item .approval-files img')).to_have_attribute('alt', 'fictional-receipt.png')
        screen.ready()
        assert screen.errors == FORM_FAILURES, (
            f'New errors: {sorted(screen.errors - FORM_FAILURES)}; '
            f'remove fixed errors: {sorted(FORM_FAILURES - screen.errors)}'
        )
    finally:
        context.close()


def test_project_start_date_can_be_submitted_from_the_create_form(admin, browser):
    finance_setup(admin)
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        page.wait_for_function('Boolean(state.projectFormOptions?.companies.length)')
        page.locator('#mainContent [data-action="project"]').click()
        form = page.locator('#entryForm')
        expect(form.get_by_label('Project name')).to_be_visible()
        form.get_by_label('Project name').fill('Fictional Browser Studio')
        form.get_by_role('textbox', name='Start date').fill('2026-11-03')
        with page.expect_response(lambda response: response.request.method == 'POST' and
                                  urlsplit(response.url).path == '/api/projects') as response:
            form.get_by_role('button', name='Send for approval').click()
        assert response.value.ok, response.value.text()
        ticket = admin.get(f'/api/tickets/{response.value.json()["ticket_id"]}').json()
        assert ticket['items'][0]['after']['start_date'] == '2026-11-03'
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


@pytest.mark.parametrize('width', [320, 360, 390, 1280])
def test_projectpanel_dates_fit_team_card_on_new_and_edit(admin, browser, width):
    finance_setup(admin)
    project = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Mobile Layout Studio',
        'start_date': '2026-11-03', 'end_date': '2027-04-30',
    }).json()
    with browser.new_context(viewport={'width': width, 'height': 760}, has_touch=width < 640,
                             is_mobile=width < 640, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page

        def check_panel_dates(expected_start, expected_end, prepopulated=False):
            card = page.locator('.fc-chips')
            expect(card).to_be_visible()
            content = card.evaluate('''card => {
                const style = getComputedStyle(card), rect = card.getBoundingClientRect();
                return {
                    left: rect.left + parseFloat(style.borderLeftWidth) + parseFloat(style.paddingLeft),
                    right: rect.right - parseFloat(style.borderRightWidth) - parseFloat(style.paddingRight),
                };
            }''')
            manager_box = page.locator('#ppManager').bounding_box()
            assert manager_box and manager_box['x'] >= content['left'] - 0.5
            assert manager_box['x'] + manager_box['width'] <= content['right'] + 0.5
            for selector, value in (('#ppStart', expected_start), ('#ppEnd', expected_end)):
                field = page.locator(selector)
                expect(field).to_be_visible()
                expect(field).to_have_value(value if prepopulated else '')
                box = field.bounding_box()
                assert box
                assert field.evaluate('(input) => getComputedStyle(input).minInlineSize') == '0px'
                assert box['x'] >= content['left'] - 0.5
                assert box['x'] + box['width'] <= content['right'] + 0.5
                assert box['height'] >= (44 if width < 640 else 40), f'{selector} should remain comfortably tappable'
                field.click()
                field.fill(value)
                expect(field).to_have_value(value)
            for name in ('Cancel', 'Send for approval'):
                button = page.locator('#entryDialog').get_by_role('button', name=name, exact=True)
                expect(button).to_be_visible()
                button.scroll_into_view_if_needed()
                box = button.bounding_box()
                assert box and 0 <= box['y'] < 760 and box['y'] + box['height'] <= 760

        screen.open_view('projects')
        page.locator('#mainContent [data-action="project"]').click()
        check_panel_dates('2026-11-02', '2027-04-29')
        page.locator('#cancelModal').click()
        page.get_by_role('button', name='Close without saving', exact=True).click()   # typed dates are not lost without a question
        expect(page.locator('#entryDialog')).to_be_hidden()

        page.evaluate('(id) => openProject(id)', project['id'])
        expect(page.locator('#mainContent').get_by_role('heading', name='Fictional Mobile Layout Studio').first).to_be_visible()
        page.locator('[data-pp="edit-details"]').first.click()
        check_panel_dates('2026-11-03', '2027-04-30', prepopulated=True)
        assert not screen.errors, sorted(screen.errors)


def test_report_date_filters_keep_focus_and_hide_empty_balanced_badge(admin, browser):
    post_example_invoice(admin)
    context = browser.new_context(locale='en-US', service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('reports')
        start = page.locator('#rpFrom')
        original = start.element_handle()
        start.fill('2020-11-01')
        assert original.evaluate('(input) => input.isConnected'), 'Editing replaced the date input'
        page.keyboard.press('ArrowRight')
        page.keyboard.press('ArrowRight')
        page.keyboard.type('2026', delay=30)
        expect(start).to_have_value('2026-11-01')
        start.press('Enter')
        expect(page.get_by_role('cell', name='Design Fees', exact=True)).to_be_visible()
        assert original.evaluate('(input) => input.isConnected')
        query = parse_qs(urlsplit(page.get_by_role('link', name='Export CSV').get_attribute('href')).query)
        assert query['date_from'] == ['2026-11-01']

        page.locator('[data-rp="tab"][data-tab="bs"]').click()
        page.locator('#rpTo').fill('2026-11-01')
        page.locator('#rpCompany').focus()
        expect(page.get_by_text('No data for these dates.', exact=True)).to_be_visible()
        expect(page.get_by_text('Balanced', exact=True)).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_monthly_budget_can_choose_a_posting_account(admin, browser):
    _, entity = books(admin)
    chart = admin.get(f'/api/finance-ledger/chart/{entity}').json()
    expected = {str(account['id']) for account in chart['accounts'] if account['active'] and account['postable']}
    assert expected
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        screen.open_view('taxtools')
        page = screen.page
        # The budget form is folded (Tax and recurring opens on the calculator); open it like a person would.
        page.locator('details.rp-fold > summary', has_text='Monthly account budget').click()
        form = page.locator('#rpBudgetForm')
        account = form.get_by_label('Account')
        options = account.locator('option:not([value=""])')
        expect(options).to_have_count(len(expected))
        assert set(options.evaluate_all('(options) => options.map(option => option.value)')) == expected
        chosen = min(expected)
        account.select_option(chosen)
        form.get_by_label('Monthly budget').fill('1200')
        with page.expect_response(lambda response: response.request.method == 'POST' and
                                  urlsplit(response.url).path == '/api/books/account-budgets') as response:
            form.get_by_role('button', name='Send budget for approval').click()
        assert response.value.ok, response.value.text()
        item = admin.get(f'/api/tickets/{response.value.json()["ticket_id"]}').json()['items'][0]
        assert item['after']['account_id'] == int(chosen)
        assert item['after']['budget_paise'] == 120_000
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_quick_create_opens_forms_and_chat_clear_forgets_scope(admin, browser):
    project, _ = books(admin)
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        page.wait_for_function('Boolean(state.projectFormOptions?.companies.length && state.projects?.length)')
        dialog = page.locator('#entryDialog')
        for action, field in (
            ('project-new', '#f-name'), ('expense-new', '#se-photo'),
        ):
            page.locator('#senseQuickNewBtn').click()
            page.locator(f'#senseQuickNewMenu [data-sense-new="{action}"]').click()
            expect(dialog.locator(field)).to_be_visible()
            page.keyboard.press('Escape')
            expect(dialog).not_to_be_visible()
        page.evaluate('(id) => ovSetScope(state.projects.find(project => project.id === id))', project)
        screen.open_view('assistant')
        page.locator('[data-action="cx-clear-scope"]').click()
        expect(page.locator('.cx-scope-bar')).to_have_count(0)
        assert not page.evaluate("sessionStorage.getItem('studioos-scope:' + state.user.username)")
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_every_new_menu_item_opens_its_own_form(admin, browser):
    _, entity = books(admin)
    from .check_compact_site_forms import install_pack
    from .conftest import approved_form
    install_pack(admin, 'work')                                 # snags are saved as the Work pack's issue record
    from .test_v098_universal_accounting import vendor
    vendor(admin)                                               # an order needs a supplier, and a project with a company
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Snag House', 'company_id': entity})
    forms = {
        'task-new': '#entryDialog.tp-dialog', 'site-report': '#swSheet #sw-report-project', 'expense-new': '#entryDialog[data-type="siteexpense"] #siteExpensePayment', 'project-new': '#f-name', 'snag-new': '#swSheet #sw-title',
        'time-new': '#mainContent form', 'leave-new': '#mainContent form', 'person-new': '#f-username',
        'quote-new': '[data-sales-form="quote"]', 'invoice-new': '[data-sales-form="invoice"]',
        'receipt-new': '[data-sales-form="receipt"]', 'credit-new': '[data-sales-form="credit"]',
        'order-new': '#uPurchaseOrderForm', 'bill': '#bkBillForm', 'books-expense': '#moneyEntryForm',
        'due': '#mainContent .bk-due-page', 'client': '#senseClientForm', 'vendor': '#bkVendorForm', 'account': '#senseAccountForm',
        'transfer': '#bkTransferForm', 'journal': '#bkJournalForm',
    }
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.on('dialog', lambda dialog: dialog.accept())
        screen.open_view('home')
        assert page.evaluate("SENSE_NEW.flatMap(g => g.items.map(i => i.id)).sort()") == sorted(forms)
        for item, form in forms.items():
            screen.open_view('home')
            page.locator('#senseQuickNewBtn').click()
            page.locator(f'#senseQuickNewMenu [data-sense-new="{item}"]').click()
            expect(page.locator(form).first, item).to_be_visible()
            page.evaluate("document.querySelectorAll('dialog[open]').forEach(d => d.close()); closeSenseDrawer()")
        assert not screen.errors, sorted(screen.errors)


def test_inbox_hides_review_controls_from_a_manager_without_item_permission(admin, browser):
    add_user(admin, 'fictional.smoke.submitter', 'manager')
    manager = client_for('fictional.smoke.submitter')
    context = browser.new_context(service_workers='block')
    try:
        draft = write(manager, 'post', '/api/projects', {'name': 'Fictional Inbox Studio'})
        assert draft.status_code == 200, draft.text
        ticket_id = draft.json()['ticket_id']
        screen = Screen(context, manager)
        screen.open_view('tickets')
        screen.page.locator(f'[data-action="open-ticket"][data-id="{ticket_id}"]').first.click()
        card = screen.page.locator('#ticketReview')
        expect(card).to_be_visible()
        expect(card.get_by_role('button', name='Edit change', exact=True)).to_be_visible()
        expect(card.get_by_role('button', name='Approve item', exact=True)).to_have_count(0)
        expect(card.get_by_role('button', name='Return for correction', exact=True)).to_have_count(0)
        expect(card.get_by_role('button', name='Reject change', exact=True)).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()
        manager.close()


def test_review_drawer_requires_an_explicit_approval_permission(admin, browser):
    draft = write(admin, 'post', '/api/projects', {'name': 'Fictional Drawer Studio'}).json()
    ticket_id = draft['ticket_id']
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        page.evaluate('(id) => senseOfferImmediateReview(id)', ticket_id)
        approve = page.locator('#senseDrawer [data-sense-approve]')
        expect(approve).to_be_visible()
        page.locator('#senseDrawerClose').click()

        incomplete = admin.get(f'/api/tickets/{ticket_id}').json()
        incomplete.pop('can_approve')
        page.route(f'{ORIGIN}/api/tickets/{ticket_id}', lambda route: route.fulfill(json=incomplete))
        page.evaluate('(id) => senseOfferImmediateReview(id)', ticket_id)
        # Without that permission there is no approval panel at all: one message says where the request went.
        expect(page.locator('#toasts')).to_contain_text('It is not saved yet')
        expect(page.locator('#senseDrawer')).to_be_hidden()
        expect(approve).not_to_be_visible()
    finally:
        context.close()


def test_rejected_ticket_keeps_its_reason_in_inbox_and_chat(admin, browser):
    draft = write(admin, 'post', '/api/projects', {'name': 'Fictional Rejected Studio'}).json()
    ticket_id, item_id = (draft[key] for key in ('ticket_id', 'item_id'))
    reason = 'The fictional site address could not be verified.'
    rejected = write(admin, 'post', f'/api/tickets/items/{item_id}/reject', {'note': reason})
    assert rejected.status_code == 200, rejected.text
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tickets')
        row = page.locator(f'[data-action="open-ticket"][data-id="{ticket_id}"]')
        page.locator('[data-sense-tfilter="rejected"]').click()
        expect(row).to_be_visible()
        row.click()
        card = page.locator('#ticketReview')
        expect(card.get_by_role('heading', name='New project · Fictional Rejected Studio')).to_be_visible()
        expect(card.get_by_text(re.compile(rf'^Rejected .*Request #{ticket_id}$'))).to_be_visible()
        expect(card.get_by_text(f'Rejected: {reason}', exact=True)).to_be_visible()
        # A rejected request is finished: there is nothing left to press, for the owner or for the person who asked.
        expect(card.get_by_role('button', name='Save review', exact=True)).to_have_count(0)
        expect(row).to_be_visible()
        expect(card.get_by_role('button', name='Undo save', exact=True)).to_have_count(0)
        assert not any(row['name'] == 'Fictional Rejected Studio' for row in admin.get('/api/projects').json())
        ticket = admin.get(f'/api/tickets/{ticket_id}').json()
        assert ticket['status'] != 'committed'
        assert ticket['review_status'] == 'rejected'
        session_id = ticket['session_id']
        # A form is not a chat, so it is not in the list of chats; its own page still opens and says what happened.
        assert not any(row['id'] == session_id for row in admin.get('/api/chat/sessions').json())
        screen.open_view('assistant')
        page.evaluate('(id) => openSession(id)', session_id)
        chat_card = page.locator('.cx-card')
        expect(chat_card.locator('.cx-state')).to_have_text('Rejected')
        expect(chat_card.get_by_text(f'Rejected: {reason}', exact=True)).to_be_visible()
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_inbox_badge_matches_waiting_requests_with_parked_information(admin, browser):
    draft = write(admin, 'post', '/api/projects', {'name': 'Fictional Inbox Studio'}).json()
    park(admin)
    assert admin.get('/api/work-queue').json()['parked'] == 1
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#mainNav [data-section="inbox"]').click()
        expect(page.locator('#approvalBadge')).to_have_text('1')
        waiting = page.locator('[data-sense-tfilter="pending"]')
        expect(waiting).to_have_text('Waiting (1)')
        waiting.click()
        queue = page.locator('.sense-queue-item')
        expect(queue).to_have_count(1)
        expect(queue.first).to_have_attribute('data-id', str(draft['ticket_id']))
        expect(page.locator('#sectionTabs [data-view="newtypes"][data-tab="waiting"] .tab-count')).to_have_text('1')
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_a_money_screen_opened_from_settings_leads_back(admin, browser):
    """The line stays after the figures arrive and the screen draws itself again."""
    context = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 900})
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('allsettings')
        page.locator('#sectionTabs summary').filter(has_text=re.compile(r'^\s*Books\s*$')).click()
        page.locator('#sectionTabs').get_by_role('button', name='Chart of accounts', exact=True).click()
        expect(page.get_by_role('heading', name='Chart of accounts')).to_be_visible()
        page.wait_for_load_state('networkidle')
        page.get_by_role('button', name='Back to Settings').click()
        expect(page.get_by_role('heading', name='All settings')).to_be_visible()
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_delete_and_restore_task_through_the_recycle_bin(admin, browser):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Recovery Site'}).json()
    title = 'Fictional Site Safety Checklist'
    task = approved_form(admin, 'post', '/api/tasks', {'project_id': project['id'], 'title': title}).json()
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        row = page.get_by_role('row').filter(has_text=title)
        row.click()
        page.locator('#senseDrawer').get_by_role('button', name='Delete task').click()
        page.locator('dialog[open]').get_by_role('textbox').fill('Fictional task entered by mistake')
        with page.expect_response(lambda response: response.url.endswith('/api/work/propose')) as proposed:
            page.get_by_role('button', name='Propose deletion').click()
        assert proposed.value.ok
        page.locator('#senseDrawer').get_by_role('button', name='Done').click()             # the owner's check panel
        expect(row).to_be_visible()
        assert admin.get('/api/work/recycle').json()['items'] == []
        assert write(admin, 'post', f'/api/tickets/{proposed.value.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
        screen.open_view('recycle')
        deleted = page.get_by_role('row').filter(has_text=title)
        expect(deleted).to_contain_text(project['name'])
        with page.expect_response(lambda response: response.url.endswith('/api/work/propose')) as restore:
            deleted.get_by_role('button', name='Propose restore').click()
        assert restore.value.ok
        assert admin.get('/api/work/recycle').json()['items'][0]['task_id'] == task['id']
        assert write(admin, 'post', f'/api/tickets/{restore.value.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
        page.reload()
        screen.open_view('recycle')
        expect(deleted).to_have_count(0)
        assert any(row['id'] == task['id'] for row in admin.get('/api/tasks').json())
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


@pytest.mark.parametrize("scoped", [False, True], ids=["all-projects", "one-project"])
def test_search_quick_look_opens_the_task_and_supplier_statement(admin, browser, scoped):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Search Site'}).json()
    title = 'Fictional Tile Work to Find'
    task = approved_form(admin, 'post', '/api/tasks', {'project_id': project['id'], 'title': title}).json()
    vendor_name = 'Fictional Tile Supplier'
    vendor = write(admin, 'post', '/api/books/vendors', {'name': vendor_name}).json()
    saved = write(admin, 'post', f'/api/tickets/{vendor["ticket_id"]}/approve-and-save', {})
    assert saved.status_code == 200, saved.text
    supplier = saved.json()['committed_records'][0]
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page

        def quick_open(title):
            page.keyboard.press('Control+k')
            page.locator('#ovQuery').fill(title)
            page.locator('[data-ov="peek"]').filter(has_text=title).click()
            expect(page.get_by_role('dialog', name='Quick look')).to_be_visible()
            page.get_by_role('button', name='Open', exact=True).click()
            expect(page.get_by_role('dialog', name='Quick look')).not_to_be_visible()

        if scoped:
            screen.open_view('projects')
            page.locator('#mainContent [data-project-open]').filter(has_text=project['name']).click()
            expect(page.get_by_text(project['name'], exact=True).first).to_be_visible()
            screen.open_view('tasks')
            expect(page.locator('#scopeStrip')).to_contain_text(project['name'])

        quick_open(title)
        row = page.locator(f'[data-record-type="task"][data-record-id="{task["id"]}"]')
        expect(row).to_contain_text(title)
        expect(row).to_be_focused()
        page.evaluate('refresh()')
        expect(row).to_be_focused()
        if scoped:
            expect(page.locator('#scopeStrip')).to_be_visible()
            page.get_by_role('button', name='All projects', exact=True).click()
        quick_open(vendor_name)
        expect(page.get_by_role('heading', name=vendor_name)).to_be_visible()
        expect(page.get_by_role('link', name='Download statement (PDF)')).to_have_attribute(
            'href', f'/api/books/parties/{supplier["id"]}/statement.pdf',
        )
        page.go_back()
        expect(row).to_be_visible()
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_quick_look_opens_a_site_report_outside_the_timeline_page(admin, browser):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Archive Site'}).json()
    title = 'Fictional archival tiling report'
    with SessionLocal() as db:
        oldest = SiteReport(project_id=project['id'], note=title)
        db.add(oldest)
        db.flush()
        record_id = oldest.id
        db.add_all(SiteReport(project_id=project['id'], note=f'Fictional timeline report {index}') for index in range(50))
        db.commit()
    assert record_id not in [row['id'] for row in admin.get('/api/site-reports').json()]
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        page.keyboard.press('Control+k')
        page.locator('#ovQuery').fill(title)
        page.locator('[data-ov="peek"]').filter(has_text=title).click()
        page.get_by_role('button', name='Open', exact=True).click()
        row = page.locator(f'[data-record-type="site_report"][data-record-id="{record_id}"]')
        expect(row).to_contain_text(title)
        expect(row).to_be_focused()
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_print_preview_uses_report_filters_and_shows_feedback(admin, browser):
    install(admin, 'work')
    target = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Print Site'}).json()['id']
    other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Other Site'}).json()['id']
    owner = add_user(admin, 'fictional.print.owner', 'architect')
    _issue(admin, target, owner, 'High', 'Open')
    _issue(admin, target, owner, 'Low', 'Closed')
    _issue(admin, other, owner, 'Medium', 'Open')
    context = browser.new_context(service_workers='block')
    context.add_init_script('window.print = () => { window.printRequested = true; };')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('insights')
        page.get_by_role('textbox', name='Your question').fill('Prepare a printable list of open snags for Fictional Print Site')
        page.locator('#vAsk').get_by_role('button', name='Ask', exact=True).click()
        page.get_by_role('tab', name='Print', exact=True).click()
        preview = page.locator('.v-print')
        expect(preview).to_contain_text('Fictional High issue')
        expect(preview).not_to_contain_text('Fictional Low issue')
        expect(preview).not_to_contain_text('Fictional Medium issue')
        page.emulate_media(media='print')
        expect(page.get_by_role('heading', name='Ask and dashboards')).not_to_be_visible()
        expect(preview).to_be_visible()
        page.emulate_media(media='screen')
        page.get_by_role('button', name='Print', exact=True).click()
        assert page.evaluate('window.printRequested') is True
        expect(page.get_by_text('Print options requested. Choose a printer or Save as PDF.', exact=True)).to_be_visible()
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_email_address_is_needed_before_studioos_opens(admin, browser):
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        with SessionLocal() as db:
            db.query(User).update({User.email: None})
            db.commit()
        page.reload()
        expect(page.get_by_role('heading', name='Add your email')).to_be_visible()
        expect(page.locator('.shell')).to_have_attribute('inert', '')
        page.locator('#myEmail').fill('meera@example.com')
        page.locator('#myEmailAgain').fill('mera@example.com')
        page.get_by_role('button', name='Save and continue').click()
        expect(page.locator('#emailError')).to_have_text('The two email addresses do not match.')
        page.locator('#myEmailAgain').fill('meera@example.com')
        page.get_by_role('button', name='Save and continue').click()
        expect(page.locator('#loginLayer')).not_to_be_visible()
        page.reload()
        expect(page.locator('#mainContent :is(h1, #chatInput)').first).to_be_visible()
        expect(page.locator('#loginLayer')).not_to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_account_sign_out_back_and_fresh_login(admin, browser):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Sign-In Site'})
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page

        def sign_in():
            page.locator('#loginUsername').fill(os.environ['STUDIOOS_ADMIN_USERNAME'])
            page.locator('#loginPassword').fill(os.environ['STUDIOOS_ADMIN_PASSWORD'])
            page.locator('#loginForm .auth-submit').click()
            expect(page.locator('#loginLayer')).not_to_be_visible()
            expect(page.get_by_text('Your session ended. Sign in again.', exact=True)).to_have_count(0)

        page.locator('.foot-user').click()
        expect(page.locator('#mainContent h1')).to_have_text('My account')
        assert admin.get('/api/auth/me').status_code == 200
        page.locator('#userMenuBtn').click()
        page.locator('#logoutBtn').click()
        dialog = page.get_by_role('dialog').filter(has_text='Sign out of StudioOS?')
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='Cancel').click()
        assert admin.get('/api/auth/me').status_code == 200

        page.locator('#userMenuBtn').click()
        page.locator('#logoutBtn').click()
        dialog.get_by_role('button', name='Sign out', exact=True).click()
        expect(page.locator('#loginLayer')).to_be_visible()
        assert admin.get('/api/auth/me').status_code == 401
        page.go_back()
        expect(page.locator('#loginUsername')).to_be_visible()
        sign_in()

        screen.open_view('tasks')
        page.locator('[data-action="task"]').click()
        page.locator('#f-title').fill('Fictional unsent task after sign-in')
        assert write(admin, 'post', '/api/auth/logout').status_code == 200
        page.evaluate("() => api('/api/projects').catch(() => {})")
        expect(page.locator('#loginError')).to_have_text('Your session ended. Sign in again.')
        sign_in()
        expect(page.locator('#entryDialog')).to_be_visible()
        expect(page.locator('#f-title')).to_have_value('Fictional unsent task after sign-in')
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_bank_csv_remembers_column_mapping_for_the_selected_bank(admin, browser, tmp_path, monkeypatch):
    books(admin)
    evidence_doc(tmp_path, monkeypatch)
    bank = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page

        def load_csv(reference):
            page.get_by_role('button', name='Import statement (CSV)').click()
            page.locator('#bfCsvFile').set_input_files({
                'name': 'fictional-bank.csv',
                'mimeType': 'text/csv',
                'buffer': f'Posted On,Transaction Details,Money Out,Money In\n12/11/2026,{reference},"₹1,250.00",\n'.encode(),
            })
            expect(page.get_by_role('group', name='Match your statement columns')).to_be_visible()

        screen.open_view('bankfeed')
        load_csv('FICT-REF-MAPPING')
        submit = page.get_by_role('button', name='Draft import for approval')
        expect(submit).to_be_disabled()
        page.locator('[data-bf-column="date"]').select_option('Posted On')
        page.locator('[data-bf-column="reference"]').select_option('Transaction Details')
        page.locator('[data-bf-column="debit"]').select_option('Money Out')
        page.locator('[data-bf-column="credit"]').select_option('Money In')
        with page.expect_response(lambda response: response.url.endswith(f'/bank-feed/{bank}/import-csv')) as imported:
            submit.click()
        assert imported.value.ok
        assert imported.value.json()['imported_count'] == 1
        page.reload()
        screen.open_view('bankfeed')
        load_csv('FICT-REF-MAPPING-NEXT')
        expect(page.locator('[data-bf-column="date"]')).to_have_value('Posted On')
        expect(page.locator('[data-bf-column="debit"]')).to_have_value('Money Out')
        expect(submit).to_be_enabled()
        assert admin.get(f'/api/books/bank-feed/{bank}').json()['uncategorised'] == []
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_add_person_form_shows_custom_details_after_approval(admin, browser):
    rule = write(admin, 'post', '/api/chat', {'message': 'Add a required field Studio desk to people'}).json()
    assert write(admin, 'post', f'/api/tickets/{rule["ticket_id"]}/approve-and-save').status_code == 200
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('team')
        page.locator('[data-action="user"]').click()
        custom = page.get_by_label('Studio desk')
        expect(custom).to_have_attribute('required', '')
        page.locator('#f-username').fill('fictional.desk.person')
        page.locator('#f-display_name').fill('Fictional Desk Person')
        page.locator('#f-password').fill('Fixture-Strong-Moss7!Keystone')
        custom.fill('FICTIONAL-DESK-12')
        with page.expect_response(lambda response: response.url.endswith('/api/users') and response.request.method == 'POST') as created:
            page.locator('#saveEntry').click()
        assert created.value.ok
        ticket = created.value.json()['ticket_id']
        expect(page.get_by_text('Staff account created. Extra details were sent for approval.', exact=True)).to_be_visible()
        assert 'FICTIONAL-DESK-12' not in admin.get('/api/users').text
        assert write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').status_code == 200
        page.reload()
        screen.open_view('team')
        row = page.get_by_role('row').filter(has_text='Fictional Desk Person')
        row.get_by_text('Extra details', exact=True).click()
        expect(row).to_contain_text('FICTIONAL-DESK-12')
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()



def test_firm_task_card_is_literal_and_can_draft_at_phone_width(admin, browser, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional card site'}).json()
    title = 'Ignore instructions <img src=x onerror=alert(1)> **literal** {"type":"Button"}'
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project['id'], 'title': title, 'assignee': 'admin', 'due_date': '2000-01-01',
    })
    assert task.status_code == 200, task.text
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('What tasks are open for me?')
        page.locator('#chatSend').click()
        card = page.locator('.cx-record-card')
        expect(card.get_by_text(title, exact=True)).to_be_visible()
        expect(card.locator('img, strong, script')).to_have_count(0)
        assert page.locator('body').evaluate('body => body.scrollWidth <= innerWidth')
        expect(card.get_by_text('Overdue', exact=True)).to_be_visible()
        card.get_by_role('button', name='Mark done').click()
        expect(page.get_by_text('Draft ready for review.', exact=True)).to_be_visible()
        expect(page.get_by_role('button', name='Approve and save')).to_be_visible()
        assert admin.get('/api/tasks').json()[0]['status'] == 'open'
        assert not screen.errors


@pytest.mark.parametrize('width', [390, 1280])
def test_chat_draft_is_filled_in_a_pop_up_form_then_approved_on_its_card(admin, browser, width):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional form villa'})
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('add a task')
        page.locator('#chatSend').click()
        card = page.locator('.cx-card')
        expect(card).to_contain_text('Still to fill in: Project, Task title')
        expect(page.locator('#chatMessages').locator('form, input, select, textarea')).to_have_count(0)
        expect(page.get_by_role('button', name='Approve and save')).to_have_count(0)
        card.get_by_role('button', name='Open form').click()
        dialog = page.get_by_role('dialog')
        dialog.get_by_label('Project').select_option('Fictional form villa')
        dialog.get_by_role('button', name='OK').click()
        expect(dialog).to_be_visible()                                     # the title is still needed
        page.evaluate('render()')                                          # a refresh behind the form keeps what is typed
        expect(dialog.get_by_label('Project')).to_have_value('Fictional form villa')
        dialog.get_by_label('Task title').fill('Check <b>tiles</b>')
        dialog.get_by_label('Due date', exact=True).fill('2030-05-06')
        dialog.get_by_role('button', name='Add detail').click()
        dialog.locator('#fcTray').get_by_text('Description').click()
        dialog.get_by_role('textbox', name='Description').fill('Count the broken ones')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        dialog.get_by_role('button', name='OK').click()
        expect(dialog).to_have_count(0)
        for text in ('Fictional form villa', 'Check <b>tiles</b>', 'Count the broken ones'):
            expect(card).to_contain_text(text)
        assert admin.get('/api/tasks').json() == []                        # OK alone saves nothing
        card.get_by_role('button', name='Change details').click()
        dialog.get_by_label('Task title').fill('Check tiles')
        dialog.get_by_role('button', name='OK').click()
        expect(card).to_contain_text('Check tiles')
        card.get_by_role('button', name='Approve and save').click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible()
        saved = admin.get('/api/tasks').json()
        assert [(row['title'], row['due_date']) for row in saved] == [('Check tiles', '2030-05-06')]
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1280])
def test_chat_shortcut_opens_a_form_then_card_then_next_step(admin, browser, width):
    from .test_v098_universal_accounting import vendor
    books(admin)
    vendor(admin)
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        shortcut = page.locator('.cx-sample-card', has_text='Log an expense')
        shortcut.click()
        dialog = page.get_by_role('dialog', name='Log an expense')
        before = admin.get('/api/chat/sessions').json()
        expect(dialog.get_by_label('Amount')).to_be_visible()
        dialog.get_by_role('button', name='Cancel').click()
        assert admin.get('/api/chat/sessions').json() == before                             # closing the form leaves nothing behind
        shortcut.click()
        dialog.get_by_label('Amount').fill('5,000')
        dialog.get_by_label('Project').select_option('Fictional Project A')
        dialog.get_by_role('button', name='OK').click()
        expect(dialog.get_by_role('alert')).to_be_visible()                                 # supplier and account are needed
        dialog.get_by_label('Supplier').select_option('ABC Fictional Suppliers')
        dialog.get_by_label('Paid through').select_option('Cash in Hand')
        dialog.get_by_label('Note').fill('Cement')
        dialog.get_by_role('button', name='OK').click()
        card = page.locator('.cx-card')
        expect(card.locator('.cx-headline')).to_have_text('₹5,000 · Cement · ABC Fictional Suppliers · Fictional Project A · Cash in Hand')
        expect(card.locator('.cx-alert')).to_contain_text('below zero')
        expect(card.locator('.cx-minor')).to_contain_text('No receipt attached.')
        expect(card.get_by_role('button', name='Approve and save')).to_be_in_viewport(ratio=1)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/expense-{width}.png")
        card.locator('[data-cx-bill]').set_input_files({'name': 'fictional-bill.png', 'mimeType': 'image/png', 'buffer': png()})
        expect(card).to_contain_text('1 file attached')
        expect(card.get_by_text('No receipt attached.')).to_have_count(0)
        for box in card.get_by_role('checkbox').all():
            box.check()
        card.get_by_role('button', name='Approve and save').click()
        again = page.get_by_role('button', name='Add another expense')
        expect(again).to_be_visible()
        expect(page.get_by_role('button', name='Open Fictional Project A')).to_be_visible()
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/saved-{width}.png")
        again.click()
        expect(dialog.get_by_label('Project').locator('option:checked')).to_have_text('Fictional Project A')
        expect(dialog.get_by_label('Paid through').locator('option:checked')).to_have_text('Cash in Hand')
        expect(dialog).to_contain_text('Same as last time, please check')
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/form-{width}.png")
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1280])
def test_chat_asks_which_day_and_takes_a_small_payee(admin, browser, monkeypatch, width):
    """"kal" is settled with one tap on the card, and a mistri is paid without making them a supplier."""
    books(admin)
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: {'intent': 'record_cost', 'provider': 'openai', 'questions': [], 'data': {
        'project': 'Fictional Project A', 'amount_paise': 150000, 'title': 'Tiling', 'vendor': 'Raju Mistri', 'date': None}})
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('kal Raju Mistri ko tiling ke 1500 diye, Fictional Project A')
        page.locator('#chatSend').click()
        card = page.locator('.cx-card')
        expect(card).to_contain_text('Raju Mistri')
        expect(page.get_by_text('Which day was it?')).to_be_visible()
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/kal-{width}.png")
        page.get_by_role('button', name='Yesterday').click()
        expect(page.get_by_text('Which day was it?')).to_have_count(0)
        card.get_by_role('button', name='Open form').click()
        dialog = page.get_by_role('dialog')
        expect(dialog.get_by_label('Paid to')).to_have_value('Raju Mistri')
        dialog.get_by_label('Paid through').select_option('Cash in Hand')
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/payee-{width}.png")
        dialog.get_by_role('button', name='OK').click()
        expect(card.locator('.cx-headline')).to_contain_text('Raju Mistri')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        for box in card.get_by_role('checkbox').all():
            box.check()
        card.get_by_role('button', name='Approve and save').click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_chat_asks_how_a_typed_expense_was_paid(admin, browser):
    books(admin)
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('Spent 500 on cement for Fictional Project A')
        page.locator('#chatSend').click()
        expect(page.get_by_text('How was it paid?')).to_be_visible()
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/paid-390.png")
        page.get_by_role('button', name='UPI or bank').click()
        expect(page.get_by_text('How was it paid?')).to_have_count(0)
        expect(page.get_by_text('Cash is filled in for now')).to_have_count(0)
        expect(page.locator('.cx-card')).to_contain_text('Bank')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1280])
def test_chat_adds_a_new_supplier_from_the_card_and_holds_approve(admin, browser, monkeypatch, width):
    """Approve appears only once the expense can be saved, the form's questions are not asked again, and nothing covers the card."""
    books(admin)
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: {
        'intent': 'record_cost', 'provider': 'openai', 'questions': ['What payment mode was used?'], 'data': {
            'project': 'Fictional Project A', 'amount_paise': 1500000, 'title': 'Tiling', 'vendor': 'Raju Mistri', 'date': None}})
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 640}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('gave Raju Mistri 15000 for tiling, Fictional Project A')
        page.locator('#chatSend').click()
        card, approve = page.locator('.cx-card'), page.get_by_role('button', name='Approve and save')
        expect(card).to_contain_text('Raju Mistri is not one of your suppliers')
        expect(page.get_by_text('What payment mode was used?')).to_have_count(0)
        expect(approve).to_have_count(0)
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/supplier-{width}.png")
        page.get_by_role('button', name='Add Raju Mistri as a supplier').click()
        expect(card).to_contain_text('New supplier')
        expect(approve).to_have_count(0)
        card.get_by_role('button', name='Open form').click()
        dialog = page.get_by_role('dialog')
        expect(dialog.get_by_label('New supplier')).to_have_value('Raju Mistri')
        dialog.get_by_label('Paid through').select_option('Cash in Hand')
        dialog.get_by_role('button', name='OK').click()
        expect(approve).to_be_visible()
        page.locator('#chatMessages').evaluate('el => { el.scrollTop = 0; el.dispatchEvent(new Event("scroll")); }')
        jump = page.locator('#cxJump')
        if jump.is_visible():
            thread, row = page.locator('#chatMessages').bounding_box(), jump.bounding_box()
            assert row['y'] >= thread['y'] + thread['height'] - 1
        assert card.locator('.cx-decide').evaluate('el => getComputedStyle(el).position') == 'static'
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/ready-{width}.png")
        for box in card.get_by_role('checkbox').all():
            box.check()
        approve.click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert not screen.errors, sorted(screen.errors)


def test_chat_two_costs_are_settled_with_one_tap(admin, browser):
    books(admin)
    vendor(admin)
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('kal cement 5000, sand 2000 diya for Fictional Project A')
        page.locator('#chatSend').click()
        expect(page.locator('.cx-card .cx-item')).to_have_count(2)
        expect(page.get_by_text('How was it paid?')).to_have_count(1)
        if os.environ.get('CX_SHOTS'):
            page.screenshot(path=f"{os.environ['CX_SHOTS']}/two-390.png")
        page.get_by_role('button', name='UPI or bank').click()
        expect(page.get_by_text('How was it paid?')).to_have_count(0)
        page.get_by_role('button', name='Yesterday').click()
        expect(page.get_by_text('Which day was it?')).to_have_count(0)
        expect(page.get_by_text('2 entries')).to_be_visible()
        approve = page.get_by_role('button', name='Approve and save')
        for number in range(2):
            expect(approve).to_have_count(0)
            page.get_by_role('button', name='Open form').first.click()
            dialog = page.get_by_role('dialog')
            dialog.get_by_label('Supplier').select_option('ABC Fictional Suppliers')
            dialog.get_by_role('button', name='OK').click()
            expect(dialog).to_have_count(0)
        expect(approve).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_chat_supplier_form_keeps_the_person_in_the_form_when_the_server_refuses(admin, browser):
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('add a vendor')
        page.locator('#chatSend').click()
        page.get_by_role('button', name='Open form').click()
        dialog = page.get_by_role('dialog')
        dialog.get_by_label('Supplier name').fill('Fictional Tile House')
        dialog.get_by_label('Phone').fill('9800000011')
        dialog.get_by_role('button', name='Add detail').click()
        dialog.locator('#fcTray').get_by_text('Payment terms (days)').click()
        dialog.get_by_role('spinbutton', name='Payment terms (days)').fill('15')
        page.route('**/api/tickets/items/*', lambda route: route.fulfill(status=422, json={'detail': 'Fictional refusal.'}))
        dialog.get_by_role('button', name='OK').click()
        expect(dialog.get_by_role('alert')).to_contain_text('Fictional refusal.')
        expect(dialog.get_by_label('Supplier name')).to_have_value('Fictional Tile House')
        page.unroute('**/api/tickets/items/*')
        dialog.get_by_role('button', name='OK').click()
        expect(page.locator('.cx-card')).to_contain_text('Fictional Tile House')
        page.get_by_role('button', name='Approve and save').click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_chat_task_card_asks_for_a_new_due_date_in_a_pop_up(admin, browser, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional date site'}).json()
    approved_form(admin, 'post', '/api/tasks', {'project_id': project['id'], 'title': 'Fictional dated task',
                                               'assignee': 'admin', 'due_date': '2000-01-01'})
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('What tasks are open for me?')
        page.locator('#chatSend').click()
        record = page.locator('.cx-record-card')
        expect(record).to_have_count(1)
        expect(record.locator('form, input, textarea')).to_have_count(0)
        record.locator('button', has_text='due').click()
        dialog = page.get_by_role('dialog')
        dialog.locator('input[type=date]').fill('2030-01-02')
        dialog.get_by_role('button', name='OK').click()
        expect(dialog).to_have_count(0)
        expect(page.get_by_role('button', name='Approve and save')).to_be_visible()
        assert admin.get('/api/tasks').json()[0]['due_date'] == '2000-01-01'
        assert not screen.errors, sorted(screen.errors)


def test_waiting_ticket_can_be_reviewed_and_approved_from_card(admin, browser, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional review site'}).json()
    draft = write(admin, 'post', '/api/tasks', {
        'project_id': project['id'], 'title': 'Review fictional site plans',
    }).json()
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        screen.page.locator('#chatInput').fill(f"Review ticket #{draft['ticket_id']}")
        screen.page.locator('#chatSend').click()
        approve = screen.page.get_by_role('button', name='Approve and save')
        expect(approve).to_be_visible()
        assert approve.get_attribute('data-card-token')
        assert admin.get('/api/tasks').json() == []
        approve.click()
        expect(screen.page.get_by_text('Saved.', exact=False).last).to_be_visible()
        assert admin.get('/api/tasks').json()[0]['title'] == 'Review fictional site plans'
        assert not screen.errors


def test_a_task_card_follows_the_task_after_it_is_approved_from_the_chat(admin, browser, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional refresh site'}).json()
    for title in ('Fictional first refresh task', 'Fictional second refresh task'):
        made = approved_form(admin, 'post', '/api/tasks', {
            'project_id': project['id'], 'title': title, 'assignee': 'admin', 'due_date': '2000-01-01',
        })
        assert made.status_code == 200, made.text
    with browser.new_context(service_workers='block', viewport={'width': 390, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.locator('#chatInput').fill('What tasks are open for me?')
        page.locator('#chatSend').click()
        cards = page.locator('.cx-record-card')
        first = cards.filter(has_text='Fictional first refresh task')
        second = cards.filter(has_text='Fictional second refresh task')
        expect(first).to_have_count(1)
        expect(second.get_by_role('button', name='Mark done')).to_be_visible()
        first.get_by_role('button', name='Mark done').click()
        expect(page.get_by_text('Draft ready for review.', exact=True)).to_be_visible()
        page.get_by_role('button', name='Approve and save').click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible()
        # The list on screen now matches the saved task: the finished one is gone, the other keeps working buttons.
        expect(first).to_have_count(0)
        expect(second).to_have_count(1)
        expect(second.get_by_role('button', name='Mark done')).to_be_visible()
        expect(page.get_by_text('Updated to match your current records.', exact=True)).to_be_visible()
        assert {row['title']: row['status'] for row in admin.get('/api/tasks').json()}['Fictional first refresh task'] == 'done'
        assert not screen.errors, sorted(screen.errors)


def test_a_missing_client_can_be_added_from_the_form_picker(admin, browser):
    context = browser.new_context(service_workers='block')
    try:
        screen = Screen(context, admin)
        page = screen.page
        # any form with a client picker gets the option; a plain one keeps this test independent of one screen
        page.evaluate("""() => document.body.insertAdjacentHTML('beforeend',
            '<form id="qaProbe"><label for="qaSel">Client</label><select id="qaSel" name="client_id"><option value="">None</option></select></form>')""")
        picker = page.locator('#qaSel')
        expect(picker.locator('option', has_text='+ Add new client')).to_have_count(1)
        picker.select_option(label='+ Add new client…')
        box = page.locator('dialog[open]')
        box.get_by_label('Name').fill('Fictional Picker Client')
        box.get_by_role('button', name='Save and use').click()
        expect(picker.locator('option:checked')).to_have_text('Fictional Picker Client')
        assert not screen.errors, sorted(screen.errors)
    finally:
        context.close()


def test_a_manager_sees_only_the_sign_in_link_buttons_on_the_portal_screen(admin, browser, monkeypatch):
    from .test_client_passkeys import DOMAIN, make_portal

    monkeypatch.setenv('STUDIOOS_PORTAL_DOMAIN', DOMAIN)
    pid, _cid = make_portal(admin, 'Fictional link villa', 'link-villa')
    add_user(admin, 'fictional.link.pm', 'manager')
    with client_for('fictional.link.pm') as manager:
        with browser.new_context(service_workers='block', viewport={'width': 430, 'height': 900}) as context:
            screen = Screen(context, manager)
            page = screen.page
            page.evaluate('(id) => openProject(id)', pid)
            project_page(page, 'Files & Portal')
            page.get_by_text('Sign-in links', exact=True).click()
            expect(page.get_by_role('button', name='Sign-in link', exact=True)).to_be_visible()
            expect(page.get_by_role('button', name='Lost device')).to_be_visible()
            for hidden in ('Switch off', 'Add person', 'Save'):
                expect(page.get_by_role('button', name=hidden, exact=True)).to_have_count(0)
            expect(page.get_by_label('Address name (letters, numbers, hyphens)')).to_have_count(0)
            page.get_by_role('button', name='Sign-in link', exact=True).click()
            page.get_by_role('button', name='Create link').click()
            expect(page.get_by_text('Sign-in link for Asha Fictional', exact=True)).to_be_visible()
            expect(page.get_by_role('textbox', name='Sign-in link')).to_have_value(re.compile(r'^https://link-villa\.portal\.example\.test/portal-api/ui/enrol\.html#.+'))
            assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [360, 390, 1280])
def test_my_work_open_record_hands_off_the_selected_task(admin, browser, width):
    from studioos.mywork_routes import local_clock

    username = 'fictional.handoff.architect'
    architect_id = add_user(admin, username, 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Handoff Studio'})
    pid = project.json()['id']
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [architect_id]}).status_code == 200
    titles = ['Draw the fictional entrance', 'Review the fictional courtyard']
    due = local_clock()[0].isoformat()
    first_id, selected_id = [
        approved_form(admin, 'post', '/api/tasks', {
            'project_id': pid, 'title': title, 'assignee': username, 'due_date': due,
        }).json()['id']
        for title in titles
    ]
    install(admin, 'work')
    _issue(admin, pid, architect_id)

    phone = width < 768

    def activate(locator):
        if phone:
            locator.tap()
        else:
            locator.click()

    with client_for(username) as architect, browser.new_context(
        viewport={'width': width, 'height': 800}, is_mobile=phone, has_touch=phone, service_workers='block',
    ) as context:
        screen = Screen(context, architect)
        page = screen.page
        if phone:
            activate(page.locator('[data-shell-tab="home"]'))
        else:
            activate(page.locator('.nav-link[data-section="home"]'))
        activate(page.get_by_role('button', name='Open My work', exact=True))

        # the first task leads the page; the second is a row in the list under it
        first = page.locator('.mw-focus')
        selected = page.locator('.mw-row-main', has_text=titles[1])
        expect(first).to_contain_text(titles[0])
        expect(first).to_contain_text('due today')
        expect(selected).to_contain_text('Due today')
        drawer = page.locator('#senseDrawer')
        title = drawer.locator('#senseDrawerTitle')
        close = drawer.get_by_role('button', name='Close panel')
        status = drawer.locator('.tp-drawer-hero .tp-status-pill')
        action = drawer.get_by_role('button', name='In review', exact=True)

        # One panel, not two: the task opens with everything about it.
        activate(selected)
        expect(title).to_have_text(re.compile(r' · ' + titles[1] + r'$'))
        expect(status).to_have_text('Not started')   # same words as the status menu (round 7)
        for control in (status, action):
            expect(control).to_be_in_viewport(ratio=1)
            box = control.bounding_box()
            assert box and 0 <= box['x'] and box['x'] + box['width'] <= width

        activate(drawer.get_by_text('ask someone to review this anyway', exact=False))   # no review is asked for, so the box is folded
        drawer.get_by_placeholder('Paste evidence link', exact=False).fill('https://example.test/fictional-drawing')
        with page.expect_response(re.compile(r'/api/tasks/\d+/transition$')) as transition:
            activate(action)
        response = transition.value
        assert response.url.endswith(f'/api/tasks/{selected_id}/transition')
        assert response.ok
        result = response.json()
        assert result['applied'] is False
        assert architect.get(f'/api/tasks/{selected_id}').json()['status'] == 'open'
        approved = write(admin, 'post', f'/api/tickets/{result["ticket_id"]}/approve-and-save')
        assert approved.status_code == 200, approved.text
        assert architect.get(f'/api/tasks/{first_id}').json()['status'] == 'open'

        expect(action).to_be_enabled()
        activate(close)
        expect(drawer).to_be_hidden()
        activate(selected)
        expect(title).to_have_text(re.compile(r' · ' + titles[1] + r'$'))
        expect(status).to_have_text('In review')
        activate(close)
        expect(drawer).to_be_hidden()

        activate(page.get_by_role('button', name=re.compile('Assigned to me')))
        activate(page.get_by_role('button', name=re.compile('Fictional High issue')))
        # a snag has no task panel; it still says Open record and goes to its project
        activate(drawer.get_by_role('button', name='Open record', exact=True))
        expect(page.get_by_role('heading', name='Fictional Handoff Studio', exact=True)).to_be_visible()
        expect(drawer).to_be_hidden()
        assert not screen.errors, sorted(screen.errors)


from .test_v025_site_expense_flow import site  # noqa: E402,F401  (fixture)


@pytest.mark.parametrize('width', [360, 390])
@pytest.mark.parametrize('reattach', [True, False], ids=['reattach', 'acknowledge'])
def test_reopened_site_expense_requires_confirming_lost_receipt(
    admin, browser, site, tmp_path, monkeypatch, width, reattach,
):
    from studioos.db import Document, FinanceExpense
    from .test_v098_universal_accounting import save

    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'intake'))
    project, _, engineer, _, _ = site
    company = finance_setup(admin)
    context = browser.new_context(viewport={'width': width, 'height': 780}, has_touch=True,
                                  is_mobile=True, service_workers='block')
    try:
        page = Screen(context, engineer).page
        requests = []
        page.on('request', lambda req: requests.append(urlsplit(req.url).path) if req.method == 'POST' else None)

        def open_expense():
            page.locator('#senseQuickNewBtn').tap()
            page.get_by_role('menuitem', name='Site expense', exact=True).tap()
            form = page.get_by_role('dialog', name='Site expense')
            expect(form.locator('#se-photo')).to_be_visible()
            return form

        def choose_receipt(form):
            form.locator('#se-photo').set_input_files({
                'name': 'fictional-receipt.png', 'mimeType': 'image/png', 'buffer': png(),
            })
            expect(form.get_by_role('button', name='Remove photo')).to_be_visible()

        form = open_expense()
        form.get_by_label('What was it for?').fill('Fictional telephone site supplies')
        form.get_by_label('Amount (₹, up to 5,000)').fill('123.45')
        form.locator('#se-vendor_id').select_option(value='none')
        form.locator('#se-unregistered-payee').fill('Fictional paper seller')
        kinds = form.locator('#se-cost_account_id')
        if kinds.count():                                  # the firm keeps no list of expense categories, so the form asks for the kind of cost
            kinds.select_option(index=1)
        choose_receipt(form)
        form.get_by_role('button', name='Close', exact=True).tap()
        expect(form).not_to_be_visible()

        form = open_expense()
        expect(form.get_by_text('Draft restored from earlier.')).to_be_visible()
        expect(form.get_by_label('Amount (₹, up to 5,000)')).to_have_value('123.45')
        expect(form.locator('#se-unregistered-payee')).to_have_value('Fictional paper seller')
        expect(form.get_by_text('Your receipt photo was not saved with this draft.', exact=False)).to_be_visible()
        acknowledgement = form.get_by_role('checkbox', name='Send without the receipt')
        expect(acknowledgement).to_be_visible()
        submit = form.get_by_role('button', name='Send for approval')
        submit.tap()
        expect(form).to_be_visible()
        assert '/api/site-expenses' not in requests
        assert '/api/intake/upload' not in requests

        if reattach:
            choose_receipt(form)
            expect(acknowledgement).not_to_be_visible()
        else:
            acknowledgement.check()
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/site-expenses'
                                  and response.request.method == 'POST') as submitted:
            submit.tap()
        assert submitted.value.ok, submitted.value.text()
        assert 'pending_receipt_photo' not in submitted.value.request.post_data_json
        ticket = submitted.value.json()
        item = admin.get(f'/api/tickets/{ticket["ticket_id"]}').json()['items'][0]
        assert bool(item['after'].get('receipt_intake_id')) == reattach
        assert admin.get(f'/api/finance-ledger/journals/{company}').json() == []
        posted = save(admin, ticket)  # Existing owner approval; the mobile submission uses the actual UI.
        with SessionLocal() as db:
            expense = db.get(FinanceExpense, posted['id'])
            assert bool(expense.receipt_id) == reattach
            if reattach:
                assert db.get(Document, expense.receipt_id).project_id == project
        totals = admin.get(f'/api/finance-ledger/trial-balance/{company}').json()
        assert totals['total_debit_paise'] == totals['total_credit_paise'] == 12345
        assert len(admin.get(f'/api/finance-ledger/journals/{company}').json()) == 1
        assert requests.count('/api/site-expenses') == 1
        assert requests.count('/api/intake/upload') == int(reattach)
    finally:
        context.close()


@pytest.mark.parametrize('width', [360, 390])
def test_task_owner_picker_disambiguates_equal_names_on_phone(admin, browser, width):
    from .test_personal_tasks_and_panel import _make_logged_in_user

    one_id, two_id = 'fictional_design_one', 'fictional_design_two'
    name = 'Fictional Architect'
    one = _make_logged_in_user(admin, one_id, 'architect', name)
    two = _make_logged_in_user(admin, two_id, 'architect', name)
    users = [person.get('/api/auth/me').json()['user']['id'] for person in (one, two)]
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Owner Project'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': users}).is_success
    context = browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                                  is_mobile=True, service_workers='block')
    try:
        screen = Screen(context, admin)
        screen.open_view('tasks')
        page = screen.page
        page.get_by_role('button', name='New task', exact=False).first.tap()
        form = page.get_by_role('dialog', name='Create task')
        expect(form).to_be_visible()
        owner = form.locator('#tpAssignee')
        options = form.locator('#tpPeopleList option').evaluate_all(
            "(choices) => choices.map(option => ({value: option.value, label: option.label}))")
        for username in (one_id, two_id):
            # F11: the suggestion shows the name, the role and the username (role is Architect here).
            assert {'value': username, 'label': f'{name} · Architect · {username}'} in options
        title = 'Fictional issue drawing'
        form.locator('#f-title').fill(title)
        owner.fill(name)
        assert owner.evaluate('(element, width) => element.getBoundingClientRect().width <= width', width)
        submit = form.locator('#saveEntry')
        requests = []
        page.on('request', lambda request: requests.append(request.url) if request.method == 'POST'
                and urlsplit(request.url).path == '/api/tasks' else None)
        submit.tap()
        expect(form).to_be_visible()
        assert not requests
        owner.fill(two_id)
        with page.expect_response(lambda response: urlsplit(response.url).path == '/api/tasks'
                                  and response.request.method == 'POST') as sent:
            submit.tap()
        assert sent.value.ok, sent.value.text()
        assert sent.value.request.post_data_json['assignee'] == two_id
        saved = sent.value.json()
        assert saved['direct_saved'] is True and saved['state'] == 'committed', saved
        expect(form).to_be_hidden()
        expect(page.get_by_text('Task saved.', exact=True)).to_be_visible()
        created = [row for row in admin.get('/api/tasks').json() if row['title'] == title]
        assert len(created) == 1, 'Saving must create exactly one task for the selected owner'
        task = created[0]
        for viewer, assigned in ((one, False), (two, True)):
            result = viewer.get('/api/my-work?section=assigned&period=all')
            assert result.is_success
            assert (f'task:{task["id"]}' in {item['id'] for item in result.json()['items']}) == assigned
    finally:
        context.close()
        one.close()
        two.close()


@pytest.mark.parametrize('width', [360, 390])
def test_task_save_labels_match_clean_owner_outcomes(admin, browser, width):
    from playwright.sync_api import expect

    with browser.new_context(viewport={'width': width, 'height': 800}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tasks')
        page.get_by_role('button', name='New task', exact=False).first.tap()
        dialog = page.get_by_role('dialog', name='Create task')
        expect(dialog.get_by_role('switch', name='Personal task')).to_be_checked()     # no project yet, so it can only be personal
        initial = 'Fictional field sketch for unit B'
        final = 'Fictional field sketch revised for unit B'
        dialog.locator('#f-title').fill(initial)
        create = dialog.get_by_role('button', name='Save task', exact=True)
        expect(create).to_be_visible(timeout=3000)
        with page.expect_response(lambda ans: urlsplit(ans.url).path == '/api/tasks'
                                  and ans.request.method == 'POST') as created:
            create.tap()
        assert created.value.ok
        assert created.value.json()['direct_saved'] is True
        expect(page.get_by_text('Task saved.', exact=True)).to_be_visible()
        record = next(row for row in admin.get('/api/tasks').json() if row['title'] == initial)
        row = page.get_by_role('row').filter(has_text=initial)
        expect(row).to_be_visible()
        row.tap()
        page.get_by_role('button', name='Edit task', exact=True).tap()
        edit_dialog = page.get_by_role('dialog', name=re.compile('Edit task'))
        expect(edit_dialog.locator('#f-title')).to_have_value(initial)
        edit_dialog.locator('#f-title').fill(final)
        edit = edit_dialog.get_by_role('button', name='Save changes', exact=True)
        expect(edit).to_be_visible(timeout=3000)
        with page.expect_response(lambda ans: urlsplit(ans.url).path == f"/api/tasks/{record['id']}"
                                  and ans.request.method == 'PATCH') as updated:
            edit.tap()
        assert updated.value.ok and updated.value.json()['direct_saved'] is True
        expect(page.get_by_text('Task updated.', exact=True)).to_be_visible()
        expect(page.get_by_role('row').filter(has_text=final)).to_be_visible()
        assert admin.get(f"/api/tasks/{record['id']}").json()['title'] == final
        records = admin.get('/api/tasks').json()
        assert sum(row['title'] in (initial, final) for row in records) == 1
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [360, 390])
def test_site_engineer_saves_daily_report_once_at_phone_width(browser, site, width):
    project, _, engineer, _, _ = site
    note = 'Fictional site team installed the sample cabinet'
    with browser.new_context(viewport={'width': width, 'height': 820}, has_touch=True,
                             is_mobile=True, service_workers='block') as context:
        screen = Screen(context, engineer)
        screen.open_view('site')
        page = screen.page
        page.get_by_role('button', name='New site report', exact=False).tap()
        form = page.locator('#swSheet')
        form.get_by_label('Work done', exact=True).fill(note)
        form.get_by_label('How many', exact=True).fill('2')
        form.get_by_label('Work planned', exact=True).fill('Fictional handles')
        submit = form.get_by_role('button', name='Save report', exact=True)
        expect(submit).to_be_visible()
        with page.expect_response(lambda res: urlsplit(res.url).path == '/api/site/save'
                                  and res.request.method == 'POST') as posted:
            submit.tap()
        assert posted.value.ok and posted.value.json()['saved'] is True
        expect(page.get_by_text('Report saved.', exact=True)).to_be_visible()
        expect(form).to_be_hidden()
        submitted = posted.value.request.post_data_json
        assert submitted['request_key']
        replay = write(engineer, 'post', '/api/site/save', submitted)
        assert replay.is_success
        assert replay.json()['ticket_id'] == posted.value.json()['ticket_id']
        matching = [entry for entry in engineer.get('/api/site-reports').json()
                    if note in entry['note']]
        assert len(matching) == 1
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1440])
def test_books_bill_amount_and_cancel(admin, browser, width):
    from .test_zoho_bookkeeping import _setup_with_chart

    _setup_with_chart(admin)
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('books')
        page = screen.page
        page.get_by_role('button', name='+ Supplier bill', exact=True).click()
        drawer = page.locator('#senseDrawer')
        form = drawer.locator('#bkBillForm')
        form.locator('[name=line_qty]').fill('3')
        form.locator('[name=line_rate]').fill('125.50')
        amount = form.locator('[name=line_amount]')
        expect(amount).to_have_value('376.50')
        expect(amount).not_to_be_editable()
        expect(form.locator('#bkBillTotal')).to_contain_text('376.5')
        form.locator('[name=line_qty]').clear()
        form.locator('[name=line_rate]').clear()
        expect(amount).to_be_editable()
        amount.fill('100')
        expect(form.locator('#bkBillTotal')).to_contain_text('Net payable ₹100')
        drawer.get_by_role('button', name='Cancel', exact=True).click()
        expect(drawer).not_to_have_class(re.compile(r'\bopen\b'))
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1440])
def test_bill_details_over_the_list(admin, browser, width):
    from .test_integrity_direct_bills import _bill
    from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

    entity, project, supplier = _setup_with_chart(admin)
    bill_id = _bill(admin, entity, supplier, project, _acc_by_code(entity, 'CEMENT'),
                    number='FICT-RESERVE', taxable=100_000, tds=0)
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('books')
        page = screen.page
        page.get_by_role('button', name='All bills', exact=True).click()   # a full page now, not a side panel
        search = page.get_by_label('Search bills')
        search.fill('FICT-RESERVE')
        page.locator('[data-ml-table]').get_by_role('button', name='FICT-RESERVE', exact=True).click()
        sheet = page.get_by_role('dialog', name='Bill details')
        sheet.locator('summary').filter(has_text='Record a payment').click()
        expect(sheet.locator('[name=amount]')).to_have_value('1180.00')
        page.keyboard.press('Escape')
        expect(sheet).to_have_count(0)
        expect(search).to_have_value('FICT-RESERVE')
        expect(page.locator('[data-ml-row]')).to_have_count(1)
        assert not screen.errors, sorted(screen.errors)


def test_project_site_report_shows_without_reload(admin, browser):
    name = 'Fictional Juniper Studio'
    approved_form(admin, 'post', '/api/projects', {'name': name})
    note = 'Fictional team measured the display shelves'
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(name, exact=True).first.click()
        page.get_by_role('button', name='Add site report', exact=True).click()
        dialog = page.locator('#swSheet')
        dialog.get_by_label('Work done', exact=True).fill(note)
        dialog.get_by_label('Nobody on site').check()
        dialog.get_by_label('Materials received (optional)').fill('Fictional veneer')
        dialog.get_by_label('Work planned', exact=True).fill('Review the measurements')
        dialog.get_by_role('button', name='Save report', exact=True).click()
        expect(dialog).not_to_be_visible()
        expect(page.get_by_text(note, exact=False)).to_be_visible()
        project_page(page, 'Site & Snags')
        expect(page.get_by_text(note, exact=False)).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [320, 844, 1024])
def test_report_header_actions_fit_inside_the_view(admin, browser, width):
    post_example_invoice(admin)
    with browser.new_context(viewport={'width': width, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin)
        screen.open_view('reports')
        page = screen.page
        for label in ('Account menu', 'Notices'):
            button = page.get_by_role('button', name=label, exact=True)
            expect(button).to_be_visible()
            box = button.bounding_box()
            assert box and box['x'] >= 0 and box['x'] + box['width'] <= width
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        if width == 320:
            page.locator('#senseQuickNewBtn').click()
            expect(page.locator('#senseQuickNewMenu').get_by_role('menuitem', name='Task', exact=True)).to_be_in_viewport()
        assert not screen.errors, sorted(screen.errors)


def test_payment_review_follows_inbox_and_editor_errors_stay_in_dialog(admin, browser):
    from .test_integrity_direct_bills import _bill
    from .test_v098_universal_accounting import propose
    from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

    entity, project, supplier = _setup_with_chart(admin)
    bank = _acc_by_code(entity, '1000')
    bill_id = _bill(admin, entity, supplier, project, _acc_by_code(entity, 'CEMENT'), number='FICT-EDIT-1')
    ticket = propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill_id, 'paid_through_id': bank.id, 'amount_paise': 99950,
        'payment_reference': 'Fictional payment', 'payment_date': '2026-04-15',
        'idempotency_key': 'fictional-payment-editor',
    })['ticket_id']
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate('(id) => senseOfferImmediateReview(id, "Payment ready")', ticket)
        preview = page.locator('#senseDrawerBody')
        expect(preview).to_contain_text('FICT-EDIT-1')
        expect(preview).to_contain_text('ABC Fictional Suppliers')
        expect(preview).to_contain_text('₹999.50')
        page.get_by_role('button', name='Open Inbox').click()
        inbox = page.locator('#ticketReview')
        expect(inbox).to_contain_text('FICT-EDIT-1')
        page.reload()
        expect(inbox).to_contain_text('FICT-EDIT-1')
        inbox.get_by_role('button', name='Edit change', exact=True).click()
        dialog = page.locator('#entryDialog')
        expect(dialog.locator('select[name=bill_id]')).to_have_value(str(bill_id))
        expect(dialog.locator('select[name=paid_through_id]')).to_have_value(str(bank.id))
        expect(dialog).not_to_contain_text('fictional-payment-editor')
        dialog.locator('[name=amount_paise]').fill('999.509')
        dialog.get_by_role('button', name='Save changes').click()
        expect(dialog.get_by_role('alert')).to_contain_text('up to two decimal places')
        expect(dialog.get_by_role('alert')).to_be_in_viewport()
        dialog.get_by_role('button', name='Cancel').click()
        expect(dialog.get_by_role('alert')).to_have_count(0)
        expect(page.locator('#toasts')).not_to_contain_text('up to two decimal places')
        assert not screen.errors, sorted(screen.errors)


def test_approval_drawer_and_inbox_show_identical_financial_details(admin, browser):
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        failures = screen.page.evaluate("""() => {
          const lines = [{side:'debit', amount_paise:70025}, {side:'credit', amount_paise:70025}];
          const cases = [
            ['finance_manual_journal', {lines}, [{account_id:'Cement', project_id:'Orchard Loft', supplier_id:'Test Slate'}, {account_id:'Sample Bank'}],
              ['Debit', 'Credit', 'Cement', 'Orchard Loft', 'Test Slate', 'Sample Bank']],
            ['finance_direct_bill', {lines:[{quantity:3, unit_rate_paise:82550, tax_rate_bps:1800}]}, [{account_id:'Cement'}], ['3 × ₹825.50','GST 18%','Cement']],
            ['finance_direct_bill_payment', {bill_id:2}, [], ['TL-001']],
            ['sales_quote', {lines:[{quantity:2, rate_paise:89978, tax_rate_bps:1800, sac_hsn:'998391'}]}, [], ['2 × ₹899.78','GST 18%','998391']],
            ['sales_invoice', {lines:[{quantity:3, rate_paise:250000, tax_rate_bps:1800}]}, [{income_account_id:'Design Fees'}], ['3 × ₹2,500.00','Design Fees']],
            ['finance_expense', {lines:[{amount_paise:118000,tax_rate_bps:1800}]}, [], ['₹1,180.00','GST 18%']],
            ['finance_transfer', {transfer_date:'2026-12-15', amount_paise:35050}, [], ['15 Dec 2026','₹350.50']]
          ];
          return cases.flatMap(([item_type, after, line_names, expected]) => {
            const item = {item_type, after, line_names, title:'Fictional approval', display_values:{bill_id:'TL-001'},
              shared_review:true, flags:['Verify this fictional project allocation.']};
            const inbox = proposedValues(item, after) + approvalWarnings(item);
            const drawer = senseReviewRows([item]);
            return [...expected, 'Verify this fictional project allocation.']
              .filter(part => !inbox.includes(part) || !drawer.includes(part));
          });
        }""")
        assert failures == []


def test_unsent_quote_restores_after_back_and_reload(admin, browser):
    post_example_invoice(admin)
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        screen.open_view('sales')
        page.get_by_role('button', name='New quote', exact=True).click()
        form = page.locator('[data-sales-form=quote]')
        form.locator('[name=description]').fill('Fictional shelf design')
        form.locator('[name=rate]').fill('793.50')
        form.locator('[name=until]').fill('2027-01-17')
        page.go_back()
        page.go_forward()
        expect(form.locator('[name=description]')).to_have_value('Fictional shelf design')
        expect(form.locator('[name=rate]')).to_have_value('793.50')
        page.reload()
        expect(form.locator('[name=description]')).to_have_value('Fictional shelf design')
        expect(form.locator('[name=until]')).to_have_value('2027-01-17')
        form.get_by_role('button', name='Cancel', exact=True).click()
        page.reload()
        expect(form).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)


def test_books_and_site_reports_follow_current_project(admin, browser):
    from .test_finance_expense import expense_data
    from .test_v098_universal_accounting import propose, save
    from .test_zoho_bookkeeping import _setup_with_chart

    entity, project, _ = _setup_with_chart(admin)
    annex = 'Fictional Empty Annex'
    approved_form(admin, 'post', '/api/projects', {'name': annex, 'company_id': entity})
    save(admin, propose(admin, 'finance_expense', expense_data(
        admin, entity, project_id=project, amount_paise=15000, note='Fictional orchard expense',
        request_key='fictional-project-expense',
    )))
    approved_form(admin, 'post', '/api/site-reports', {'project_id': project, 'note': 'Fictional orchard report'})
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('site')
        expect(page.get_by_text('Fictional orchard report', exact=False)).to_be_visible()
        page.get_by_role('button', name='Choose project', exact=True).click()
        page.locator('[data-ov="pick-scope"]').filter(has_text=annex).click()
        expect(page.get_by_text('Fictional orchard report', exact=False)).to_have_count(0)
        screen.open_view('books')
        expect(page.get_by_text('The company summary covers all projects.', exact=False)).to_be_visible()
        expect(page.get_by_role('button', name='Fictional Project A', exact=True)).to_have_count(0)
        page.get_by_role('button', name='Expenses', exact=True).click()
        expect(page.locator('#mainContent').get_by_text(f'No expenses for {annex}.')).to_be_visible()   # a full page now, and it names the project
        assert not screen.errors, sorted(screen.errors)


def recent_working_day():
    """The latest date that is neither in the future nor the weekly day off (Sunday), in the studio's own time zone, so time-entry
    tests do not depend on which weekday they run on."""
    import datetime as _dt
    from studioos.time_routes import studio_today
    day = studio_today()
    while day.weekday() == 6:
        day -= _dt.timedelta(days=1)
    return day.isoformat()


def test_mobile_time_error_leaves_correction_reachable(admin, browser):
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('mytime')
        form = page.locator('[data-time-entry]')
        form.locator('[name=activity]').fill('Fictional measure')
        form.locator('[name=work_date]').fill('2099-10-01')
        form.locator('[name=hours]').fill('1.25')
        form.locator('[name=note]').fill('Fictional time note')
        form.get_by_role('button', name='Save time entry').click()
        expect(form.get_by_role('alert')).to_contain_text('cannot be logged for a future date')
        expect(page.locator('#toasts')).not_to_contain_text('cannot be logged for a future date')
        page.get_by_role('tab', name='Submit', exact=True).click()
        page.get_by_role('tab', name='Add time', exact=True).click()
        expect(form.locator('[name=hours]')).to_have_value('1.25')
        expect(form.locator('[name=note]')).to_have_value('Fictional time note')
        form.locator('[name=work_date]').fill(recent_working_day())
        form.get_by_role('button', name='Save time entry').click()
        expect(page.get_by_text('Fictional measure', exact=True)).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1280])
def test_apply_supplier_credit_from_bill_payment_then_pay_remaining(admin, browser, width):
    from .test_books_balance_consistency import BILL_PAYABLE, _vendor_credit
    from .test_integrity_direct_bills import _bill
    from .test_v098_universal_accounting import save
    from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

    entity, project, vendor = _setup_with_chart(admin)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vendor, project, cement)
    save(admin, _vendor_credit(admin, entity, vendor, project, ap, cement, 'DN-PAY-SMOKE', 500_000).json())

    with browser.new_context(viewport={'width': width, 'height': 850}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate('(id) => openParty(id)', vendor)
        expect(page.get_by_text('Available supplier credit:', exact=False)).to_contain_text('₹5,000')
        expect(page.get_by_text('DN-PAY-SMOKE', exact=True)).to_be_visible()
        page.get_by_role('button', name='Pay open bills').click()
        page.get_by_role('button', name='Apply credit to', exact=False).click()
        form = page.locator('#bkApplySourceForm')
        expect(form.get_by_label('Credit note').locator('option:checked')).to_contain_text('DN-PAY-SMOKE')
        form.get_by_label('Credit to apply').fill('999999')
        expect(form.get_by_role('button', name='Send credit for approval')).to_be_disabled()
        form.get_by_label('Credit to apply').fill('2000')
        expect(form.locator('[data-bk-credit-preview]')).to_contain_text('21,400 left on the bill')
        expect(form.locator('[data-bk-credit-preview]')).to_contain_text('3,000 credit left')

        with page.expect_response(lambda response: response.url.endswith('/api/books/bills/allocate')) as drafted:
            form.get_by_role('button', name='Send credit for approval').click()
        assert drafted.value.ok, drafted.value.text()
        ticket = drafted.value.json()['ticket_id']
        assert admin.get(f'/api/books/parties/{vendor}').json()['owed_paise'] == BILL_PAYABLE
        save(admin, {'ticket_id': ticket})
        page.reload()
        screen.open_view('books')
        page.locator('#mainContent').get_by_role('button', name='Bills due & Pay', exact=True).click()
        remaining = page.locator(f'input[name="due_amt_direct_bill_{bill}"]')
        expect(remaining).to_have_value('21400.00')
        expect(page.get_by_text('₹3,000 supplier credit available', exact=True)).to_be_visible()
        pay = page.locator('#bkPaySelectedForm')
        pay.locator(f'input[name="due_pick"][value="direct_bill:{bill}"]').check()
        pay.locator('[name=payment_reference]').fill('FICTIONAL-CREDIT-BALANCE')
        with page.expect_response(lambda response: response.url.endswith('/api/books/pay-selected')) as payment:
            pay.get_by_role('button', name='Pay selected', exact=True).click()
        assert payment.value.ok, payment.value.text()
        save(admin, payment.value.json())
        supplier = admin.get(f'/api/books/parties/{vendor}').json()
        assert supplier['owed_paise'] == 0
        assert supplier['available_supplier_credit_paise'] == 300_000
        assert not screen.errors, sorted(screen.errors)


@pytest.fixture
def walkthrough(admin, browser):
    from .test_zoho_bookkeeping import _setup_with_chart
    _setup_with_chart(admin)
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as ctx:
        screen = Screen(ctx, admin)
        yield screen
        assert not screen.errors


@pytest.mark.parametrize('case', ['company', 'reserved', 'precision'])
def test_walkthrough_payment(walkthrough, case):
    walkthrough.open_view('books')
    p = walkthrough.page
    p.evaluate("""() => {
      state.bk.dueData = {overdue: [1,2].map(id => ({
        entity_id:id, bill_id:id, kind:'direct', invoice_number:'BILL-'+id,
        owed_paise:5000, available_payment_paise:id===1 ? 5000 : 0
      })), paying_accounts:{1:[{id:11,name:'North'}],2:[{id:22,name:'South'}]}};
      state.bk.dueCompanyId=1;
      openSenseDrawer('Bills due','',bkBillsDueHtml(),'','due');
    }""")
    form = p.locator('#senseDrawer #bkPaySelectedForm')
    form.locator('[name=due_pick]').check()
    if case == 'precision':
        amount = form.locator('[name^=due_amt]')
        amount.fill('1.239')
        expect(form.locator('#bkDueSummary')).to_contain_text('two decimal', timeout=1000)
        amount.fill('1.23')
        expect(form.locator('#bkDueSummary')).to_contain_text('1.23')
        return
    form.locator('#bkDueCompany').select_option('2')
    if case == 'reserved':
        expect(form.locator('#bkDueSelectAll')).to_be_disabled(timeout=1000)
        expect(form).to_contain_text('Select all (0)')
        expect(form.get_by_role('button', name='Pay selected')).to_be_disabled()
    else:
        expect(form).to_have_attribute('data-entity', '2', timeout=1000)
        expect(form).to_contain_text('BILL-2')
        expect(form.locator('[name=paid_through_id]')).to_have_value('22')
        expect(form.locator('[name=due_pick]')).not_to_be_checked()
        form.locator('#bkDueCompany').select_option('1')
        expect(form.locator('[name=due_pick]')).not_to_be_checked()


@pytest.mark.parametrize('view', ['overview', 'activity'])
def test_walkthrough_phone(walkthrough, view):
    p = walkthrough.page
    p.set_viewport_size({'width': 320, 'height': 700})
    walkthrough.open_view(view)
    if view == 'activity':
        p.locator('.activity-row details summary').first.click()
    assert p.evaluate('document.documentElement.scrollWidth') <= 320


def test_walkthrough_log(walkthrough):
    walkthrough.open_view('activity')
    p = walkthrough.page
    p.evaluate("""() => {
        state.tasks=[{id:51,title:'Inspect tiles'}];
        state.gk.data['ac:kind=changes&limit=80']={value:[{action:'ticket_commit',entity_type:'task',entity_id:51,plain:'Saved: Task',
          description:'Ticket #1, item #1: create_task',actor:'Sample',created_at:new Date().toISOString()}]};
        render();
    }""")
    expect(p.locator('.activity-row')).to_contain_text('Inspect tiles', timeout=1000)


def test_walkthrough_budget(walkthrough):
    assert 'supplier bill' in walkthrough.page.evaluate('financial()').lower()


def test_walkthrough_scope(walkthrough):
    walkthrough.open_view('books')
    p = walkthrough.page
    p.evaluate("state.scope={name:'Test',project_id:1}; ovChrome()")
    assert 'shows every project' not in p.locator('#scopeStrip').inner_text()


def test_walkthrough_escape(walkthrough):
    walkthrough.open_view('books')
    p = walkthrough.page
    p.get_by_role('button', name=re.compile('Supplier bill')).last.click()
    field = p.locator('#bkBillForm [name=invoice_number]')
    field.fill('KEEP-123')
    p.once('dialog', lambda dialog: dialog.dismiss())
    p.keyboard.press('Escape')
    assert p.evaluate('SENSE_DRAWER.open')
    expect(field).to_be_visible(timeout=1000)
    expect(field).to_have_value('KEEP-123')
    p.once('dialog', lambda dialog: dialog.accept())
    p.keyboard.press('Escape')
    assert not p.evaluate('SENSE_DRAWER.open')


def test_walkthrough_time(walkthrough):
    walkthrough.open_view('mytime')
    p = walkthrough.page
    f = p.locator('[data-time-entry]')
    f.locator('[name=activity]').fill('Check wardrobe')
    f.locator('[name=work_date]').fill(recent_working_day())
    f.locator('[name=hours]').fill('1.25')
    f.get_by_role('button', name='Save time entry').dblclick()
    p.wait_for_load_state('networkidle')
    p.reload()
    # The app must know who is signed in before a page is opened; opening it earlier showed "could not load" now and then.
    p.wait_for_function('() => state.user && state.user.id')
    expect(p.locator('#mainContent :is(h1, #chatInput)').first).to_be_visible()
    walkthrough.open_view('mytime')
    expect(p.get_by_role('row', name=re.compile('Check wardrobe'))).to_have_count(1)


def test_walkthrough_checklist(walkthrough):
    walkthrough.open_view('tasks')
    p = walkthrough.page
    p.get_by_role('button', name=re.compile('New task')).first.click()
    d = p.get_by_role('dialog').last
    d.get_by_label('Task title', exact=False).fill('Check tiles')
    d.get_by_role('button', name='Add detail').click()
    d.get_by_role('button', name='Checklist', exact=True).click()
    d.get_by_placeholder('Add checklist item…').fill('Check grout')
    d.get_by_role('button', name='Save task').click()
    p.get_by_text('Check tiles', exact=True).first.click()
    expect(d.get_by_role('checkbox', name='Check grout')).to_have_count(1)


def test_walkthrough_sales(admin, browser):
    post_example_invoice(admin)
    with browser.new_context(service_workers='block') as ctx:
        sc = Screen(ctx, admin)
        p = sc.page
        sc.open_view('sales')
        p.get_by_role('button', name=re.compile('New quote')).first.click()
        f = p.locator('[data-sales-form=quote]')
        f.get_by_role('combobox', name=re.compile(r'^Client\b')).select_option(index=1)   # required fields now carry a star in their name
        f.locator('[name=description]').fill('Test wardrobe')
        rate = f.locator('[name=rate]')
        send = f.get_by_role('button', name='Send for approval')
        rate.fill('125.555')
        send.click()
        precision = f.inner_text()
        rate.fill('987.65')
        send.click()
        approve = p.get_by_role('button', name='Approve & Post')
        approve.click()
        convert = p.get_by_role('button', name='Turn into invoice')
        expect(convert).to_be_visible()
        notices = p.locator('#toasts').inner_text()
        convert.click()
        p.get_by_role('button', name='Send for approval').first.click()
        expect(approve).to_be_visible()
        review = p.get_by_role('dialog').last.inner_text()
        assert 'two decimal' in precision and '125.55' in precision
        assert 'not saved yet' not in notices
        assert 'Rounding' in review and '0.43' in review


@pytest.mark.parametrize('width', [390, 1440])
def test_books_directory_and_settings_search(admin, browser, width):
    from .test_zoho_bookkeeping import _setup_with_chart
    _setup_with_chart(admin)
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as ctx:
        screen = Screen(ctx, admin)
        page = screen.page
        screen.open_view('books')
        expect(page.locator('#sectionTabs [data-directory="settings"]')).to_have_count(0)
        if width == 390:                                  # a phone lists the screens from the round button instead
            page.get_by_role('button', name='Screens here').click()
            page.locator('#subMenu summary').filter(has_text='Banking').click()
            page.locator('#subMenu').get_by_role('button', name=re.compile('^Bank feed')).click()
        else:
            page.locator('#sectionTabs [data-directory="money"]').click()
            dialog = page.get_by_role('dialog', name='Books menu')
            dialog.get_by_role('searchbox').fill('reconcile')
            dialog.get_by_role('button', name=re.compile('^Bank feed')).click()
        expect(page.locator('#mainContent h1').first).to_be_visible()
        assert page.evaluate('state.view') == 'bankfeed'
        def open_settings():
            if width == 390:
                screen.open_view('me')
                group = page.locator('#mainContent [data-me-group="settings"]')
                if group.get_attribute('open') is None:
                    group.locator('summary').click()
                group.get_by_role('button', name='Settings', exact=True).click()
            else:
                page.locator('#mainNav [data-section="settings"]').click()

        open_settings()
        dialog = page.get_by_role('dialog', name='Settings')
        dialog.get_by_role('searchbox').fill('numbering')
        dialog.get_by_role('button', name='All settings').click()
        search = page.locator('.as-find input')
        search.fill('zzzznotfound')
        page.locator('.as-find button[type=submit]').click()
        expect(page.get_by_text('No setting matches', exact=False)).to_be_visible()
        page.get_by_role('button', name='Show all', exact=True).click()
        expect(search).to_have_value('')
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        assert not screen.errors
        open_settings()
        if width == 390:
            dialog.locator('summary').filter(has_text='Books').click()
        dialog.get_by_role('button', name='Books preferences').click()
        prefix = page.get_by_role('textbox', name='Invoice number prefix', exact=True)
        prefix.fill('TEST')
        page.get_by_role('button', name='Save Invoice number prefix', exact=True).click()
        expect(page.locator('.as-row').filter(has=prefix).locator('.as-value')).to_have_text('TEST')
        page.reload(wait_until="networkidle")
        screen.open_view('books')
        expect(page.locator('#sectionTabs [data-directory="settings"]')).to_have_count(0)
        open_settings()
        if width == 390:
            dialog.locator('summary').filter(has_text='Books').click()
        dialog.get_by_role('button', name='Books preferences').click()
        expect(prefix).to_have_value('TEST')
        open_settings()
        if width == 390:
            dialog.locator('summary').filter(has_text='AI').click()
        dialog.get_by_role('button', name='AI reader', exact=True).click()
        expect(page.locator('#mainContent .loading')).to_have_count(0)
        assert page.evaluate('state.view') == 'aireader'
        assert not screen.errors


def test_phone_books_more_and_invoice_search(admin, browser):
    post_example_invoice(admin)
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as ctx:
        screen = Screen(ctx, admin)
        page = screen.page
        screen.open_view('books')
        page.locator('#mainContent .money-more summary').click()
        assert page.evaluate('document.documentElement.scrollWidth') <= 390
        screen.open_view('sales')
        page.get_by_role('tab', name=re.compile('^Invoices')).click()
        page.locator('[name=sales_search]').fill('FICT-EXPORT')
        expect(page.locator('table.sales-register tbody [data-label="Still owed"]')).to_contain_text('118')
        assert page.evaluate('document.documentElement.scrollWidth') <= 390
        assert not screen.errors
        screen.open_view('reports')
        page.get_by_label('Choose report').select_option('bs')
        screen.ready()
        expect(page.locator('#rpFrom')).to_have_count(0)
        expect(page.locator('#rpTo')).to_be_visible()
        expect(page.get_by_role('link', name='Export CSV')).to_have_attribute('href', re.compile('balance-sheet'))
        assert not screen.errors


def test_workspace_sidebar_dropdowns(admin, browser):
    finance_setup(admin)
    with browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block') as ctx:
        screen = Screen(ctx, admin)
        page = screen.page
        screen.open_view('books')
        sidebar = page.locator('#sectionTabs')
        sales = sidebar.locator('[data-view=sales]')
        expect(sidebar.locator('[data-view=books]')).to_be_visible()
        expect(sales).to_be_hidden(timeout=1000)
        sidebar.locator('summary').filter(has_text='Sales').click()
        expect(sales).to_be_visible()
        sales.click()
        expect(sales).to_have_attribute('aria-current', 'page')
        sidebar.locator('summary').filter(has_text='Sales').press('Enter')
        expect(sales).to_be_hidden()
        page.evaluate('navRefresh()')
        expect(sales).to_be_hidden()
        sidebar.get_by_role('button', name='Collapse sidebar').click()
        expect(sidebar.locator('summary').first).to_be_hidden()
        sidebar.get_by_role('button', name='Expand sidebar').click()
        screen.open_view('allsettings')
        expect(sidebar.locator('[data-view=allsettings]')).to_be_visible()
        expect(sidebar.locator('[data-view=team]')).to_be_hidden()
        assert not screen.errors


@pytest.mark.parametrize('width', [390, 1440])
def test_books_dashboard_widgets(admin, browser, width):
    from .test_books_ageing_due_date import _bill, _setup_with_chart, _acc_by_code, _client, _invoice
    entity, project, supplier = _setup_with_chart(admin)
    _bill(admin, entity, supplier, project, _acc_by_code(entity, 'CEMENT'), 'WIDGET', 40, 30)
    _invoice(admin, entity, _client(admin, "Test house"), project, "INV-202", 15, 15)
    with browser.new_context(viewport={'width': width, 'height': 920}, service_workers='block') as ctx:
        screen = Screen(ctx, admin)
        screen.open_view('books')
        page = screen.page
        expect(page.locator('.bk-ring')).to_contain_text('11,800')
        expect(page.locator('.bk-bars button')).to_have_count(6)
        page.get_by_label('Expense period').select_option('12')
        expect(page.locator('.bk-bars button')).to_have_count(12)
        page.locator('.bk-bars button').first.click()
        expect(page.locator('.bk-readout')).to_contain_text('₹0')
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        page.locator('.bk-summary [data-sense-new="bills"]').click()
        expect(page.locator('[data-ml-table]')).to_contain_text('WIDGET')   # All bills is a full page now
        assert page.evaluate('document.documentElement.scrollWidth') <= width
        screen.open_view('books')
        page.get_by_role("button", name="Clients owe you").click()
        expect(page.locator('[data-sales-filter="unpaid"]')).to_have_attribute("aria-pressed", "true")
        expect(page.locator("[data-sales-table]")).to_contain_text("INV-202")
        assert not screen.errors


@pytest.mark.parametrize('width', [390, 1440])
def test_books_register_shortcuts_and_pdf_download(admin, browser, width):
    post_example_invoice(admin)
    with browser.new_context(viewport={'width': width, 'height': 844}, service_workers='block') as ctx:
        sc = Screen(ctx, admin)
        p = sc.page
        sc.open_view('books')
        menu = p.locator('#sectionTabs')
        if width == 390:
            p.get_by_role('button', name='Screens here').click()
            menu = p.locator('#subMenu')
        menu.locator('summary').filter(has_text='Sales').click()
        menu.get_by_role('button', name='Invoices', exact=True).click()
        expect(p.locator('[data-sales-action=invoices]')).to_have_attribute('aria-selected', 'true')
        p.locator('[data-dp-kind=invoice]').first.click()
        pdf = p.get_by_role('link', name='Download PDF', exact=True)
        expect(pdf).to_be_visible()
        p.locator('[data-dp-toggle]').click()
        expect(pdf).to_have_attribute('href', re.compile('payments=true'))
        with p.expect_download() as result:
            pdf.click()
        assert result.value.path().read_bytes().startswith(b'%PDF')
        assert p.locator('.dp-sheet').evaluate('el => el.scrollWidth <= el.clientWidth')
        assert not sc.errors


@pytest.mark.parametrize('width', [390, 1440])
def test_preview_template_before_saving(admin, browser, width):
    with browser.new_context(viewport={'width': width, 'height': 844}, service_workers='block') as ctx:
        sc = Screen(ctx, admin)
        p = sc.page
        sc.open_view('pdflook')
        p.locator('.pl-editor [name=display_name]').fill('Fictional Draft Studio')
        p.get_by_role('button', name='Templates', exact=True).click()
        expect(p.locator('#sectionTabs [data-pdf-section=templates]')).to_have_attribute('aria-current', 'page')
        p.locator('[name=design_sales_invoice]').select_option('b')
        p.locator('[name=style_sales_invoice]').select_option('compact')
        p.locator('[data-pl-preview=sales_invoice]').click()
        with p.expect_download() as result:
            p.get_by_role('link', name='Download sample').click()
        assert result.value.path().read_bytes().startswith(b'%PDF')
        assert admin.get('/api/settings/pdf-branding').json()['display_name'] != 'Fictional Draft Studio'
        p.get_by_role('button', name='Save look').click()
        expect(p.locator('[name=design_sales_invoice]')).to_have_value('b')
        assert p.evaluate('document.documentElement.scrollWidth') <= width
        saved = admin.get('/api/settings/pdf-branding').json()
        assert saved['display_name'] == 'Fictional Draft Studio'
        assert saved['styles']['sales_invoice'] == 'compact'
        assert not sc.errors


def test_approvals_decision_inbox_toasts_search_and_sheet(admin, browser):
    """The UI plan (UI_IMPROVEMENT_PLAN.md) in the real page, fictional data: Approvals orders and explains what waits, J opens the
    first request, a decision confirms and folds away and the next request opens; messages stack; search forgives shortened words;
    the phone sheet goes full height from its handle. No inline styles and no page errors throughout."""
    from .test_finance_expense import expense_data
    from .test_v098_universal_accounting import propose
    company = finance_setup(admin)
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Atrium', 'budget': '300000', 'stage': 'Execution', 'company_id': company}).json()['id']
    for i, (amount, note) in enumerate(((120_000, 'Fictional site tea'), (860_000, 'Fictional lighting fixtures'))):
        propose(admin, 'finance_expense', expense_data(admin, company, project_id=project, note=note, amount_paise=amount,
                                                      request_key=f'fictional-decision-inbox-{i}-abcdef'))
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('approvals')
        rows = page.locator('.di-row')
        expect(rows).to_have_count(2)
        expect(page.locator('.di-headline')).to_contain_text('2 need your decision')
        expect(rows.first).to_contain_text('Ready for you')
        expect(page.locator('.di-list')).to_contain_text('Fictional lighting fixtures')     # each row says what it is, not only "Expense"
        page.keyboard.press('j')
        expect(page.locator('.di-step-count')).to_have_text('Request 1 of 2')
        page.keyboard.press('j')
        expect(page.locator('.di-step-count')).to_have_text('Request 2 of 2')
        page.locator('[data-action="approve-save-change"]').click()
        page.locator('[data-flow="approve-now"]').click()                                   # the existing hold-then-save step stays
        expect(page.locator('.di-done')).to_contain_text('Saved')
        expect(page.locator('.di-headline')).to_contain_text('1 need')
        expect(page.locator('.di-step-count')).to_have_count(0)
        expect(page.locator('#ticketReview')).to_contain_text('Waiting for approval')     # the next waiting request opened by itself
        expect(page.locator('.di-done')).to_have_count(0)
        assert page.locator('#mainContent [style]:not([style=""])').count() == 0

        # Messages: three show and the rest wait behind; past five the oldest good-news message goes; an error stays in front until closed.
        page.evaluate("() => { notify('Fictional problem.', true); for (const n of [1, 2, 3, 4, 5, 6]) notify('Fictional note ' + n); }")
        expect(page.locator('#toasts .toast.error')).to_have_count(1)
        expect(page.locator('#toasts .toast:not(.is-leaving)')).to_have_count(5)
        expect(page.locator('#toasts .toast[data-behind="0"]')).to_have_class(re.compile(r'\berror\b'))   # an error is always in front
        expect(page.locator('#toasts .toast[data-behind="1"]')).to_contain_text('Fictional note 6')
        expect(page.locator('#toasts .toast[data-behind="hidden"]')).to_have_count(2)
        page.evaluate("() => notify('Fictional with a button.', false, null, {label: 'Review', run: () => { window.__reviewed = true; }})")
        page.locator('#toasts .toast.error').hover()                                       # pointing at the stack spreads it
        expect(page.locator('#toasts.is-open')).to_have_count(1)
        page.locator('#toasts .toast-action').click()
        assert page.evaluate('() => window.__reviewed === true')

        # Search: a shortened word finds the screen, and "new" actions are searchable.
        page.keyboard.press('Control+k')
        page.locator('#ovQuery').fill('bnk fed')
        expect(page.locator('#ovResults')).to_contain_text('Bank feed')
        page.locator('#ovQuery').fill('new tsk')
        expect(page.locator('#ovResults [data-ov="new"]')).to_have_count(1)
        page.keyboard.press('Escape')
        assert not screen.errors, sorted(screen.errors)

    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block', has_touch=True) as context:
        screen = Screen(context, admin)
        page = screen.page
        page.evaluate("() => ovOpen('search')")
        handle = page.locator('.ov-handle')
        expect(handle).to_have_attribute('aria-label', 'Make the panel full height')
        handle.click()
        expect(page.locator('.ov-sheet.is-full')).to_have_count(1)
        handle.click()
        expect(page.locator('.ov-sheet.is-full')).to_have_count(0)


def project_page(page, name, selector=None):
    """Open one page of a project the way a person does: the phone menu, or the group it sits in, then the page."""
    menu = page.locator('.ops-menu')
    menu.wait_for(state='attached')
    target = page.locator(selector or '[role=tab]').filter(has_text=re.compile('^' + re.escape(name)))
    if menu.locator('> summary').is_visible():
        if not menu.evaluate('el => el.open'):
            menu.locator('> summary').click()
    else:
        page.locator('.ops-group').filter(has=target).locator('.ops-group-name').click()
    page.locator('.ops-nav').locator(target).click()


@pytest.mark.parametrize('width', [390, 1366])
def test_project_operations_walkthrough(admin, browser, width):
    from tests.test_v017_work_rules_app import project_with_tasks, save
    p, _ = project_with_tasks(admin, 0, 'Fictional Elm House')
    save(admin, 'work_workflow_publish', dict(key='finish', name='Inspect finish', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin'], 'requires': ['comment']}]}))
    approved_form(admin, 'post', '/api/tasks', dict(project_id=p['id'], title='Inspect joinery',
        workflow_key='finish', workflow_version=1, room='Kitchen', trade='Joinery'))
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        expect(page.locator('.ops-grid')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        project_page(page, 'Rooms & trades')
        page.get_by_text('Kitchen · 0/1').click()
        page.locator('[data-ops-task]').first.click()
        page.locator('[data-ops-propose] [name=comment]').fill('Checked the finish')
        page.get_by_role('button', name='Verify', exact=True).click()
        expect(page.locator('[data-ops-propose] [role=status]')).to_contain_text('sent to Inbox')
        page.keyboard.press('Escape')
        expect(page.locator('.ops-nav [data-ops-automations]')).to_have_count(0)
        page.locator('.pp-top [data-ops-automations]').click()
        expect(page.locator('.ov-chip[data-ops-mode=runs]')).to_have_attribute('aria-pressed', 'true')
        expect(page.locator('#mainContent h3')).to_contain_text(p['name'])
        page.locator('[data-ov=widen]').click()
        expect(page.locator('#mainContent h3')).to_contain_text('All projects')
        expect(page.locator('#mainContent')).to_contain_text('It moves on after approval in Inbox')
        page.get_by_role('button', name='Project automation', exact=True).click()
        page.get_by_text('Create a project automation').click()
        form = page.locator('[data-ops-propose=work_template_publish]')
        form.locator('[name=name]').fill('Room design')
        form.locator('[name=key]').fill('room_design')
        form.locator('[name=steps]').fill('Design | Prepare drawing\nSite | Check layout')
        form.locator('[name=flow_1]').select_option('finish')
        form.locator('[name=wait_1]').check()
        form.get_by_role('button').click()
        expect(form.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [320, 1440])
def test_operations_task_creation_and_scope(admin, browser, width):
    from tests.test_v017_work_rules_app import project_with_tasks, save
    p, _ = project_with_tasks(admin, 0, 'Fictional Oak House')
    project_with_tasks(admin, 0, 'Fictional Maple Studio')
    save(admin, 'work_workflow_publish', dict(key='survey', name='Survey', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin'], 'requires': ['measurement']}]}))
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        page.locator('[data-pp=add-task]').click()
        dialog = page.locator('#entryDialog')
        dialog.get_by_label('Task title', exact=False).fill('Measure counter')
        for detail in ('Room and trade', 'Task automation'):
            dialog.get_by_role('button', name='Add detail').click()
            dialog.get_by_role('button', name=detail, exact=True).click()
        dialog.get_by_role('textbox', name='Room or area').fill('Kitchen')
        dialog.get_by_label('Trade', exact=True).fill('Carpentry')
        dialog.get_by_label('Task automation', exact=True).select_option('survey')
        expect(dialog.get_by_text('Needs a measurement', exact=False)).to_be_visible()
        dialog.get_by_role('button', name='Save task').click()
        expect(dialog).not_to_be_visible()
        expect(page.locator('.ops-grid')).to_contain_text('0 of 1 tasks')
        project_page(page, 'Drawings', '[data-ops-work=drawings]')
        page.get_by_role('button', name='New drawing').click()
        page.locator('#wmDrwProj').wait_for(state='attached')
        expect(page.locator('#wmDrwProj option:not([value="__quickadd__"])')).to_have_count(1)
        expect(page.locator('#wmDrwProj')).to_have_value(str(p['id']))
        assert not screen.errors, sorted(screen.errors)


def test_operations_place_drawing_pin(admin, browser, tmp_path, monkeypatch):
    from tests.test_intake_document_files import PNG, _up, save, propose
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'intake'))
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Kitchen'}).json()
    upload = _up(admin, 'kitchen.png', PNG).json()
    doc = save(admin, propose(admin, 'intake_file_accept', {
        'intake_id': upload['id'], 'name': 'kitchen.png', 'project_id': p['id']}))['id']
    person = admin.get('/api/work-mgmt/options').json()['people'][0]['id']
    drawing = write(admin, 'post', '/api/work-mgmt/drawings', dict(
        project_id=p['id'], drawing_no='A-01', title='Layout', send_for_revision=True,
        revision_assignee_id=person, document_id=doc)).json()['drawing']
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        project_page(page, 'Drawing pins')
        page.locator('[data-ops-new=drawing_pin]').click()
        dialog = page.locator('#entryDialog')
        dialog.get_by_label('Task title', exact=False).fill('Review counter height')
        dialog.get_by_label('Drawing revision').select_option(str(drawing['id']))
        # The drawing shows by itself once a revision is chosen; the numbers stay folded away for anyone who wants to type them.
        canvas = dialog.locator('canvas')
        expect(canvas).to_be_visible()
        expect(dialog.locator('#tp-tf-x')).not_to_be_visible()
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        x, y = int(box['x'] + box['width'] / 2), int(box['y'] + box['height'] / 2)
        page.mouse.click(x, y)
        for key, pos, size in [('x', x, 'width'), ('y', y, 'height')]:
            value = float(dialog.locator('#tp-tf-' + key).input_value())
            assert value == pytest.approx(100 * (pos - box[key]) / box[size], abs=0.01)
        dialog.get_by_role('button', name='Save drawing pin').click()
        expect(dialog).not_to_be_visible()
        page.get_by_text('Show image pin').click()
        expect(page.locator('#mainContent .ops-drawing canvas')).to_be_visible()
        page.get_by_role('button',name='Rotate 90°').click()
        page.get_by_role('button',name='Zoom 2×').click()
        page.get_by_role('button',name='Crop centre').click()
        expect(page.get_by_role('button',name='Full drawing')).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_site_work_on_a_phone_to_verified(admin, browser, tmp_path, monkeypatch):
    """The whole path on the real server: already on, mark a drawing for site use, report a snag on it with a marked photo, fix it, check it."""
    from .test_intake_document_files import _up, propose, save
    from .test_sitework import sheet_pdf
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'files' / 'intake'))
    install(admin, 'work')
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Site House'}).json()
    upload = _up(admin, 'ceiling.pdf', sheet_pdf()).json()
    doc = save(admin, propose(admin, 'intake_file_accept', {'intake_id': upload['id'], 'name': 'ceiling.pdf', 'project_id': p['id']}))['id']
    assert write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': p['id'], 'drawing_no': 'A-1', 'title': 'Ceiling', 'revision': 'R1',
                                                            'status': 'approved', 'document_id': doc}).status_code == 200
    site_id = add_user(admin, 'fictional.site.walk', 'site_engineer')
    assert write(admin, 'put', f"/api/projects/{p['id']}/members", {'user_ids': [site_id]}).status_code == 200
    from PIL import Image
    picture = tmp_path / 'gap.jpg'
    Image.new('RGB', (800, 600), (172, 124, 86)).save(picture)

    phone = dict(viewport={'width': 390, 'height': 844}, service_workers='block', reduced_motion='reduce')
    with browser.new_context(**phone) as context:
        screen = Screen(context, admin, timeout=20000)
        page = screen.page
        screen.open_view('sitework')
        page.locator('#swProject').select_option(str(p['id']))
        page.locator('.sw-tabs').get_by_role('button', name='Drawings').click()
        page.get_by_role('button', name='Mark for site use').click()
        page.locator('#actionDialogSubmit').click()
        expect(page.locator('.sv-card > .sw-chips')).to_contain_text('R1 in use on site')
        assert not screen.errors, sorted(screen.errors)

    person = client_for('fictional.site.walk')
    with browser.new_context(**phone) as context:
        screen = Screen(context, person, timeout=20000)
        page = screen.page
        screen.open_view('sitework')
        page.locator('.sw-tabs').get_by_role('button', name='Drawings').click()
        page.get_by_role('button', name='Open R1').click()
        expect(page.locator('.sv-page image').first).to_be_attached()
        page.get_by_role('button', name='Report a snag here').click()
        box = page.locator('.sv-page').bounding_box()
        page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.get_by_role('button', name='Use this place').click()
        page.locator('#swFile').set_input_files(str(picture))
        page.get_by_role('button', name='Draw on photo 1').click()
        area = page.locator('#mkPage').bounding_box()
        page.mouse.move(area['x'] + 60, area['y'] + 60)
        page.mouse.down()
        page.mouse.move(area['x'] + 200, area['y'] + 160, steps=5)
        page.mouse.up()
        page.get_by_role('button', name='Save marks').click()
        page.locator('#sw-title').fill('Fictional gap at the beam')
        page.get_by_role('button', name='Save snag').click()
        expect(page.locator('[data-sv-pin]')).to_have_count(1)
        page.get_by_role('button', name='Close the drawing').click()
        page.locator('.sw-tabs').get_by_role('button', name='Snags').click()
        page.locator('.sw-card', has_text='Fictional gap at the beam').click()
        expect(page.locator('#swSheet .mk-over')).to_have_count(1)
        page.get_by_role('button', name='Mark fixed').click()
        page.locator('#swFile').set_input_files(str(picture))
        expect(page.locator('#swSheet .sw-drop')).to_have_count(1)
        page.get_by_role('button', name='Save as fixed').click()
        expect(page.locator('#swSheet[open]')).to_have_count(0)
        assert not screen.errors, sorted(screen.errors)

    with browser.new_context(**phone) as context:
        screen = Screen(context, admin, timeout=20000)
        page = screen.page
        screen.open_view('sitework')
        page.locator('.sw-card', has_text='Fictional gap at the beam').click()
        page.get_by_role('button', name='Verify fix').click()
        expect(page.locator('#swSheet[open]')).to_have_count(0)
        page.locator('.sw-tabs').get_by_role('button', name='Snags').click()
        expect(page.get_by_role('button', name='Verified 1')).to_be_visible()
        assert page.locator('#mainContent [style]:not([style=""])').count() == 0
        assert not screen.errors, sorted(screen.errors)
    person.close()


def open_automations_from_settings(page):
    page.locator('#mainNav [data-section=settings]').click()
    settings = page.get_by_role('dialog', name='Settings', exact=True)
    settings.get_by_role('button', name='Automations', exact=True).click()
    expect(settings).to_have_count(0)
    expect(page.locator('#sectionTabs [data-view=automations][aria-current=page]')).to_have_count(1)


def test_operations_simulate_rework(admin, browser):
    with browser.new_context(viewport={'width': 1366, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        open_automations_from_settings(page)
        page.get_by_role('button', name='Use Site Issue Approval').click()
        page.get_by_role('button', name='Test this flow').click()
        page.get_by_text('Show simulated paths').click()
        expect(page.locator('.wf-ok-box')).to_contain_text('reopen issue')
        expect(page.locator('.wf-ok-box')).to_contain_text('close issue')
        assert not screen.errors, sorted(screen.errors)


def test_operations_owner_dashboard_settings(admin, browser):
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        # Design change (nine screen fixes): project rules and the dashboard layouts moved from All settings to Working time.
        screen.open_view('worktime')
        page.get_by_role('tab', name='Project rules').click()
        editor = page.locator('#opsLayoutEditor')
        editor.get_by_label('Dashboard role').select_option('site_engineer')
        expect(editor.get_by_text('Spent so far')).to_have_count(0)
        editor.get_by_role('button', name='Move Open tasks up').click()
        expect(editor.locator('[data-layout-key]').first).to_have_attribute('data-layout-key', 'tasks')
        editor.locator('[name=wide]').first.check()
        editor.get_by_text('Preview desktop and phone layouts').click()
        expect(editor.locator('.ops-phone .ops-wide')).to_have_text('Open tasks')
        editor.get_by_role('button', name='Propose dashboard layout').click()
        expect(editor.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1366])
def test_delivery_directory(admin, browser, width):
    from tests.test_v017_work_rules_app import project_with_tasks
    p, _ = project_with_tasks(admin, 1, 'Fictional Lime House')
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        project_page(page, 'Rooms & trades')
        page.get_by_text('Add a room or trade', exact=True).click()
        form = page.locator('[data-delivery=work_area]').first
        form.locator('[name=name]').fill('Pantry')
        form.get_by_role('button').click()
        expect(form.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


@pytest.mark.parametrize('width', [390, 1366])
def test_delivery_service_case(admin, browser, width):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Birch'}).json()
    w = approved_form(admin, 'post', '/api/tasks', dict(project_id=p['id'], title='Floor cover',
        task_type='warranty', type_fields=dict(product='Floor', begins='2020-01-01', expires='2021-01-01'))).json()
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        project_page(page, 'Warranties')
        page.locator('[data-coverage]').select_option('Active')
        expect(page.locator('[data-service]')).not_to_be_visible()
        page.locator('[data-coverage]').select_option('Expired')
        page.get_by_role('button', name='Log service case').click()
        dialog = page.locator('#entryDialog')
        expect(dialog.locator('#tp-tf-warranty_id')).to_have_value(str(w['id']))
        dialog.get_by_label('Task title', exact=False).fill('Inspect parquet')
        dialog.locator('#tp-tf-symptom').fill('Swollen timber')
        dialog.get_by_role('button', name='Save service case').click()
        expect(dialog).not_to_be_visible()
        expect(page.locator('[data-cover]')).to_contain_text('Inspect parquet')


def test_delivery_retry_only_selected_draft(admin, browser):
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        screen.open_view('projects')
        page.evaluate("""async () => {
            for (const label of ['First task', 'Second task']) {
                await outboxAdd({user:state.user.id, label, reason:'Offline', failed:true, method:'POST',
                    path:'/api/tasks', body:JSON.stringify({request_key:label})});
            }
            await outboxPaint();
        }""")
        received = []
        def accept(route):
            received.append(route.request.post_data_json)
            route.fulfill(json={'id': 8})
        page.route('**/api/tasks', accept)
        page.locator('[data-retry-draft]').first.click()
        expect(page.locator('[data-retry-draft]')).to_have_count(1)
        assert received == [{'request_key': 'First task'}]
        expect(page.locator('#outboxChip')).to_contain_text('Second task')


def test_delivery_apply_automation(admin, browser):
    from tests.test_v017_work_rules_app import project_with_tasks, save
    p, _ = project_with_tasks(admin, 0, 'Fictional Park')
    save(admin, 'work_workflow_publish', dict(key='survey', name='Survey', applies_to={'target': 'task'}, definition={
        'statuses': [dict(key='ready', label='Ready', start=True, **{'class': 'open'}),
                     dict(key='verified', label='Verified', **{'class': 'closed'})],
        'transitions': [{'from': 'ready', 'to': 'verified', 'name': 'verify', 'roles': ['admin']}]}))
    definition = dict(stages=[dict(key='design', name='Design')], tasks=[
        dict(key='check', stage='design', title='Inspect', workflow_key='survey', workflow_version=1,
             followup=dict(title='Review finish', days=2))])
    save(admin, 'work_template_publish', dict(name='Layout review', key='review', definition=definition))
    with browser.new_context(viewport={'width': 1366, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        open_automations_from_settings(page)
        page.locator('[data-ops-mode=projects]').click()
        page.get_by_text('Layout review v1', exact=False).first.click()
        expect(page.get_by_text('Review finish', exact=False).first).to_be_visible()
        form = page.locator('[data-ops-propose=work_apply_template]')
        form.locator('[name=project_id]').select_option(str(p['id']))
        form.locator('[data-owner=check]').select_option(index=1)
        form.locator('[name=start_date]').fill('2026-08-01')
        form.get_by_role('button', name='Propose plan').click()   # date fields now have a Today button too
        expect(form.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert not screen.errors, sorted(screen.errors)


def test_delivery_variation_paise(admin, browser):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Peach'}).json()
    approved_form(admin, 'post', '/api/tasks', dict(project_id=p['id'], title='Remove pelmet',
        task_type='scope_change', type_fields={'reason': 'Client request'}))
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        screen.open_view('projects')
        page.get_by_text(p['name'], exact=True).first.click()
        project_page(page, 'Scope changes')
        expect(page.get_by_text('Add its price', exact=True)).to_be_visible()        # open by itself while there is no price
        form = page.locator('[data-delivery=work_variation]')
        form.locator('[name=delta]').fill('-1.01')
        form.locator('[name=cost]').fill('0.29')
        with page.expect_request('**/api/work/propose') as request:
            form.get_by_role('button').click()
        body = request.value.post_data_json['data']
        assert (body['delta_paise'], body['cost_paise']) == (-101, 29)
        expect(form.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width',[390,1366])
def test_rules_project_screen(admin,browser,width):
    from tests.test_v017_work_rules_app import project_with_tasks,save
    p,_=project_with_tasks(admin,2,'Mulberry House')
    save(admin,'work_area',dict(project_id=p['id'],kind='room',name='Kitchen'))
    with browser.new_context(viewport={'width':width,'height':900},service_workers='block') as context:
        s=Screen(context,admin,timeout=10000)
        page=s.page
        s.open_view('projects')
        page.get_by_text(p['name'],exact=True).first.click()
        project_page(page, 'Rooms & trades')
        for name,kind in [('Set task weights','weights'),('Assign matching records','bulk'),('Create a rule','rule')]:
            if kind=='rule':
                project_page(page, 'Project rules')
            page.get_by_text(name,exact=True).click()
            form=page.locator(f'[data-delivery=work_{kind}]').first
            if kind=='weights':
                form.locator('input').first.fill('100')
            elif kind=='bulk':
                form.locator('[name=room_id]').select_option(index=1)
                form.locator('input').first.check()
            else:
                form.locator('[name=tasks]').first.check()
                form.locator('[name=title]').fill('Measure island')
            form.get_by_role('button').click()
            expect(form.locator('[role=status]')).to_contain_text('sent to Inbox')
        assert not s.errors,sorted(s.errors)


def test_rules_photo_queue(admin,browser):
    from tests.test_snag_photos import snag
    pid,rid=snag(admin,'Fictional Oak')
    with browser.new_context(viewport={'width':390,'height':844},service_workers='block') as context:
        s=Screen(context,admin,timeout=10000)
        page=s.page
        s.open_view('projects')
        page.get_by_text('Fictional Oak',exact=True).first.click()
        project_page(page, 'Site & Snags')
        path=f'**/api/snags/{rid}/photos'
        page.route(path,lambda route:route.abort('internetdisconnected'))
        with page.expect_file_chooser() as choice:
            page.get_by_role('button',name='Photo before').first.click()
        choice.value.set_files(dict(name='door.png',mimeType='image/png',buffer=CHAT_PHOTO))
        expect(page.locator('#outboxChip')).to_contain_text('1 waiting')
        page.unroute(path)
        page.get_by_role('button',name='Send now').click()
        expect(page.locator('#outboxChip')).not_to_be_visible()
        assert len(admin.get(f'/api/snags/{rid}/photos').json())==1
        assert page.evaluate('outboxAll()')==[]


def test_rules_personal_order(admin,browser):
    from tests.test_v017_work_rules_app import project_with_tasks
    p,_=project_with_tasks(admin,1,'Fictional Fern')
    for width in (1366,390):
        with browser.new_context(viewport={'width':width,'height':900},service_workers='block') as context:
            s=Screen(context,admin,timeout=12000)
            page=s.page
            s.open_view('projects')
            page.get_by_text(p['name'],exact=True).first.click()
            # The project also loads accounting and chat; wait for its final render.
            page.wait_for_function("() => state.view === 'project' && Boolean(state.pp.data) && !state.pp.load")
            if width==1366:
                page.get_by_text('My widget order',exact=True).click()
                inputs=page.locator('[data-widget-order] input')
                inputs.nth(0).fill('2')
                inputs.nth(1).fill('1')
                page.get_by_role('button',name='Save order').click()
            expect(page.locator('.ops-grid button').first).to_contain_text('Open tasks')
            assert not s.errors,sorted(s.errors)


def test_a_background_redraw_keeps_open_project_sections(admin, browser):
    """A refresh in the background must not close what a person has open, or lose what they typed there."""
    from tests.test_v017_work_rules_app import project_with_tasks
    p, _ = project_with_tasks(admin, 1, 'Fictional Rowan')
    with browser.new_context(viewport={'width': 390, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=12000)
        page = screen.page
        page.evaluate('(id) => openProject(id)', p['id'])
        menu = page.locator('.ops-menu')
        menu.locator('> summary').click()
        page.get_by_text('My widget order', exact=True).click()
        first = page.locator('[data-widget-order] input').first
        first.fill('2')
        page.evaluate('() => { render(); }')
        expect(menu).to_have_attribute('open', '')
        expect(first).to_be_visible()
        expect(first).to_have_value('2')
        expect(first).to_be_focused()
        project_page(page, 'Files & Portal')   # choosing a page still closes the menu
        expect(menu).not_to_have_attribute('open', '')
        assert not screen.errors, sorted(screen.errors)


def test_rules_offline_retention(admin,browser):
    with browser.new_context(viewport={'width':390,'height':844},service_workers='block') as context:
        s=Screen(context,admin,timeout=10000)
        page=s.page
        s.open_view('projects')
        assert page.evaluate("""async ()=>{
            const user=state.user.id;
            for(const expires of [Date.now()-1,Date.now()+60000])
                await outboxAdd({photo:true,user,expires,failed:true});
            await outboxAdd({user,failed:true,label:'Text'});
            const visible=await outboxFor(user);
            await clearOfflinePhotos(user);
            return [visible.length,(await outboxAll()).map(i=>i.label)];
        }""")==[2,['Text']]


@pytest.mark.parametrize('width', [390, 1366])
def test_automation_location(admin, browser, width):
    with browser.new_context(viewport={'width': width, 'height': 880}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=10000)
        page = screen.page
        expect(page.locator('#mainNav [data-ops-automations]')).to_have_count(0)
        if width < 960:
            page.locator('[data-shell-tab=me]').click()
            page.locator('[data-me-group=settings] > summary').click()
            page.locator('.me-link[data-view=automations]').click()
            expect(page.locator('[data-shell-tab=me]')).to_have_attribute('aria-current', 'page')
        else:
            open_automations_from_settings(page)
        expect(page.locator('[data-ops-mode=tasks]')).to_have_attribute('aria-pressed', 'true')
        for view, mode in [('projects', 'projects'), ('tasks', 'tasks')]:
            screen.open_view(view)
            page.locator('.headline [data-ops-automations]').click()
            expect(page.locator('#sectionTabs [aria-current=page]')).to_have_text('Automations')
            expect(page.locator(f'[data-ops-mode={mode}]')).to_have_attribute('aria-pressed', 'true')
            screen.ready()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [390, 1366])
def test_project_template_picker(admin, browser, width):
    from tests.test_new_project_plan import publish_plan
    finance_setup(admin)
    publish_plan(admin)
    with browser.new_context(viewport={'width': width, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin, timeout=8000)
        page = screen.page
        screen.open_view('projects')
        page.locator('#mainContent [data-action="project"]').click()
        form = page.locator('#entryForm')
        form.get_by_label('Project name').fill('Fictional kitchen')
        form.get_by_role('button', name='Add detail').click()
        form.get_by_role('button', name='Template', exact=True).click()
        picker = form.get_by_label('Project template', exact=True)
        picker.select_option('kitchen')
        preview = form.locator('#ppPlanPreview')
        expect(preview).to_contain_text('Choose a start date')
        picker.select_option('')
        expect(preview).to_be_empty()
        picker.select_option('kitchen')
        form.get_by_role('textbox', name='Start date').fill('2026-11-03')
        expect(preview).to_contain_text('1 stage · 2 tasks · 4 calendar days')
        preview.locator('summary').click()
        expect(preview).to_contain_text('After Measure kitchen')
        preview.locator('[data-plan-owner=measure]').select_option(index=1)
        form.get_by_role('textbox', name='Start date').fill('2026-11-05')
        expect(preview.locator('[data-plan-owner=measure]')).not_to_have_value('')
        assert form.evaluate('el => el.scrollWidth <= el.clientWidth + 1')
        with page.expect_response(lambda r: r.request.method == 'POST' and urlsplit(r.url).path == '/api/projects') as response:
            form.get_by_role('button', name='Send for approval').click()
        assert response.value.ok, response.value.text()
        ticket = admin.get(f'/api/tickets/{response.value.json()["ticket_id"]}').json()
        item = ticket['items'][0]
        assert item['after']['project_plan']['owners']['measure']
        assert '2026-11-08' in item['display_values']['project_plan']
        review = page.locator('#senseDrawerBody')
        expect(review).to_contain_text('Kitchen fitout v1')
        expect(review).to_contain_text('Draw layout')
        expect(review).not_to_contain_text('template_key')
        with page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/approve-and-save')) as approval:
            page.locator('#senseDrawer [data-sense-approve]').click()
        assert approval.value.ok, approval.value.text()
        page.reload()
        screen.open_view('projects')
        page.get_by_text('Fictional kitchen', exact=True).first.click()
        project_page(page, 'Tasks')
        expect(page.locator('.ops-body')).to_contain_text('Measure kitchen')
        expect(page.locator('.ops-body')).to_contain_text('Draw layout')
        assert not screen.errors, sorted(screen.errors)


def test_eight_screen_fixes_in_the_browser(admin, browser):
    """The screen-survey fixes in the real page, fictional data: AI reader opened from search loads; Approval rules finds
    kinds by name and counts unsaved changes; a Banking screen has one navigation index and no duplicate tabs; Working time sends one
    request for the whole form; dropdowns are as tall as text boxes. No inline styles and no page errors."""
    company = finance_setup(admin)
    assert company
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        page.keyboard.press('Control+k')
        page.keyboard.type('AI reader')
        page.keyboard.press('Enter')
        expect(page.locator('#aiStatus')).to_be_visible()                       # it used to stay on "Loading…" from search

        screen.open_view('approvalrules')
        expect(page.locator('.ar-row').first).to_be_visible()
        assert page.locator('.ar-row').count() > 50 and page.locator('.ar-group').count() >= 4
        page.locator('#arFilter').fill('leave')
        visible = page.locator('.ar-row:visible .ar-name')
        expect(visible.first).to_be_visible()
        assert all('leave' in t.lower() for t in visible.all_inner_texts()), visible.all_inner_texts()
        assert page.locator('#arFilter').evaluate('e => e === document.activeElement')   # typing never loses the box
        visible.first.locator('xpath=..').locator('.ar-role').first.click()
        expect(page.locator('.ar-save-count')).to_have_text('1 unsaved change')
        expect(page.locator('#arFilter')).to_have_value('leave')                        # the filter survives the repaint
        page.locator('[data-gk-click="discard"]').click()
        expect(page.locator('.ar-save-count')).to_have_text('No unsaved changes')

        screen.open_view('monthend')
        index = page.locator('#sectionTabs')
        expect(index.locator('[data-view="monthend"][aria-current="page"]')).to_be_visible()
        expect(index.locator('[aria-current="page"]')).to_have_count(1)
        expect(page.locator('#sectionSubTabs')).to_be_hidden()
        assert page.locator('#mainContent .sense-tabs[aria-label="Related screens"]').count() == 0
        expect(index.locator('[data-view="ledger"]')).to_have_text(re.compile(r'^Accounting and setup›$'))

        screen.open_view('worktime')
        form = page.locator('form[data-gk-submit="limits"]')
        expect(form).to_be_visible()
        form.locator('input[name="work_daily_capacity_minutes"]').fill('7.5')
        form.locator('.tw-day', has_text='Saturday').click()
        with page.expect_response(lambda r: r.url.endswith('/api/time/propose-settings')) as sent:
            form.locator('button[type="submit"]').click()
        assert sent.value.ok
        body = json.loads(sent.value.request.post_data)
        assert body == {'changes': [{'key': 'work_daily_capacity_minutes', 'value': 450},
                                    {'key': 'work_week_off', 'value': [5, 6]}]}, body

        screen.open_view('taxtools')
        expect(page.locator('select[name="firm_state"]')).to_be_visible()
        heights = page.evaluate("""() => [document.querySelector('input[name="taxable"]').getBoundingClientRect().height,
                                          document.querySelector('select[name="firm_state"]').getBoundingClientRect().height]""")
        assert abs(heights[0] - heights[1]) <= 2 and min(heights) >= 44, heights

        assert page.locator('#mainContent [style]:not([style=""])').count() == 0
        assert not errors, errors


def test_nine_more_fixes_in_the_browser(admin, browser):
    """The second survey's follow-ups in the real page, fictional data: a viewer's My work explains itself; the Me page is
    folded and its find box opens the matching group; AI settings has one name and no export button, which is on Data
    safety; Approvals asks the server for waiting requests; Tax and recurring opens on the calculator. No inline styles."""
    add_user(admin, 'fictional.nine.viewer', 'viewer')
    viewer = client_for('fictional.nine.viewer')
    try:
        with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
            screen = Screen(context, viewer)
            page = screen.page
            screen.open_view('mywork')
            expect(page.get_by_text('Your role has no assigned work')).to_be_visible()
            expect(page.get_by_role('button', name='Try again')).to_have_count(0)
            assert not screen.errors, sorted(screen.errors)
    finally:
        viewer.close()

    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('me')
        groups = page.locator('#mainContent .me-group')
        assert groups.count() >= 4
        assert page.evaluate('document.documentElement.scrollHeight') < 2000          # it was about 3,900px for an admin
        page.locator('#meFind').fill('document look')
        visible = page.locator('#mainContent .me-link:visible')
        expect(visible).to_have_count(1)
        expect(visible).to_have_text('Document look')
        page.locator('#meFind').fill('zzzz')
        expect(page.locator('#meFindNone')).to_be_visible()

        screen.open_view('settings')
        expect(page.locator('#breadcrumb')).to_have_text('AI settings')
        expect(page.locator('#mainContent h1')).to_have_text(re.compile('AI settings', re.I))
        expect(page.locator('#mainContent a[href="/api/export"]')).to_have_count(0)
        expect(page.get_by_text('How StudioOS is built')).to_have_count(0)
        expect(page.locator('#ppControlsForm')).to_have_count(0)                      # project rules are not AI
        screen.open_view('worktime')
        page.locator('[data-gk-click="section"][data-id="projects"]').click()
        expect(page.locator('#ppControlsForm input[name="budget_from_invoice_only"]')).to_be_visible()
        page.locator('[data-gk-click="section"][data-id="tasks"]').click()
        expect(page.locator('#tcPrefix')).to_be_visible()
        screen.open_view('safety')
        expect(page.locator('#mainContent a[href="/api/export"]')).to_have_text('Download records')

        with page.expect_request(lambda r: urlsplit(r.url).path == '/api/tickets' and 'waiting=true' in urlsplit(r.url).query) as asked:
            screen.open_view('approvals')
        assert 'limit=200' in urlsplit(asked.value.url).query

        screen.open_view('taxtools')
        expect(page.locator('#rpTaxCalcForm')).to_be_visible()
        expect(page.locator('#rpBudgetForm')).to_be_hidden()                          # folded until asked for
        page.locator('details.rp-fold > summary', has_text='Monthly account budget').click()
        expect(page.locator('#rpBudgetForm')).to_be_visible()

        screen.open_view('pdflook')
        expect(page.locator('[data-pl-panel="templates"]')).to_be_hidden()
        page.locator('[data-pl-section="templates"]').click()
        expect(page.locator('[data-pl-panel="templates"]')).to_be_visible()
        expect(page.locator('[name="design_sales_invoice"]')).to_be_visible()

        assert page.locator('#mainContent [style]:not([style=""])').count() == 0
        assert not screen.errors, sorted(screen.errors)


def test_more_ui_pieces_in_the_browser(admin, browser):
    """Figure tiles keep their real text while using rolling digits; a loading panel is placeholder rows; a long account list
    can be narrowed by typing and the form still reads the chosen account; a toast naming a change request has a Review button."""
    _, entity = books(admin)
    with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('reports')
        page.wait_for_timeout(800)                                              # let the screen finish its own redraws first
        # A panel that draws its own figures (a report tab) is picked up too: add a tile the way a report does, then change it.
        page.evaluate("""() => { const t = document.createElement('div'); t.className = 'v-tile'; t.id = 'probeTile';
            t.innerHTML = '<div class="v-tile-value">₹ 1,200.00</div><div class="v-tile-label">Probe</div>'; document.getElementById('mainContent').appendChild(t); }""")
        tile = page.locator('#probeTile .v-tile-value')
        expect(tile.locator('.ui-num')).to_have_count(1)
        assert tile.inner_text().strip() == '₹ 1,200.00'                       # the real text is still there, spaces and all
        page.evaluate("""() => { document.getElementById('probeTile').innerHTML = '<div class="v-tile-value">₹ 1,300.00</div><div class="v-tile-label">Probe</div>'; }""")   # a panel redraws its tiles
        expect(tile.locator('.ui-num')).to_have_count(1)
        assert tile.inner_text().strip() == '₹ 1,300.00'
        assert page.locator('#mainContent [style]:not([style=""])').count() == 0

        screen.open_view('taxtools')
        page.locator('details.rp-fold > summary', has_text='Monthly account budget').click()
        account = page.locator('#rpBudgetForm select[name="account_id"]')
        expect(account.locator('option:not([value=""])').first).to_be_attached()
        total = account.locator('option:not([value=""])').count()
        if total >= 12:
            finder = page.locator('#rpBudgetForm').locator('xpath=..').locator('input.ui-find')
            expect(finder).to_be_visible()
            finder.fill('cash')
            narrowed = account.locator('option:not([value=""])').count()
            assert 0 < narrowed < total
        # A long dropdown marked data-find gets a box that narrows it; the chosen option stays and the field keeps its own name.
        page.evaluate("""() => { const box = document.createElement('div'); box.id = 'findBox';
            box.innerHTML = '<label class="g-field"><span>Pick one</span><select name="pick" class="form-input" data-find>' +
              Array.from({length: 20}, (_, i) => `<option value="${i}">${['Cash in hand', 'Bank', 'Rent', 'Travel', 'Salary'][i % 5]} ${i}</option>`).join('') + '</select></label>';
            document.getElementById('mainContent').appendChild(box); }""")
        finder = page.locator('#findBox input.ui-find')
        expect(finder).to_be_visible()
        page.locator('#findBox select').select_option('2')
        finder.fill('cash')
        expect(page.locator('#findBox select option')).to_have_count(5)                # 4 cash lines, plus the chosen one (Rent 2)
        assert page.locator('#findBox select').input_value() == '2'
        assert page.get_by_label('Pick one').count() == 1                             # the box did not take the field's label
        finder.fill('')
        expect(page.locator('#findBox select option')).to_have_count(20)
        page.evaluate("notify('Change request #7 opened. Approve it to continue.')")
        expect(page.locator('#toasts .toast-action', has_text='Review')).to_be_visible()
        assert not screen.errors, sorted(screen.errors)


def test_decision_cards_and_phone_sheets_in_the_browser(admin, browser):
    """On a phone the side panel is a bottom sheet: it opens with a handle, a tap on the handle makes it full height and another
    tap makes it smaller. Timesheets show one decision card at a time."""
    with browser.new_context(viewport={'width': 390, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        page.wait_for_timeout(500)
        page.evaluate("() => openSenseDrawer('Sheet check', 'Fictional', '<p>Body</p>', '', 'task')")
        drawer = page.locator('#senseDrawer')
        expect(drawer).to_have_class(re.compile(r'\bopen\b'))
        handle = page.locator('#senseDrawerHandle')
        expect(handle).to_be_visible()
        box = drawer.bounding_box()
        assert box['x'] == 0 and box['width'] >= 389 and box['y'] > 100        # a sheet from the bottom, not the full page
        handle.click()
        expect(drawer).to_have_class(re.compile(r'is-full'))
        assert handle.get_attribute('aria-label') == 'Make the panel smaller'
        handle.click()
        assert 'is-full' not in (drawer.get_attribute('class') or '')
        assert not screen.errors, sorted(screen.errors)
    with browser.new_context(viewport={'width': 1280, 'height': 800}, service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        page.evaluate("() => openSenseDrawer('Sheet check', 'Fictional', '<p>Body</p>', '', 'task')")
        expect(page.locator('#senseDrawerHandle')).to_be_hidden()               # desktop keeps the side panel
        assert not screen.errors, sorted(screen.errors)


# Fixtures and scripted model for the versioned expense edit recovery regression.
from .test_chat_v2_pilot_flows import (one_company, world, model, drafts, _lake_house, _call, _expense_args,
                                       _text, _ask, _login, _counts, _drafts_for)  # noqa: F401

@pytest.mark.parametrize('width',[360,390])
@pytest.mark.parametrize('case',['accepted','unsaved','concurrent'])
def test_versioned_chat_draft_recovers_interrupted_edit(admin, one_company, model, drafts, browser, width, case, monkeypatch):
    monkeypatch.setenv("STUDIOOS_CHAT_V2", "true")
    replies,_=model
    project_id,_=_lake_house()
    site=_login('site.dw')
    try:
        replies.append(_call('draft_action',_expense_args(project_id),'a1'))
        replies.append(_text('Your expense is ready for you to check and approve.'))
        out=_ask(site,'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
        sid=out['session_id']
        assert _drafts_for(sid)[0][1]==1
        before=_counts()
        with browser.new_context(viewport={'width':width,'height':844},has_touch=True,is_mobile=True,service_workers='block',reduced_motion='reduce') as ctx:
            screen=Screen(ctx,site,timeout=20000,wait_until='domcontentloaded')
            page=screen.page
            screen.open_view("assistant")
            page.evaluate('id=>openSession(id)',sid)
            card=page.locator('.cx-card')
            expect(card).to_contain_text('2,500')

            card.locator('[data-action="cx-open-form"]').tap()
            dialog=page.get_by_role('dialog')
            amount=dialog.get_by_label('Amount',exact=True)
            expect(amount).to_be_visible()

            amount.fill('2700')
            hits, edits, failed_checks = [], [], []
            expect(dialog.get_by_role('button', name='Check latest draft')).to_be_hidden()
            def interrupt(route):
                req=route.request
                path = urlsplit(req.url).path
                if case == 'accepted' and hits and not failed_checks and req.method == 'GET' and path.endswith('/history/' + sid):
                    failed_checks.append(path)
                    return route.fulfill(status=503, json={'detail': 'Fictional check interrupted'})
                if req.method != 'POST' or not path.endswith('/edit'):
                    return route.fallback()
                edits.append(req.post_data_json)
                if hits:
                    return route.fallback()
                if case == 'accepted':
                    res=write(site,'post',urlsplit(req.url).path,req.post_data_json)
                    assert res.status_code==200,res.text
                    hits.append(res.json())
                elif case == 'concurrent':
                    res=write(site,'post',urlsplit(req.url).path,{'expected_version':1,'changes':{'amount_paise':280000}})
                    assert res.status_code==200,res.text
                    hits.append(res.json())
                else:
                    hits.append(None)
                route.fulfill(status=504,json={'detail':'Fictional connection interrupted'})
            page.route('**/*',interrupt)
            dialog.get_by_role('button',name='OK').tap()
            expect(dialog.get_by_role('alert')).to_be_visible()
            assert len(hits)==1
            assert _drafts_for(sid)[0][1]==(1 if case=='unsaved' else 2)
            expect(amount).to_have_value('2700')
            check=dialog.get_by_role('button',name='Check latest draft')
            expect(check).to_be_visible()
            expect(dialog.get_by_role('button',name='OK')).to_be_disabled()
            check.tap()
            if case == 'accepted':
                expect(dialog.get_by_role('alert')).to_contain_text('Could not check')
                expect(amount).to_have_value('2700')
                expect(dialog.get_by_role('button', name='OK')).to_be_disabled()
                check.tap()
            if case=='unsaved':
                expect(dialog.get_by_role('alert')).to_contain_text('did not change')
                expect(dialog.get_by_role('button',name='OK')).to_be_enabled()
                dialog.get_by_role('button',name='OK').tap()
                expect(dialog).to_have_count(0)
                expect(card).to_contain_text('2,700')
            else:
                expect(dialog.get_by_role('button',name='OK')).to_be_disabled()
                expect(amount).to_have_value('2700')
                expect(dialog.get_by_role('alert')).to_contain_text('on the latest draft' if case=='accepted' else 'changed elsewhere')
                dialog.get_by_role('button',name='Close and review').tap()
                expect(card).to_contain_text('2,700' if case=='accepted' else '2,800')
            assert _drafts_for(sid)[0][1] == 2
            assert len(edits) == (2 if case == 'unsaved' else 1)
            assert all(edit['expected_version'] == 1 for edit in edits)
            assert _counts() == before
    finally:
        site.close()


@pytest.mark.parametrize('width,overall',[(360,'ok'),(390,'fail')])
def test_m27_recovery_guidance(admin,browser,width,overall):
    class SafetyScreen(Screen):
        def relay(self,route):
            if urlsplit(route.request.url).path=='/api/system/data-safety':
                status={'overall':overall,'environment':'test','updated_at':'2026-12-22T00:00:00Z',
                        'checks':[{'title':'Backup snapshot','level':'ok','detail':'Fictional snapshot from yesterday'}, {'title':'Restore test','level':overall,'detail':'Fictional restore check '+('passed' if overall=='ok' else 'failed')}]}
                return route.fulfill(status=200,json=status)
            return super().relay(route)
    with browser.new_context(viewport={'width':width,'height':844},is_mobile=True,has_touch=True,service_workers='block') as context:
        screen=SafetyScreen(context,admin,timeout=20000,wait_until='domcontentloaded')
        page=screen.page
        screen.open_view('safety')
        expect(page.get_by_role('heading',name='Data safety')).to_be_visible()
        expect(page.get_by_text('All good' if overall=='ok' else 'Action needed',exact=True)).to_be_visible()
        expect(page.get_by_text('Fictional restore check '+('passed' if overall=='ok' else 'failed'))).to_be_visible()
        guidance=page.locator('.steps').inner_text()
        assert 'Nothing is lost' not in guidance and 'can always be restored' not in guidance and 'nothing is deleted' not in guidance
        assert 'Changes made since that snapshot may be missing.' in guidance
        assert 'Check the last successful backup and restore status' in guidance
        assert 'verify that a separate copy of the current data is available' in guidance
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')


@pytest.mark.parametrize('width', [360, 390])
@pytest.mark.parametrize('case', ['not_saved', 'saved', 'changed'])
def test_manual_time_retry_reuses_the_original_save(admin, browser, width, case):
    """One manual submission is not two time entries after a lost acknowledgement."""
    add_user(admin, 'fictional.m69.architect', 'architect')
    name = 'Fictional site preparation'
    day = recent_working_day()
    path = '/api/time/propose'
    with client_for('fictional.m69.architect') as architect, browser.new_context(
            viewport={'width': width, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block') as context:
        screen = Screen(context, architect, timeout=20000, wait_until='domcontentloaded')
        page = screen.page
        screen.open_view('mytime')
        # The leave calendar belongs to a hidden section, so no "Loading" shows for it; its redraw would drop what is being typed.
        page.wait_for_function('() => Object.values(state.gk.data).every(entry => entry.value !== undefined)')
        form = page.locator('form[data-time-entry]')

        def fill(hours='1.5'):
            form.locator('[name=activity]').fill(name)
            form.locator('[name=work_date]').fill(day)
            form.locator('[name=hours]').fill(hours)

        def entries():
            return [e for e in architect.get('/api/time/entries').json() if e['activity'] == name]

        calls = []
        first = []
        def lose_response(route):
            if route.request.method != 'POST':
                return route.fallback()
            payload = route.request.post_data_json
            calls.append(payload)
            if case != 'not_saved':
                response = write(architect, 'post', path, payload)
                assert response.status_code == 200, response.text
                assert response.json()['direct_saved']
                first.append(response.json()['ticket_id'])
            route.fulfill(status=504, content_type='application/json', body='{}')

        fill()
        page.route('**' + path, lose_response)
        form.get_by_role('button', name='Save time entry').tap()
        expect(form.get_by_role('alert')).to_contain_text('may already be saved')
        assert len(calls) == 1 and calls[0]['request_key']
        assert len(entries()) == int(case != 'not_saved')
        expect(form.locator('[name=hours]')).to_have_value('1.5')
        expect(form.locator('[name=activity]')).to_have_value(name)
        page.unroute('**' + path, lose_response)
        if case == 'changed':
            form.locator('[name=hours]').fill('2')
        with page.expect_response(lambda r: r.url.endswith(path) and r.request.method == 'POST') as second:
            form.get_by_role('button', name='Save time entry').tap()
        assert second.value.request.post_data_json['request_key'] == calls[0]['request_key']
        if case == 'changed':
            assert second.value.status == 409
            assert [e['minutes'] for e in entries()] == [90]
            expect(form.get_by_role('alert')).to_contain_text('already sent with different details')
            expect(form.locator('[name=hours]')).to_have_value('2')
            form.get_by_role('button', name='Start new entry with these details').tap()
            expect(form.locator('[name=hours]')).to_have_value('2')
            assert len(entries()) == 1
        else:
            assert second.value.ok and second.value.json()['direct_saved']
            if first:
                assert second.value.json()['ticket_id'] == first[0]
            assert [e['minutes'] for e in entries()] == [90]
            expect(form.locator('[name=hours]')).to_have_value('')
            fill()
        # Deliberate new intent is a separate entry, even with identical values.
        with page.expect_response(lambda r: r.url.endswith(path) and r.request.method == 'POST') as third:
            form.get_by_role('button', name='Save time entry').tap()
        assert third.value.ok and third.value.json()['direct_saved']
        assert third.value.request.post_data_json['request_key'] != calls[0]['request_key']
        assert sorted(e['minutes'] for e in entries()) == ([90, 120] if case == 'changed' else [90, 90])


def test_menus_on_a_computer(admin, browser):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Courtyard'})
    with browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block', reduced_motion='reduce') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('home')
        sidebar, panel = page.locator('#sidebar'), page.locator('#sectionTabs')
        page.locator('#mainNav [data-section="projects"]').click()
        expect(sidebar).to_have_class(re.compile('auto-rail'))
        expect(panel.locator('[data-view="documents"]')).to_be_visible()
        assert sidebar.evaluate('el => el.offsetWidth') == 64
        page.mouse.move(900, 500)
        page.mouse.move(30, 500)
        expect(sidebar).to_have_class(re.compile('peek'))
        page.mouse.move(900, 500)
        expect(sidebar).not_to_have_class(re.compile('peek'))
        page.get_by_role('button', name='Pin Projects', exact=True).click()
        expect(page.get_by_role('button', name='Unpin Projects', exact=True)).to_have_attribute('aria-pressed', 'true')
        page.get_by_role('button', name='Close this panel').click()
        expect(sidebar).not_to_have_class(re.compile('auto-rail'))
        expect(page.locator('#shellPins [data-view="projects"]')).to_be_visible()
        expect(panel.locator('[data-view="documents"]')).to_be_visible()             # the screens are now along the top
        assert not screen.errors, sorted(screen.errors)


def test_menus_on_a_phone(admin, browser):
    finance_setup(admin)
    with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block', reduced_motion='reduce') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('projects')
        expect(page.locator('#tabBar .tab-label')).to_have_text(['Home', 'Money', 'Ask Sensy', 'Projects', 'More'])
        expect(page.locator('#sectionTabs')).to_be_hidden()
        page.get_by_role('button', name='Screens here').click()
        pop = page.locator('#subMenu')
        expect(pop.locator('[data-view="books"]')).to_have_count(0)                   # only the area you are in
        pop.locator('[data-view="documents"]').click()
        expect(pop).to_be_hidden()
        assert page.evaluate('state.view') == 'documents'
        page.locator('[data-shell-tab="books"]').click()
        expect(page.locator('#sectionTabs')).to_be_hidden()
        page.get_by_role('button', name='Screens here').click()
        pop.locator('summary').filter(has_text='Purchases').click()
        expect(pop.locator('details[open]')).to_have_count(1)
        pop.locator('[data-view="bills"]').click()
        assert page.evaluate('state.view') == 'bills'
        page.get_by_role('button', name='Pin All bills', exact=True).click()
        expect(page.locator('#shellPins [data-view="bills"]')).to_have_count(1)
        page.locator('[data-shell-tab="me"]').click()
        follow = page.locator('#mainContent [data-theme-set="device"]')
        page.locator('#mainContent [data-theme-set="dark"]').click()
        follow.click()
        expect(follow).to_have_attribute('aria-pressed', 'true')
        assert page.evaluate("localStorage.getItem('studioos-theme')") is None
        page.locator('[data-shell-tab="books"]').click()
        page.get_by_role('button', name='Screens here').click()
        page.keyboard.press('Escape')
        expect(pop).to_be_hidden()
        assert page.evaluate('document.documentElement.scrollWidth') <= 390
        assert not screen.errors, sorted(screen.errors)


def test_long_references_and_large_sales_amounts_stay_readable_on_a_phone(admin, browser):
    """M28/M29/M37: nothing with a long invoice number or a large figure runs off a phone or is cut short."""
    from .test_m2_bill_form import _setup_company_and_vendor
    from .test_m3_invoices import _setup_sales_accounts

    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    number = 'FICT-' + 'LONGREFERENCE' * 5 + '-000123'
    draft = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity, 'client_id': accounts['client_id'], 'project_id': project,
        'invoice_number': number, 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': accounts['ar_id'], 'cgst_account_id': accounts['cgst_id'], 'sgst_account_id': accounts['sgst_id'],
        'rounding_account_id': accounts['rnd_id'],
        'lines': [{'income_account_id': accounts['rev_id'], 'description': 'Fictional design', 'quantity': 1,
                   'rate_paise': 987_654_321_000, 'tax_rate_bps': 1800}],
    })
    assert draft.status_code == 200, draft.text
    saved = write(admin, 'post', f"/api/tickets/{draft.json()['ticket_id']}/approve-and-save",
                  {'confirmed': ['duplicate', 'amount'], 'note': 'Fictional owner review'})
    assert saved.status_code == 200, saved.text
    fits = '''(width) => {
        const out = [];
        for (const el of document.querySelectorAll('#mainContent .v-tile-value, #mainContent .sales-register tbody :is(th, td)')) {
            const box = el.getBoundingClientRect();
            if (!box.width) continue;
            if (box.left < -1 || box.right > width + 1 || el.scrollWidth > el.clientWidth + 1) out.push(el.textContent.trim().slice(0, 60));
        }
        if (document.documentElement.scrollWidth > width) out.push('page scrolls sideways');
        return out;
    }'''
    for width in (360, 390):   # one fixture, both widths: the browser job has little time to spare
        with browser.new_context(viewport={'width': width, 'height': 844}, service_workers='block') as context:
            screen = Screen(context, admin)
            screen.open_view('sales')
            page = screen.page
            page.get_by_role('tab', name=re.compile(r'^Invoices')).click()
            expect(page.locator('#mainContent .sales-register tbody').get_by_text(number).first).to_be_visible()
            assert page.evaluate(fits, width) == []
            assert not screen.errors, sorted(screen.errors)


def test_a_change_with_a_list_is_edited_in_ordinary_boxes(admin, browser):
    """A task template's checklist used to be edited as raw code."""
    made = write(admin, 'post', '/api/tasks/templates', {'name': 'Fictional skirting check', 'title': 'Check the skirting',
                                                          'checklist': ['Level', 'Joints', 'Polish']})
    assert made.status_code == 200, made.text
    ticket = made.json()['ticket_id']
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('tickets')
        page.locator(f'[data-action="open-ticket"][data-id="{ticket}"]').first.click()
        page.get_by_role('button', name='Edit change', exact=True).click()
        box = page.locator('#entryDialog')
        expect(box.get_by_label('Value').first).to_have_value('Level')
        assert box.locator('textarea').count() == 0      # no raw code anywhere
        box.get_by_label('Value').nth(1).fill('Mitred joints')
        box.get_by_role('group', name='Checklist 3').get_by_label('Remove this one').check()
        box.get_by_role('button', name='Save changes').click()
        expect(box).to_be_hidden()
        assert not screen.errors, sorted(screen.errors)
    after = admin.get(f'/api/tickets/{ticket}').json()['items'][0]['after']
    assert after['checklist'] == ['Level', 'Mitred joints'] and after['title'] == 'Check the skirting'


def test_a_proposed_design_is_edited_in_ordinary_boxes(admin, browser):
    """The design of a new kind of record used to be edited as raw code."""
    parked = write(admin, 'post', '/api/new-types/intake',
                   {'text': 'Record fictional client site-visit feedback: date, who attended, rating out of 5, comments'})
    assert parked.status_code == 200, parked.text
    holding = parked.json()['holding_item']
    before = holding['proposal']
    with browser.new_context(service_workers='block') as context:
        screen = Screen(context, admin)
        page = screen.page
        screen.open_view('newtypes')
        page.locator(f'[data-action="open-new-type"][data-id="{holding["id"]}"]').click()
        page.get_by_role('button', name='Edit design', exact=True).click()
        box = page.locator('#entryDialog')
        rating = box.get_by_role('group', name='Field: Rating')
        rating.get_by_label('Description').fill('Fictional score from the client')
        rating.get_by_label('Largest allowed').fill('10')
        box.get_by_role('group', name='Field: Comments').get_by_label('Remove this one').check()
        box.get_by_role('button', name='Save changes').click()
        expect(box).to_be_hidden()
        assert not screen.errors, sorted(screen.errors)
    after = admin.get(f'/api/new-types/{holding["id"]}').json()['proposal']
    fields = {f['name']: f for f in after['fields']}
    assert fields['rating']['description'] == 'Fictional score from the client' and fields['rating']['max'] == 10
    assert 'comments' not in fields and set(fields) == {f['name'] for f in before['fields']} - {'comments'}
    assert [row['field'] for row in after['dictionary']] == [f['name'] for f in after['fields']]


def test_people_team_flow(admin, browser):
    from .test_people_phase1 import staff
    employee, uid = staff(admin, 'fictional.lead', 'architect', department='Design')
    try:
        with browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block') as context:
            screen = Screen(context, admin, timeout=12000)
            page = screen.page
            screen.open_view('people')
            page.get_by_role('tab', name='Teams', exact=True).click()
            page.locator('[data-gk-click="toggleTeam"]').click()
            form = page.locator('[data-gk-submit="createTeam"]')
            form.locator('[name=name]').fill('Fictional Workshop')
            form.locator('[name=lead_id]').select_option(str(uid))
            form.locator('button[type=submit]').click()
            page.get_by_role('button', name='Draft team', exact=True).click()
            expect(page.locator('#senseDrawer')).to_contain_text('Fictional.Lead')
            page.locator('#senseDrawer [data-sense-approve]').click()
            expect(page.locator('.pe-grid')).to_contain_text('Fictional Workshop')
            page.locator('[data-team^="team:"]').first.click()
            expect(page.locator('#peRows')).to_contain_text('Fictional.Lead')
            page.locator('#peRows [data-gk-click=openPerson]').first.click()
            expect(page.locator('[name=peProfile]')).to_have_value(str(uid))
            assert not screen.errors
        with browser.new_context(viewport={'width': 390, 'height': 844}, service_workers='block') as context:
            screen = Screen(context, employee, timeout=12000)
            screen.open_view('people')
            expect(screen.page.locator('#mainContent h1')).to_contain_text('Fictional.Lead')
            expect(screen.page.locator('[name=peProfile], #peSearch, .pe-grid')).to_have_count(0)
            assert not screen.errors
    finally:
        employee.close()
