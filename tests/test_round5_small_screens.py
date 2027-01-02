"""The smaller problems No. 360 to 572, what the screens show. The page scripts run in node; fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')


def read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def piece(name, *functions):
    """Top-level functions or arrow constants of a page script, by name."""
    text, out = read(name), []
    for f in functions:
        m = re.search(rf'^(?:async )?function {f}\(.*?^}}', text, re.S | re.M) or re.search(rf'^const {f} = .*?;[^\n]*$', text, re.M)
        assert m, f'{f} is not in {name}'
        out.append(m[0])
    return '\n'.join(out)


def node(body):
    out = subprocess.run(['node', '-e', body], capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_working_hours_are_typed_as_hours_and_only_changed_boxes_are_sent():
    got = node(piece('people.js', 'peDailyMinutes', 'peOnlyChanged') + """
const say = f => { try { return f(); } catch (e) { return e.message; } };
console.log(JSON.stringify([['9', '8.5', '8:30', ''].map(peDailyMinutes), say(() => peDailyMinutes('540')),
  peOnlyChanged({a: 1, b: '', c: 'x'}, {a: 1, b: 'old', c: 'x'}), say(() => peOnlyChanged({a: 1}, {a: 1}))]));""")
    assert got[0] == [540, 510, 510, None] and 'from 1 to 24' in got[1]
    assert got[2] == {'b': ''} and 'Nothing is different' in got[3]


def test_the_project_search_reads_a_number_from_its_start():
    got = node(piece('projectlist.js', 'plFinds') + """
const row = (name, code, manager) => ({plText: `${name} ${code}`.toLowerCase(), plManager: manager.toLowerCase()});
const finds = (r, t) => plFinds(r, t, t.toLowerCase().split(/\\s+/).filter(Boolean));
const nine = row('Fictional Site 09', 'PRJ-2027-010', 'Fict User 04'), eight = row('Fictional Site 08', 'PRJ-2027-009', 'Fict User 09');
console.log(JSON.stringify([finds(nine, 'Site 09'), finds(eight, 'Site 09'), finds(eight, 'prj-2027-009'), finds(eight, 'Fict User 09'), finds(eight, 'site')]));""")
    assert got == [True, False, True, True, True]


def test_the_tasks_of_one_person_can_be_shown_alone():
    got = node(piece('overlays.js', 'taskOfPerson', 'filterTaskRows') + """
const rows = [{title: 'A', assignee: 'Fict Asha'}, {title: 'B', assignee: 'Fict Ravi'}, {title: 'C', assignee: 'Fict Ravi', status: 'done'}];
console.log(JSON.stringify(filterTaskRows(rows, {status: 'open', q: 'Fict Ravi', sort: 'due'}, new Set(), '2026-06-15').map(t => t.title)));""")
    assert got == ['B']


def test_a_message_that_it_worked_ends_the_older_error():
    kit = read('uikit.js')
    assert "!/\\berror\\b/.test(node.className)" in kit                     # No. 555
    assert "closest('[inert]')" in kit and "#sidebar,[inert]" not in kit       # No. 556: the side menu is not free room either
    assert "querySelectorAll('td,th')" in kit


def test_a_saved_view_says_who_it_is_for():
    page = read('newwork.js')
    assert 'only for you' in page and "NW_LOOKS" in page


def test_the_ready_phone_and_tablet_layouts():
    css = read('uikit.css')
    for rule in ('.doc-table thead { display: none; }', '.sbar:has(#plSearch) > .sb-search', '.tab-badge { left: calc(50% + 9px)', '.theme-word', '.bk-opening-toggle'):
        assert rule in css, rule
    assert 'flex-wrap:nowrap' in read('portal.css')
    assert 'Relative path' not in read('app.js')


def test_checks_and_jobs_has_one_row_of_links_and_drawings_one_way_back():
    tools, work = read('moretools.js'), read('work_mgmt.js')
    assert 'Try a view before you ask for it' not in tools
    assert "flowReturn.view === state.view) ? `<button type=\"button\" class=\"pp-back\"" in work


def test_saved_money_stands_in_its_box_with_commas():
    panel = read('projectpanel.js')
    assert 'boxMoney(pre.approved_budget_paise)' in panel and 'boxMoney(pre.contract_value_paise)' in panel
    assert node("const inr = n => '₹' + n.toLocaleString('en-IN');" + re.search(r'const boxMoney = .*?;', panel)[0] + 'console.log(JSON.stringify(boxMoney(150000000)));') == '15,00,000'


def test_a_leave_request_that_waits_shows_in_my_time():
    got = node("const esc = s => String(s ?? ''), dayText = esc;" + piece('newwork.js', 'nwAskedLeave') + """
console.log(JSON.stringify([nwAskedLeave([{from_date: '2027-01-18', to_date: '2027-01-20', leave_type: 'Casual', status: 'pending', days: 3}]), nwAskedLeave([])]));""")
    assert 'Waiting for approval' in got[0] and '2027-01-18 to 2027-01-20' in got[0] and got[1] == ''


def test_home_says_each_waiting_thing_once_and_to_people_who_can_open_it():
    home = read('home.js')
    assert "w.key === 'money_waiting'" in home and "navCanOpen('tasks') ? [{title: seesAllProjects()" in home
    got = node("const esc = s => String(s ?? '');" + piece('home.js', 'homePriority') + """
console.log(JSON.stringify([homePriority({key: 'snags', kind: 'list', title: 'Urgent snags', rows: [{title: 'Loose hinge'}, {title: 'Cracked tile'}, {title: 'x'}]}, '3', ''),
  homePriority({key: 'my_tasks', kind: 'list', title: 'Tasks', rows: []}, '3', '<p>brief</p>')]));""")
    assert 'Loose hinge; Cracked tile and more' in got[0] and got[1] == ''


def test_search_words_lead_to_the_tax_screens():
    nav = read('nav.js')
    for words, label in (('gstr-3b', 'Tax and recurring'), ('petty cash', 'Tax and recurring'), ('todoist', 'My account')):
        line = next(l for l in nav.splitlines() if label in l and 'words:' in l and words in l)
        assert line


def test_every_short_month_reads_sep():
    for name in ('app.js', 'mywork.js', 'portal.js', 'portal_admin.js', 'projectlist.js', 'books.js'):
        for line in read(name).splitlines():
            if re.search(r"toLocale(?:Date|Time)?String\('en-(?:IN|GB)', ?\{[^}]*(?:month: ?'short'|dateStyle:'medium')", line):
                assert re.search(r"replace\('Sept', ?'Sep'\)", line), f'{name}: {line[:120]}'


def test_client_page_checks_what_is_typed_before_it_says_a_code_was_sent():
    page = read('portal.js')
    assert 'It needs 10 digits' in page and 'It should look like name@example.com' in page


def test_a_snag_is_not_due_on_a_day_that_has_gone():
    """Asked on the phone, not refused by the server: a snag saved without signal may reach it a day later."""
    page = read('sitework.js')
    assert "v.due_date < localTodayIso()" in page and 'that has not passed' in page
