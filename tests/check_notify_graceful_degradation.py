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


MOCK_NOTICE_LOAD_FAILURE = r"""
(() => {
  const originalFetch = window.fetch.bind(window);
  const fixture = [{id: 'fictional-urgent', title: 'Urgent access review', body: 'Review the west entrance.', urgency: 'urgent', read: false}];
  const state = {failNextMine: false, empty: false, calls: []};
  window.__noticeLoadState = state;
  const response = (body, status = 200) => Promise.resolve(new Response(JSON.stringify(body), {
    status, headers: {'Content-Type': 'application/json'},
  }));
  window.fetch = (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = init.method || 'GET';
    if (url.pathname.startsWith('/api/notifications/')) state.calls.push([url.pathname, method]);
    if (url.pathname === '/api/notifications/mine') {
      if (state.failNextMine) {
        state.failNextMine = false;
        return response({detail: 'Fictional notice service unavailable'}, 503);
      }
      return response(state.empty ? {unread: 0, items: []} : {unread: 1, items: fixture});
    }
    if (url.pathname === '/api/notifications/push/status') return response({configured: false, subscribed: false});
    if (url.pathname === '/api/notifications/email') return response({configured: false});
    if (url.pathname === '/api/notifications/calendar') return response({on: false});
    if (url.pathname === '/api/notifications/quiet-hours') return response({quiet_start: 22, quiet_end: 7});
    return originalFetch(input, init);
  };
})();
"""


MOCK_STALE_NOTICE_BADGE = r"""
(() => {
  const originalFetch = window.fetch.bind(window);
  const state = {read: false, holdNextMine: false, held: [], calls: []};
  window.__notifyBadgeRace = state;
  window.__releaseStaleNoticeCounts = () => { for (const release of state.held.splice(0)) release(); };
  const response = body => Promise.resolve(new Response(JSON.stringify(body), {
    status: 200, headers: {'Content-Type': 'application/json'},
  }));
  window.fetch = (input, init = {}) => {
    const url = new URL(typeof input === 'string' ? input : input.url, location.href);
    const method = init.method || 'GET';
    if (url.pathname.startsWith('/api/notifications/')) state.calls.push([url.pathname, method]);
    if (url.pathname === '/api/notifications/mine') {
      const body = state.read
        ? {unread: 0, items: [{id: 'fictional-urgent', title: 'Urgent access review', urgency: 'urgent', read: true}]}
        : {unread: 1, items: [{id: 'fictional-urgent', title: 'Urgent access review', urgency: 'urgent', read: false}]};
      if (state.holdNextMine) {
        state.holdNextMine = false;
        return new Promise(resolve => state.held.push(() => resolve(response(body))));
      }
      return response(body);
    }
    if (url.pathname === '/api/notifications/fictional-urgent/read' && method === 'POST') {
      state.read = true; return response({});
    }
    if (url.pathname === '/api/notifications/push/status') return response({configured: false, subscribed: false});
    if (url.pathname === '/api/notifications/email') return response({configured: false});
    if (url.pathname === '/api/notifications/calendar') return response({on: false});
    if (url.pathname === '/api/notifications/quiet-hours') return response({quiet_start: 22, quiet_end: 7});
    return originalFetch(input, init);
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


@pytest.mark.parametrize('width', [360, 390])
def test_failed_notice_fetch_is_distinct_from_empty_and_recovers(admin, browser, width):
    with browser.new_context(
        viewport={'width': width, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block',
    ) as context:
        context.add_init_script(MOCK_NOTICE_LOAD_FAILURE)
        screen = Screen(context, admin)
        page = screen.page
        page.wait_for_function('window.__noticeLoadState.calls.filter(([path]) => path === "/api/notifications/mine").length >= 1')
        bell = page.locator('.notify-btn')

        page.evaluate('window.__noticeLoadState.failNextMine = true')
        bell.click()
        expect(page.locator('.notify-empty')).to_have_text('Could not load notices. Close and reopen the bell to try again.')
        expect(page.locator('.notify-item')).to_have_count(0)
        expect(page.locator('.notify-badge')).to_have_text('1')

        # A successful empty response still gets the usual empty-inbox message.
        page.evaluate('window.__noticeLoadState.empty = true')
        bell.click()
        bell.click()
        expect(page.locator('.notify-empty')).to_have_text('Nothing new. Notices that need you will show here.')
        expect(page.locator('.notify-item')).to_have_count(0)
        expect(page.locator('.notify-badge')).to_be_hidden()

        # Reopening after a failed/empty response refreshes the single unread fixture.
        page.evaluate('window.__noticeLoadState.empty = false')
        bell.click()
        bell.click()
        expect(page.locator('.notify-item')).to_have_count(1)
        expect(page.locator('.notify-item.is-unread.is-urgent')).to_contain_text('Urgent access review')
        expect(page.locator('.notify-badge')).to_have_text('1')
        assert all(method == 'GET' for _, method in page.evaluate('window.__noticeLoadState.calls'))
        assert not screen.errors, sorted(screen.errors)


@pytest.mark.parametrize('width', [360, 390])
def test_stale_background_notice_count_cannot_restore_read_badge(admin, browser, width):
    with browser.new_context(
        viewport={'width': width, 'height': 844}, is_mobile=True, has_touch=True, service_workers='block',
    ) as context:
        context.add_init_script(MOCK_STALE_NOTICE_BADGE)
        screen = Screen(context, admin)
        page = screen.page
        bell = page.locator('.notify-btn')
        bell.click()
        row = page.locator('.notify-item')
        expect(row).to_have_count(1)
        expect(page.locator('.notify-badge')).to_have_text('1')

        # Hold a background refresh with the unread snapshot, then read the only row.
        page.evaluate("""() => {
          window.__notifyBadgeRace.holdNextMine = true;
          navigator.serviceWorker.dispatchEvent(new Event('message'));
        }""")
        page.wait_for_function('window.__notifyBadgeRace.held.length === 1')
        row.click()
        expect(page.locator('.notify-item.is-unread')).to_have_count(0)
        expect(page.locator('.notify-badge')).to_be_hidden()

        page.evaluate('window.__releaseStaleNoticeCounts()')
        expect(page.locator('.notify-badge')).to_be_hidden()
        expect(page.locator('.notify-item.is-unread')).to_have_count(0)
        assert page.evaluate('window.__notifyBadgeRace.read')
        calls = page.evaluate('window.__notifyBadgeRace.calls')
        assert [call for call in calls if call[1] != 'GET'] == [['/api/notifications/fictional-urgent/read', 'POST']]
        assert not screen.errors, sorted(screen.errors)
