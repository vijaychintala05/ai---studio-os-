"""The screen bugs from the visual audit of v0.35.0 (8 high, 17 medium, 24 low) stay fixed.

Each check names the bug. Behaviour is run with node where a few functions can be run alone; layout rules are read from the
stylesheets, because a test without a browser cannot measure a screen. Fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def node(script):
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def function(source, name):
    """The text of one top-level function: from its first line to the line that closes it."""
    start = source.index(f'function {name}(')
    line_end = source.index('\n', start)
    first = source[start:line_end]
    if first.count('{') == first.count('}'):
        return first
    return source[start:source.index('\n}\n', start) + 2]


needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


@needs_node
def test_negative_money_puts_the_minus_before_the_rupee_sign():   # L22
    script = function(read('app.js'), 'inr') + "\nconsole.log(JSON.stringify([inr(-45375), inr(45375), inr(0)]));"
    assert node(script) == ['-₹45,375', '₹45,375', '₹0']


@needs_node
def test_the_same_error_shows_once_however_many_calls_fail():   # H6
    script = """
const box = {items: [], querySelectorAll() { return [...this.items]; },
  appendChild(n) { n.remove = () => { this.items = this.items.filter(o => o !== n); }; this.items.push(n); }};
const uiToastBox = () => box, uiToastTimers = new Map(), UI_TOAST = {life: 1000};
const uiToastPlace = () => {}, uiToastLayout = () => {}, uiToastClock = () => {};
const toast = (text, ticket) => ({className: 'toast fail', textContent: text, dataset: {pendingTicket: ticket}, querySelector: () => null});
""" + function(read('uikit.js'), 'uiToastAdd') + """
for (let i = 0; i < 10; i++) uiToastAdd(toast('StudioOS could not finish the request.'));
uiToastAdd(toast('Saved', '7'));
uiToastAdd(toast('Saved', '8'));
console.log(JSON.stringify(box.items.map(n => [n.textContent, n.dataset.pendingTicket || null])));
"""
    assert node(script) == [['StudioOS could not finish the request.', None], ['Saved', '7'], ['Saved', '8']]


@pytest.mark.parametrize('script,screen', [
    ('intake.js', 'inbox'), ('newwork.js', 'planbudget'), ('graph.js', 'work'), ('improve.js', 'selfcheck'),
    ('restructure.js', 'restructure'), ('reports.js', 'reports'),
])
def test_a_screen_that_cannot_load_says_so_and_offers_try_again(script, screen):   # M3
    text = read(script)
    assert f"loadFailed.has('{screen}')" in text and 'loadFailedBox()' in text
    assert re.search(rf"loadFail(ure\('{screen}'|ed\.add\('{screen}'\))", text)


def test_the_try_again_button_clears_the_failure_and_leaving_the_screen_does_too():   # M3
    app = read('app.js')
    assert 'data-retry-load' in function(app, 'loadFailedBox')
    assert app.count('loadFailed.clear()') >= 2


def test_phone_top_bar_leaves_room_for_the_screen_name():   # H1, M8
    css = read('nav.css')
    assert re.search(r'\.shell \.topbar #envLabel\s*\{[^}]*position:\s*absolute', css)
    assert re.search(r'\.shell \.topbar :is\(\.icon-btn, \.user-menu-btn\)\s*\{\s*margin-left:\s*0', css)


def test_more_does_not_sit_on_top_of_a_tab():   # H2
    assert re.search(r'\.section-tab\[hidden\]\s*\{\s*display:\s*none', read('nav.css'))
    assert "getAttribute('aria-current') !== 'page'" in function(read('nav.js'), 'navFitTabs')


def test_my_work_titles_are_not_squeezed_out_between_tablet_widths():   # H3
    assert '(min-width:701px) and (max-width:900px)' in read('mywork.css')


def test_wide_tables_become_cards_instead_of_splitting_words():   # H4, H5, M4, M5, M6, M7, M9
    assert 'budget-table' in read('app.js')
    assert '.budget-table' in read('styles.css') and '.team-table' in read('styles.css')
    assert re.search(r'\.tp-list-wrap \.data-table tr\s*\{\s*display:\s*grid', read('taskpanel.css'))
    assert read('taskpanel.js').count('data-label=') >= 6
    assert '{stack: true}' in read('monthend.js') and '{stack: true}' in read('moretools.js')
    assert 'w-table-stack' in read('newwork.js')


def test_task_details_wrap_a_long_file_name():   # H7
    assert re.search(r'\.sense-drawer-body\s*\{[^}]*overflow-wrap:\s*anywhere', read('sense.css'))


def test_approval_amounts_are_not_cut():   # H8
    css = read('sense.css')
    title = re.findall(r'\.di-title\s*\{([^}]*)\}', css)
    assert title and not any('ellipsis' in rule for rule in title)


def test_a_dialog_opens_at_its_top():   # M1
    assert re.search(r"attributeFilter:\s*\['open'\]", read('app.js'))


def test_empty_company_lists_say_there_is_no_company():   # M17
    assert 'No company set up yet' in read('bankfeed.js') and 'No company set up yet' in read('reports.js')


def test_the_person_page_is_named_in_the_top_bar_and_the_people_tab_stays_selected():   # L23
    assert 'crumb:' in read('people.js') and 'screen.crumb' in read('gapkit.js')
    assert "view === 'person' && tab.view === 'people'" in read('nav.js')


def test_bottom_bar_highlights_the_section_a_screen_belongs_to():   # L4
    shell = read('shell.js')
    home = next(line for line in shell.splitlines() if "key: 'home'" in line)
    assert all(f"'{view}'" in home for view in ('mytime', 'mywork', 'myclaims'))


def test_priority_chips_stay_on_one_line():   # L8
    assert re.search(r'\.tp-priority-group\s*\{\s*flex-wrap:\s*nowrap', read('taskpanel.css'))


def test_light_theme_secondary_text_meets_contrast():   # M16
    tokens = read('tokens.css')

    def luminance(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def ratio(a, b):
        high, low = sorted((luminance(a), luminance(b)), reverse=True)
        return (high + 0.05) / (low + 0.05)

    # The darkest light-theme surfaces the audit measured against: the sidebar and the warn and good tag backgrounds.
    for name, surface in (('--text-secondary', '#E6E5E0'), ('--warn', '#F1E6D6'), ('--ok', '#E3E5DD')):
        colour = re.search(rf'{name}:\s*(#[0-9A-Fa-f]{{6}})', tokens).group(1)
        assert ratio(colour, surface) >= 4.5, (name, colour, surface)


def test_filter_and_button_rows_do_not_leave_one_item_alone():   # L5
    sense = read('sense.css')
    for count in (3, 4, 5):
        assert f'.sense-filter-bar:has(> :nth-child({count}):last-child)' in sense
    assert '.money-action-bar:has(> :nth-child(6):last-child)' in read('money.css')
