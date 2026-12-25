"""The slim filter bar above every list: one row, a Filter menu, and a chip for each filter that is on.

Fictional data only. Runs the real app in-process through the Screen harness."""
import pytest
from playwright.sync_api import expect

from .check_compact_forms import _shot
from .check_compact_site_forms import _screen
from .check_screens_smoke import browser  # noqa: F401 (fixture)
from .test_books_party import books as posted_books
from .test_v017_work_rules_app import project_with_tasks

SIZES = pytest.mark.parametrize('width,height,theme', [(1280, 800, 'light'), (1024, 768, 'dark'), (390, 844, 'light'), (320, 640, 'sunlight')])


def _open(browser, admin, view, width=1280, height=800, theme='light'):  # noqa: F811
    screen, page = _screen(browser, admin, width, height, view)
    page.evaluate('(t) => { document.documentElement.dataset.theme = t; }', theme)
    return screen, page


@SIZES
def test_the_task_bar_is_slim_and_its_menu_stays_on_the_screen(admin, browser, width, height, theme):  # noqa: F811
    project_with_tasks(admin, 2, 'Fictional Oak House')
    screen, page = _open(browser, admin, 'tasks', width, height, theme)
    bar = page.get_by_role('region', name='Task filters and views')
    expect(bar).to_be_visible()                                          # the list is drawn once its tasks have loaded
    expect(bar.locator('[data-tp-scope="all"]')).to_have_attribute('aria-selected', 'true')
    page.wait_for_load_state('networkidle')
    limit = 60 if width >= 1024 else 120 if width >= 390 else 175        # it was 225 px tall on a desktop
    assert bar.bounding_box()['height'] <= limit
    toggle = bar.get_by_role('button', name='Filter', exact=False).first
    toggle.click()
    menu = page.locator('#sb-tasks-global')
    expect(menu).to_be_visible()
    box = menu.bounding_box()
    assert box['x'] >= 0 and box['x'] + box['width'] <= width
    _shot(page, f'bar-tasks-{width}-{theme}')
    page.keyboard.press('Escape')
    expect(menu).to_be_hidden()
    expect(toggle).to_be_focused()
    toggle.click()
    page.locator('#mainContent h1').first.click()                                     # anywhere else closes it too
    expect(menu).to_be_hidden()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert page.locator('#mainContent [style]:not([style=""])').count() == 0
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


def test_each_filter_shows_as_a_chip_that_takes_it_off(admin, browser):  # noqa: F811
    project_with_tasks(admin, 2, 'Fictional Oak House')
    screen, page = _open(browser, admin, 'tasks')
    page.locator('[data-sb-toggle="tasks-global"]').click()
    page.get_by_label('Filter by status').select_option('open')
    menu = page.locator('#sb-tasks-global')
    expect(menu).to_be_visible()                                         # a choice does not shut the menu
    expect(page.get_by_label('Filter by status')).to_be_focused()        # or lose the keyboard's place
    page.get_by_label('Filter by priority').select_option('Critical')
    menu.get_by_role('button', name='Overdue').click()
    chips = page.get_by_role('group', name='Filters that are on')
    expect(chips.locator('.sb-chip')).to_have_count(3)
    expect(chips).to_contain_text('0 of 2')
    page.keyboard.press('Escape')
    for name, left in (('Remove filter: Overdue', 2), ('Remove filter: Priority Critical', 1)):
        chips.get_by_role('button', name=name).click()
        expect(chips.locator('.sb-chip')).to_have_count(left)
    expect(chips).to_contain_text('2 of 2')
    chips.get_by_role('button', name='Clear filters').click()
    expect(chips).to_have_count(0)
    page.get_by_role('button', name='Kanban', exact=True).click()        # a picture only until chosen, and still named
    expect(page.locator('[data-kanban-col="open"]')).to_be_visible()
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@pytest.mark.parametrize('width', [1280, 390])
@pytest.mark.parametrize('view', ['mywork', 'projects', 'people', 'expenses', 'contacts', 'sales'])
def test_other_lists_use_the_same_slim_row(admin, browser, view, width):  # noqa: F811
    project_with_tasks(admin, 1, 'Fictional Oak House')
    posted_books(admin)                                                  # Sales needs a company first
    screen, page = _open(browser, admin, view, width, 844)
    bar = page.locator('#mainContent .sbar').first
    expect(bar).to_be_visible()
    assert bar.bounding_box()['height'] <= (40 if width == 1280 else 105)
    toggle = bar.locator('.sb-btn')
    if toggle.count():
        toggle.click()
        box = page.locator('.sb-pop:visible').bounding_box()
        assert box['x'] >= 0 and box['x'] + box['width'] <= width
    _shot(page, f'bar-{view}-{width}')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


def test_people_and_my_work_filters_come_off_one_at_a_time(admin, browser):  # noqa: F811
    screen, page = _open(browser, admin, 'people')
    page.locator('[data-sb-toggle="people"]').click()
    page.get_by_label('All statuses').select_option(index=1)
    page.locator('.sb-chip').click()
    expect(page.locator('.sb-chip')).to_have_count(0)
    project_with_tasks(admin, 1, 'Fictional Oak House')
    screen.open_view('mywork')
    page.locator('[data-sb-toggle="mywork"]').click()
    page.get_by_label('Filter by work type').select_option(index=1)
    chip = page.get_by_role('button', name='Remove filter: Type', exact=False)
    expect(chip).to_be_visible()
    chip.click()
    expect(chip).to_have_count(0)
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


@pytest.mark.parametrize('theme', ['light', 'dark', 'sunlight'])
def test_each_kanban_column_stands_on_its_stage_colour(admin, browser, theme):  # noqa: F811
    project_with_tasks(admin, 2, 'Fictional Oak House')
    screen, page = _open(browser, admin, 'tasks', 1440, 800, theme)
    page.get_by_role('button', name='Kanban', exact=True).click()
    expect(page.locator('[data-kanban-col]')).to_have_count(5)
    page.wait_for_timeout(400)
    seen = page.evaluate("""() => {
      const probe = document.body.appendChild(document.createElement('i'));
      const cv = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
      const lum = c => { cv.fillStyle = c; cv.fillRect(0, 0, 1, 1); const v = [...cv.getImageData(0, 0, 1, 1).data].slice(0, 3).map(n => (n /= 255) <= .03928 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
      const out = [...document.querySelectorAll('[data-kanban-col]')].map(col => {
        const bg = getComputedStyle(col).backgroundColor, ink = getComputedStyle(col.querySelector('.tp-kanban-name')).color;
        const token = getComputedStyle(document.documentElement).getPropertyValue(`--stage-${col.dataset.kanbanCol}-bg`).trim();
        probe.style.backgroundColor = `color-mix(in srgb, ${token} 38%, var(--card))`;
        const [a, b] = [lum(bg), lum(ink)].sort((x, y) => y - x);
        return {bg, want: getComputedStyle(probe).backgroundColor, contrast: (a + .05) / (b + .05)};
      });
      probe.remove();
      return out;
    }""")
    assert all(c['bg'] == c['want'] for c in seen), seen
    assert len({c['bg'] for c in seen}) == 5
    assert min(c['contrast'] for c in seen) >= 4.5, seen
    title = page.locator('.tp-kanban .tp-task-card-title').first
    assert title.evaluate('e => getComputedStyle(e).color') == page.locator('#mainContent h1').first.evaluate('e => getComputedStyle(e).color')     # cards keep full-strength text
    _shot(page, f'kanban-{theme}')
    page.context.close()
