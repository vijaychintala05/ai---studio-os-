"""Exercise the notice bell at phone widths while optional settings are stalled."""
import pytest
from playwright.sync_api import expect

from .check_screens_smoke import ORIGIN, Screen


MOCK_NOTIFICATIONS = r"""
(() => {
  const originalFetch = window.fetch.bind(window);
  const read = new Set();
  const held = [];
  const writes = [];
  window.__notifyWrites = writes;
  window.__notifyHeldCount = () => held.length;
  window.__releaseNotifySettings = () => {
    window.__notifySettingsReady = true;
    for (const resolve of held.splice(0)) resolve();
  };
  const response = value => Promise.resolve(new Response(JSON.stringify(value), {
    status: 200, headers: {'Content-Type': 'application/json'},
  }));
  const fixture = [
    {id: 'fictional-1', title: 'Site access needs review', body: 'Check the west entrance.', urgency: 'urgent'},
    {id: 'fictional-2', title: 'Delivery window changed', body: 'The acoustic panels arrive at 14:00.', urgency: 'normal'},
  ];
  window.fetch = (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = init.method || 'GET';
    if (url.pathname === '/api/notifications/mine') {
      return response({unread: fixture.length - read.size, items: fixture.map(item => ({...item, read: read.has(item.id)}))});
    }
    const readMatch = url.pathname.match(/^\/api\/notifications\/([^/]+)\/read$/);
    if (readMatch && method === 'POST') { read.add(readMatch[1]); return response({}); }
    if (url.pathname === '/api/notifications/push/status') return response({configured: true, subscribed: false, public_key: 'AQ'});
    if (url.pathname === '/api/notifications/email' && method === 'PUT') {
      writes.push(JSON.parse(init.body)); return response({});
    }
    if (url.pathname === '/api/notifications/email') {
      if (window.__notifySettingsReady) return response({configured: true, has_email: true, mode: 'urgent', modes: [{id: 'urgent', label: 'Urgent only'}, {id: 'all', label: 'All notices'}]});
    } else if (url.pathname === '/api/notifications/calendar') {
      if (window.__notifySettingsReady) return response({on: false});
    } else if (url.pathname === '/api/notifications/quiet-hours') {
      if (window.__notifySettingsReady) return response({quiet_start: 22, quiet_end: 7});
    } else {
      return originalFetch(input, init);
    }
    return new Promise(resolve => held.push(() => resolve(response(
      url.pathname.endsWith('/email')
        ? {configured: true, has_email: true, mode: 'urgent', modes: [{id: 'urgent', label: 'Urgent only'}, {id: 'all', label: 'All notices'}]}
        : url.pathname.endsWith('/calendar') ? {on: false} : {quiet_start: 22, quiet_end: 7},
    ))));
  };
})();
"""


@pytest.mark.parametrize('width', [360, 390])
def test_notice_rows_and_read_actions_do_not_wait_for_optional_settings(admin, browser, width):
    with browser.new_context(
        viewport={'width': width, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block',
    ) as context:
        context.add_init_script(MOCK_NOTIFICATIONS)
        screen = Screen(context, admin)
        page = screen.page
        bell = page.locator('.notify-btn')
        bell.click()

        rows = page.locator('.notify-item')
        expect(rows).to_have_count(2)
        expect(page.locator('.notify-badge')).to_have_text('2')
        page.wait_for_function('window.__notifyHeldCount() >= 3')
        expect(page.locator('details.notify-more')).to_be_visible()
        expect(page.locator('details.notify-more > *')).to_have_count(1)

        rows.filter(has_text='Site access needs review').click()
        expect(page.locator('.notify-item.is-unread')).to_have_count(1)
        expect(page.locator('.notify-item.is-unread')).to_contain_text('Delivery window changed')

        # The read-triggered rerender has fresh pending settings requests. Escape must
        # close the panel and return focus to the bell while those requests are pending.
        details = page.locator('details.notify-more')
        page.locator('.notify-item.is-unread').focus()
        page.keyboard.press('Escape')
        expect(page.locator('.notify-panel')).to_be_hidden()
        expect(bell).to_be_focused()
        page.evaluate('window.__releaseNotifySettings()')
        expect(page.locator('.notify-panel')).to_be_hidden()
        expect(details.locator('> *')).to_have_count(1)

        # A later open receives the normal settings responses and keeps the email action.
        page.evaluate('window.__notifySettingsReady = true')
        bell.click()
        expect(page.locator('.notify-more')).to_be_visible()
        page.locator('.notify-more > summary').click()
        email_mode = page.locator('.notify-more select').first
        email_mode.select_option('all')
        page.wait_for_function('window.__notifyWrites.length === 1 && window.__notifyWrites[0].mode === \"all\"')
        assert page.evaluate('window.__notifyWrites') == [{'mode': 'all'}]
        assert not screen.errors, sorted(screen.errors)
