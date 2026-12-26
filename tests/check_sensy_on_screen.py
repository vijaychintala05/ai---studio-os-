"""Browser check: Ask Sensy next to an open invoice, contact and report, and picking an invoice with @. Fictional data only."""
from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest

from tests.check_screens_smoke import Screen, _chat_turns_run_in_the_request, browser, expect  # noqa: F401
from tests.test_sensy_on_screen import books  # noqa: F401


def _send(page, text):
    page.locator('#chatInput').first.fill(text)
    with page.expect_request(lambda r: urlsplit(r.url).path in ('/api/chat', '/api/ai/turns') and r.method == 'POST') as sent:
        page.locator('#chatSend').first.click()
    body = json.loads(sent.value.post_data)
    return body.get('request', body)


@pytest.mark.parametrize('width', [390, 1440])
def test_sensy_knows_what_is_open(admin, books, browser, width):  # noqa: F811
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844}) as context:
        screen = Screen(context, admin)
        page = screen.page
        chip = page.locator('#cxScreen').first       # a closed side panel keeps its last content, after the main one

        page.evaluate("id => dpOpen({dataset: {dpKind: 'invoice', dpId: id, dpTitle: 'INV-FIC-7'}, focus() {}})", books['invoice'])
        page.evaluate("switchView('sales')")
        page.locator('#dpSheet').get_by_role('button', name='Ask Sensy').click()
        expect(page.locator('#dpSheet')).to_have_count(0)
        expect(chip).to_contain_text('INV-FIC-7')
        expect(page.locator('#chatInput')).to_be_focused()
        assert page.locator('.cx-composer').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
        assert _send(page, 'How much is owed on this?')['on_screen'] == {'kind': 'invoice', 'id': books['invoice']}
        expect(page.locator('.cx-msg.ai:visible [data-action="cx-copy"], .cx-msg.ai:visible button[aria-label="Copy reply"]')).to_have_count(1)
        page.locator('[data-sense-full-chat]').click()                 # it goes along to the full chat
        expect(page.locator('#cx.cx-workspace #cxScreen')).to_contain_text('INV-FIC-7')
        page.locator('#mainContent').get_by_role('button', name='Do not use').click()
        expect(chip).to_be_hidden()
        assert 'on_screen' not in _send(page, 'And in general?')
        expect(page.locator('.cx-msg.ai:visible [data-action="cx-copy"], .cx-msg.ai:visible button[aria-label="Copy reply"]')).to_have_count(2)

        page.locator('#chatInput').first.fill('Check @invoice fic')
        page.get_by_role('option', name='INV-FIC-7').click()
        assert _send(page, page.locator('#chatInput').first.input_value() + 'please')['mentions'] == [{'kind': 'invoice', 'id': books['invoice']}]
        expect(page.locator('.cx-msg.ai:visible [data-action="cx-copy"], .cx-msg.ai:visible button[aria-label="Copy reply"]')).to_have_count(3)

        page.evaluate('id => openParty(id)', books['client_id'])
        expect(page.get_by_role('heading', name=books['client']).first).to_be_visible()
        page.evaluate('senseOpenAskDrawer()')
        expect(chip).to_contain_text(books['client'])
        page.evaluate('closeSenseDrawer()')
        page.evaluate("switchView('reports')")
        expect(page.locator('#rpReportBody')).to_be_visible()
        page.evaluate('senseOpenAskDrawer()')
        expect(chip).to_contain_text('Profit & Loss')
        page.evaluate("state.rp.tab = 'ar'; rpFetchReport()")           # the docked chat follows the page
        expect(chip).to_contain_text('Clients owe')
        assert _send(page, 'Who owes the most?')['on_screen']['report'] == 'ar-ageing'
        page.evaluate("closeSenseDrawer(); switchView('tasks'); senseOpenAskDrawer()")
        expect(chip).to_be_hidden()
        assert not screen.errors, screen.errors
