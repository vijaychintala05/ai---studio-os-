"""The approved mock-up: one New button, page titles that match the menu, one row of Money tabs."""
from pathlib import Path

STATIC = Path('studioos/static')


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def test_page_titles_use_the_menu_names():
    pages = read('app.js') + read('improve.js')
    for title in ('AI settings', 'Team and roles', 'Automatic checks', 'System check', 'Tasks', 'Budgets and costs'):
        assert f"head('{title}'" in pages, title
    for old in ('AI Provider Settings', 'Team & Roles', 'Specialist agents & hooks', "'Self-check'", 'Team & personal tasks', 'Budgets & Costs'):
        assert old not in pages, old


def test_there_is_one_new_button_and_the_others_have_words():
    overlays = read('overlays.js')
    assert 'data-kind="newform"' not in overlays and overlays.count('class="ov-word"') >= 3
    assert 'data-ov="new"' in read('sense_ux.js')


def test_banking_is_its_own_money_tab_and_the_second_row_does_not_repeat_the_tab():
    nav = read('nav.js')
    hub = next(line for line in nav.splitlines() if "view: 'bankfeed'" in line)
    assert 'parent:' not in hub
    assert 'In this section' in nav
