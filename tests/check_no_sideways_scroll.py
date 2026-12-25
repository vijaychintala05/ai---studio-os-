"""Nothing on the main screens scrolls sideways on a phone, a tablet or a small laptop. Fictional data only."""
import pytest
from playwright.sync_api import expect

from .check_compact_site_forms import _screen
from .check_screens_smoke import browser  # noqa: F401 (fixture)
from .test_v017_work_rules_app import project_with_tasks

WIDE = """() => [document.documentElement, ...document.querySelectorAll('#mainContent, #mainContent *')].filter(e => e.clientWidth && e.scrollWidth > e.clientWidth + 1 &&
  (e === document.documentElement || ['auto', 'scroll'].includes(getComputedStyle(e).overflowX)) && e.checkVisibility()).map(e => e.tagName + '.' + e.className)"""


@pytest.mark.parametrize('width', [320, 390, 768, 1024, 1280])
def test_no_screen_scrolls_sideways(admin, browser, width):  # noqa: F811
    project_with_tasks(admin, 4, 'Fictional Oak House')
    _, page = _screen(browser, admin, width, 800, 'tasks')
    for view in ('list', 'kanban', 'card', 'timeline'):
        page.evaluate("v => { tpViewPrefs.globalView = v; render(); }", view)
        page.wait_for_timeout(250)
        assert page.evaluate(WIDE) == [], view
    for view in ('mywork', 'inbox', 'work', 'sales', 'recycle', 'books', 'ledger', 'periodclose'):
        page.evaluate('v => switchView(v)', view)
        page.wait_for_timeout(600)
        assert page.evaluate(WIDE) == [], view
    page.context.close()


def test_stages_stack_and_fold_on_a_phone_and_a_drop_opens_a_folded_one(admin, browser):  # noqa: F811
    project_with_tasks(admin, 2, 'Fictional Oak House')
    _, page = _screen(browser, admin, 390, 900, 'tasks')
    page.wait_for_load_state('networkidle')
    page.wait_for_timeout(800)
    page.evaluate("() => { tpViewPrefs.globalView = 'kanban'; render(); }")
    lane = lambda key: page.locator(f'[data-kanban-col="{key}"]')  # noqa: E731
    assert lane('in_progress').bounding_box()['y'] > lane('open').bounding_box()['y'] + 100
    fold = page.get_by_role('button', name='Show In progress tasks')
    fold.click()
    expect(fold).to_have_attribute('aria-expanded', 'false')
    expect(lane('in_progress').locator('.tp-kanban-empty')).to_be_hidden()
    lane('open').evaluate("el => el.scrollIntoView({block: 'start'})")
    page.evaluate("() => window.scrollBy(0, -120)")
    card, target = lane('open').locator('.tp-task-card').last.bounding_box(), lane('in_progress').bounding_box()
    page.mouse.move(card['x'] + 40, card['y'] + 50)
    page.mouse.down()
    page.mouse.move(card['x'] + 60, card['y'] + 60, steps=3)
    page.mouse.move(target['x'] + 100, target['y'] + 15, steps=8)
    page.wait_for_timeout(80)
    page.mouse.up()
    expect(lane('in_progress').locator('.tp-task-card')).to_be_visible()
    expect(fold).to_have_attribute('aria-expanded', 'true')
    page.context.close()


def test_a_table_too_wide_for_a_phone_becomes_labelled_rows(admin, browser):  # noqa: F811
    _, page = _screen(browser, admin, 390, 900, 'tasks')
    page.wait_for_load_state('networkidle')
    page.wait_for_timeout(800)
    page.evaluate("""() => { document.querySelector('#mainContent').innerHTML = '<div class="w-table-wrap"><table class="w-table"><thead><tr>' +
      Array.from({length: 8}, (_, i) => `<th>Heading${i}</th>`).join('') + '</tr></thead><tbody><tr>' + Array.from({length: 8}, (_, i) => `<td>Fictional${i}</td>`).join('') + '</tr></tbody></table></div>'; }""")
    cell = page.locator('#mainContent td').nth(3)
    expect(cell).to_have_attribute('data-label', 'Heading3')
    assert page.evaluate(WIDE) == []
    page.set_viewport_size({'width': 1280, 'height': 900})
    assert page.locator('#mainContent td').first.bounding_box()['y'] == cell.bounding_box()['y']      # a plain table again
    page.context.close()
