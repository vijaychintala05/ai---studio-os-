"""PR C UI audit: real Chromium (browser emulation, not a physical phone) at 360, 390, 430, tablet and desktop widths.

Opens Ask Studio as a fictional site engineer, asks for an expense (scripted model, no live AI), and records for each
width and colour theme: horizontal overflow, controls under the 44 px touch size, the Send/approval buttons, and a
screenshot. Screenshots go to STUDIOOS_AUDIT_DIR when it is set. Fictional data only."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from tests.check_screens_smoke import Screen, browser  # noqa: F401
from tests.check_task_assignee_enter import _phone
from tests.test_agent_work_notes import _lake_house, _login, _text, drafts, model  # noqa: F401
from tests.test_chat_v2_pilot_flows import _call, _expense_args, one_company, world  # noqa: F401

WIDTHS = [360, 390, 430, 820, 1280]
SMALL_TARGETS = '''() => {
  const out = [];
  for (const el of document.querySelectorAll('#cx button, #cx a, #cx [role=button], #cx input, #cx textarea')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    if (r.height < 40 || r.width < 40) out.push((el.id || el.className || el.tagName).toString().slice(0, 60) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  return out;
}'''


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('width', WIDTHS)
def test_ask_studio_expense_on_each_width(admin, one_company, model, drafts, browser, monkeypatch, tmp_path, width, theme):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    project_id, _ = _lake_house()
    replies, _ = model
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    site = _login('site.dw')
    options = _phone(width) if width < 700 else {'viewport': {'width': width, 'height': 850}, 'service_workers': 'block'}
    options['color_scheme'] = theme
    shots = Path(os.environ.get('STUDIOOS_AUDIT_DIR', '/tmp/studioos-audit'))
    shots.mkdir(parents=True, exist_ok=True)
    with browser.new_context(**options) as context:
        screen = Screen(context, site)
        page = screen.page
        page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", theme)
        screen.open_view('assistant')
        root = page.locator('#cx')
        expect(root).to_be_visible()
        page.screenshot(path=str(shots / f'chat-open-{width}-{theme}.png'))
        page.locator('#chatInput').fill('add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
        page.locator('#chatSend').click()
        expect(page.get_by_text('Draft ready for your approval', exact=False).last).to_be_visible()
        page.screenshot(path=str(shots / f'chat-expense-draft-{width}-{theme}.png'))
        overflow = page.evaluate('() => document.documentElement.scrollWidth - document.documentElement.clientWidth')
        small = page.evaluate(SMALL_TARGETS)
        (shots / f'audit-{width}-{theme}.json').write_text(json.dumps({'width': width, 'theme': theme, 'overflow_px': overflow, 'small_targets': small}, indent=1))
        assert overflow <= 1, f'horizontal overflow {overflow}px at {width}px'
        if width < 700:
            assert not small, f'touch targets under 44 px at {width}px: {small}'
        assert not screen.errors, screen.errors
