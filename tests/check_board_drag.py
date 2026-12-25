"""Dragging a card on the task board: only the card moves, the page is not loaded or drawn again.

Fictional data only. Runs the real app in-process through the Screen harness."""
import re
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

from .check_compact_site_forms import _screen
from .check_screens_smoke import browser  # noqa: F401 (fixture)
from .test_v017_work_rules_app import project_with_tasks


def _board(browser, admin, count=3, width=1440):  # noqa: F811
    project_with_tasks(admin, count, 'Fictional Oak House')
    screen, page = _screen(browser, admin, width, 900, 'tasks')
    page.get_by_role('button', name='Kanban', exact=True).click()
    expect(page.locator('[data-kanban-col="open"] .tp-task-card')).to_have_count(count)
    page.wait_for_load_state('networkidle')
    page.wait_for_timeout(500)
    page.evaluate("document.querySelector('#mainContent .tp-kanban').dataset.same = 'yes'")      # gone if the page is drawn again
    return screen, page


def _hold(page, title, column):
    card = page.locator('.tp-kanban .tp-task-card', has_text=title).bounding_box()
    head = page.locator(f'[data-kanban-col="{column}"] .tp-kanban-head').bounding_box()
    page.mouse.move(card['x'] + 40, card['y'] + 50)
    page.mouse.down()
    page.mouse.move(card['x'] + 60, card['y'] + 60, steps=3)
    page.mouse.move(head['x'] + 60, head['y'] + 80, steps=12)
    page.wait_for_timeout(60)


def test_a_drop_moves_the_card_without_loading_the_page_again(admin, browser):  # noqa: F811
    screen, page = _board(browser, admin)
    calls = []
    page.on('request', lambda r: calls.append(urlsplit(r.url).path) if '/api/' in r.url else None)
    _hold(page, 'Task 1', 'in_progress')
    expect(page.locator('[data-kanban-col="in_progress"]')).to_have_class(re.compile('tp-col-over'))
    with page.expect_response(lambda r: r.url.endswith('/transition')) as answer:
        page.mouse.up()
    assert answer.value.json()['applied'] is True
    moved = page.locator('[data-kanban-col="in_progress"] .tp-task-card')
    expect(moved).to_have_count(1)
    expect(moved.locator('[data-tp-move-id]')).to_have_value('in_progress')
    expect(page.locator('[data-kanban-col="open"] .tp-kanban-count')).to_have_text('2')
    page.wait_for_timeout(2000)
    assert page.locator('.tp-kanban').get_attribute('data-same') == 'yes'                       # the board was never drawn again
    assert page.locator('.tp-card-ghost, .tp-drag-shield, .tp-card-source').count() == 0
    assert set(calls) <= {c for c in calls if c.endswith('/transition')} | {'/api/tasks', '/api/summary', '/api/work-queue', '/api/tickets'}, calls
    assert len(calls) <= 6, calls                                                               # it was 20
    page.evaluate('render()')                                                                   # a later redraw agrees
    expect(page.locator('[data-kanban-col="in_progress"] .tp-task-card')).to_have_count(1)
    assert not screen.errors, sorted(screen.errors)
    page.context.close()


def test_pointing_at_a_column_does_not_push_its_cards_about(admin, browser):  # noqa: F811
    screen, page = _board(browser, admin)
    page.locator('.tp-task-card', has_text='Task 0').locator('[data-tp-move-id]').select_option('in_progress')
    other = page.locator('[data-kanban-col="in_progress"] .tp-task-card')
    expect(other).to_have_count(1)
    page.wait_for_timeout(1800)
    assert page.locator('.tp-kanban').get_attribute('data-same') == 'yes'                       # the status menu moves it the same way
    before = other.bounding_box()
    _hold(page, 'Task 1', 'in_progress')
    assert other.bounding_box() == before
    page.keyboard.press('Escape')
    page.mouse.up()
    expect(page.locator('[data-kanban-col="open"] .tp-task-card')).to_have_count(2)
    page.context.close()


@pytest.mark.parametrize('answer', ['refused', 'waiting'])
def test_a_move_that_is_not_made_puts_the_card_back(admin, browser, answer):  # noqa: F811
    screen, page = _board(browser, admin)
    body = {'status': 400, 'json': {'detail': 'Fictional reason'}} if answer == 'refused' else {'json': {'ticket_id': 7, 'status': 'done', 'applied': False}}
    page.route('**/transition', lambda route: route.fulfill(**body))
    _hold(page, 'Task 1', 'done')
    page.mouse.up()
    expect(page.get_by_text('Fictional reason' if answer == 'refused' else 'Change request #7 sent for approval', exact=False).first).to_be_visible()
    expect(page.locator('[data-kanban-col="open"] .tp-task-card')).to_have_count(3)
    expect(page.locator('[data-kanban-col="done"] .tp-task-card')).to_have_count(0)
    expect(page.locator('.tp-kanban .tp-task-card', has_text='Task 1').locator('[data-tp-move-id]')).to_have_value('open')
    page.wait_for_timeout(1500)
    assert page.locator('.tp-kanban').get_attribute('data-same') == 'yes'
    page.context.close()
