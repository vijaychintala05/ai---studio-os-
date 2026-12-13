"""The Projects tab: the list's reader keeps each person's access, six tabs with the rest one level down,
finished tasks below open ones, and status shown in words. All names and records are fictional."""
import json
import shutil
import subprocess

import pytest

from studioos.db import SessionLocal, SiteReport, Task

from .conftest import approved_form, write
from .test_nav_menu import ROLES, STATIC, run_node
from .test_v0100_one_graph import add_user, client_for

needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def two_projects(admin):
    late = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Late House'}).json()['id']
    quiet = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Quiet Flat'}).json()['id']
    with SessionLocal() as db:
        db.add(Task(project_id=late, title='Fictional drawing check', assignee='Ravi', due_date='2020-01-01'))
        db.add(Task(project_id=late, title='Fictional finished job', due_date='2019-01-01', status='done'))
        db.add(SiteReport(project_id=late, note='Fictional older entry', report_date='2020-03-02'))
        db.add(SiteReport(project_id=late, note='Fictional back-dated entry', report_date='2020-02-01'))
        db.commit()
    return late, quiet


def rows(client):
    got = client.get('/api/projects/register')
    assert got.status_code == 200, got.text
    return {r['id']: r for r in got.json()['projects']}


def test_the_list_says_which_job_is_late_and_what_is_next(admin):
    late, quiet = two_projects(admin)
    got = admin.get('/api/projects/register').json()
    assert got['stages'][0] == 'Enquiry' and got['today']
    by_id = rows(admin)
    assert by_id[late]['status'] == 'delayed' and by_id[late]['open'] == 1 and by_id[late]['overdue'] == 1
    assert by_id[late]['next'] == {'title': 'Fictional drawing check', 'due': '2020-01-01', 'assignee': 'Ravi'}
    assert by_id[late]['last_report'] == '2020-03-02'
    assert by_id[quiet]['tasks'] == 0 and by_id[quiet]['next'] is None
    report = admin.get('/api/site-reports').json()[0]
    assert report['project_id'] == late and report['report_date'] == '2020-02-01'


def test_the_list_keeps_project_access_and_role_sections(admin):
    late, quiet = two_projects(admin)
    engineer = add_user(admin, 'asha.rao', 'site_engineer')
    add_user(admin, 'books.person', 'accounts')
    assert write(admin, 'put', f'/api/projects/{quiet}/members', {'user_ids': [engineer]}).status_code == 200
    one, books = client_for('asha.rao'), client_for('books.person')
    try:
        assert set(rows(one)) == {quiet}
        money_only = rows(books)
        assert set(money_only) == {late, quiet}
        # Accounts sees no tasks, snags or site notes; only whether the job is closed (its stage, already on the list).
        assert all(set(r) == {'id', 'closed'} for r in money_only.values())
    finally:
        one.close()
        books.close()


@needs_node
def test_six_tabs_and_every_other_project_screen_one_level_down():
    section = "NAV_SECTIONS.find(s => s.id === 'projects')"
    assert run_node(f"navPrimaryTabsFor({section}, 'admin', undefined).map(t => t.view)") == [
        'projects', 'tasks', 'site', 'documents', 'planbudget', 'work']
    for role in ROLES:
        # no role may hold a screen whose parent tab it cannot open
        orphans = run_node(f"(() => {{ const all = navTabsFor({section}, {json.dumps(role)}, ROLE_MENU[{json.dumps(role)}]);"
                           " return all.filter(t => t.parent && !all.some(p => p.view === t.parent)).map(t => t.view); })()")
        assert orphans == [], (role, orphans)
    assert run_node(f"navSubTabsFor({section}, 'workmgmt', 'admin', undefined).map(t => t.view)") == ['planbudget', 'workmgmt']


@needs_node
def test_finished_tasks_sink_below_open_ones():
    source = (STATIC / 'taskpanel.js').read_text(encoding='utf-8')

    def piece(start):
        at = source.index(start)
        return source[at:source.index('\n}\n', at) + 3]

    script = ("const state = {user: {}}; const TP_KANBAN_COLUMNS = [{key: 'open'}, {key: 'done'}];\n"
              "const TP_PRIO_RANK = {Medium: 2};\n" + piece('function tpApplyInlineFilters') + piece('function tpNormStatus') +
              "const list = [{id: 1, status: 'done', due_date: '2020-01-01'}, {id: 2, status: 'open', due_date: '2020-05-01'},"
              " {id: 3, status: 'open', due_date: '2020-02-01'}];\n"
              "console.log(JSON.stringify(tpApplyInlineFilters(list, {sort: 'due'}, 'global').map(t => t.id)));")
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [3, 2, 1]


def test_screens_use_words_and_no_inline_styles():
    tools = (STATIC / 'moretools.js').read_text(encoding='utf-8')
    assert "'Holding it up'" in tools
    listing = (STATIC / 'projectlist.js').read_text(encoding='utf-8')
    assert ' style=' not in listing and '.style.' not in listing and 'Needs attention' in listing
    css = (STATIC / 'projects.css').read_text(encoding='utf-8')
    assert '#' not in ''.join(line.split('{', 1)[-1] for line in css.splitlines() if not line.startswith('/*'))   # colours come from tokens.css
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert html.index('/static/projectlist.js') < html.index('/static/projectpage.js') and '/static/projects.css' in html
