"""Projects round 3: task links, the task drawer, project files and people, team chat, project health, Plan and budget,
My time and the Drawings and milestones screen (fictional data only).

Each test names the problem it guards. The server tests start from a fresh database; the screen tests read the page
scripts, and run small pieces of them under node where that is enough."""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos import rhythm_core
from studioos.db import Document, Project, ProjectMember, SessionLocal, Task, User
from studioos.projectchat import PAGE, ProjectChatMessage
from studioos.task_panel import _clean_dependencies
from tests.conftest import approved_form, write

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
NODE = shutil.which('node')


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _node(script):
    if not NODE:
        pytest.skip('node is not installed')
    return subprocess.run([NODE, '-e', script], capture_output=True, text=True, check=True).stdout.strip()


def _fn(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


DAYTEXT = _fn(_js('app.js'), 'function dayText', '\n')


def _project(admin, name='Fictional Round Three Villa', **extra):
    r = approved_form(admin, 'post', '/api/projects', {'name': name, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _task(pid, title, **extra):
    with SessionLocal() as db:
        t = Task(project_id=pid, title=title, status=extra.pop('status', 'open'), **extra)
        db.add(t)
        db.commit()
        return t.id


def _delete_project(pid):
    with SessionLocal() as db:
        db.get(Project, pid).deleted_at = dt.datetime.now(dt.timezone.utc)
        db.commit()


# --- Task links (server) -----------------------------------------------------------------------------------------

def test_a_link_that_starts_too_early_is_explained_with_the_task_name_and_readable_dates(admin):
    p = _project(admin)
    first = _task(p['id'], 'Fictional slab pour', due_date='2026-12-20')
    with SessionLocal() as db, pytest.raises(ValueError) as err:
        _clean_dependencies(db, [{'predecessor_id': first, 'kind': 'hard'}], p['id'], start_date='2026-12-15')
    text = str(err.value)
    assert '"Fictional slab pour"' in text and '15 Dec 2026' in text and '20 Dec 2026' in text
    assert '2026-12-' not in text and 'hard dependency' not in text and '#' not in text


def test_link_errors_use_plain_words_not_ids_or_codes(admin):
    p = _project(admin)
    with SessionLocal() as db:
        with pytest.raises(ValueError) as gone:
            _clean_dependencies(db, [{'predecessor_id': 987654, 'kind': 'hard'}], p['id'])
        with pytest.raises(ValueError) as kind:
            _clean_dependencies(db, [{'predecessor_id': 1, 'kind': 'sideways'}], p['id'])
        with pytest.raises(ValueError) as bad:
            _clean_dependencies(db, [{'predecessor_id': 'x', 'kind': 'hard'}], p['id'])
    assert '#987654' not in str(gone.value) and 'not found' in str(gone.value)
    assert 'Blocks, Warning or Related' in str(kind.value)
    assert 'task ID' not in str(bad.value)


# --- Project health reasons ----------------------------------------------------------------------------------------

def test_project_health_reasons_show_readable_dates():
    today = dt.date(2026, 12, 13)
    late = rhythm_core.project_health([{'id': 1, 'title': 'Fictional tiling', 'due': '2026-12-01', 'status': 'open'}], [], today)
    assert late['blocking']['reason'] == 'overdue since 1 Dec 2026'
    links = [{'predecessor_id': 1, 'successor_id': 2, 'kind': 'hard'}]
    tasks = [{'id': 1, 'title': 'Fictional wiring', 'due': '2026-12-20', 'status': 'open'},
             {'id': 2, 'title': 'Fictional plaster', 'due': '2026-12-15', 'status': 'open'}]
    risk = rhythm_core.project_health(tasks, links, today)
    assert risk['status'] == 'at_risk' and risk['blocking']['reason'].startswith('due 15 Dec 2026 but waiting for')


# --- Project page: files, people, chat ----------------------------------------------------------------------------------

def test_project_files_report_how_many_there_are_in_all(admin):
    p = _project(admin)
    with SessionLocal() as db:
        for i in range(12):
            db.add(Document(project_id=p['id'], name=f'Fictional plan {i}.pdf', relative_path=f'fictional/r3/plan-{i}.pdf', doc_type='pdf'))
        db.commit()
    files = admin.get(f"/api/projects/{p['id']}/page").json()['data']['files']
    assert files['total'] == 12 and len(files['items']) < 12


def test_people_who_left_are_marked_and_listed_after_the_current_team(admin):
    p = _project(admin)
    with SessionLocal() as db:
        gone = User(username='fictional_left_r3', display_name='Aaron Fictional', role='architect', password_hash='x', active=False)
        here = User(username='fictional_here_r3', display_name='Zara Fictional', role='site_engineer', password_hash='x', active=True)
        db.add_all([gone, here])
        db.flush()
        db.add_all([ProjectMember(project_id=p['id'], user_id=gone.id), ProjectMember(project_id=p['id'], user_id=here.id)])
        db.commit()
    members = admin.get(f"/api/projects/{p['id']}/page").json()['data']['people']['members']
    names = [m['name'] for m in members]
    assert names.index('Zara Fictional') < names.index('Aaron Fictional')
    assert next(m for m in members if m['name'] == 'Aaron Fictional')['active'] is False


def test_team_chat_says_when_older_messages_are_not_shown(admin):
    p = _project(admin)
    assert admin.get(f"/api/projects/{p['id']}/chat").json()['older'] is False
    with SessionLocal() as db:
        uid = db.query(User).filter_by(username='admin').one().id
        db.add_all([ProjectChatMessage(project_id=p['id'], user_id=uid, author='Admin', body=f'Fictional note {i}') for i in range(PAGE + 1)])
        db.commit()
    chat = admin.get(f"/api/projects/{p['id']}/chat").json()
    assert chat['older'] is True and len(chat['messages']) == PAGE


# --- Drawings and milestones (server) -----------------------------------------------------------------------------------

def test_a_milestone_cannot_end_before_it_starts(admin):
    p = _project(admin)
    bad = write(admin, 'post', '/api/work-mgmt/milestones',
                {'project_id': p['id'], 'title': 'Fictional handover', 'start_date': '2026-12-20', 'target_date': '2026-12-10'})
    assert bad.status_code == 422 and 'cannot be before the start date' in bad.text
    ok = write(admin, 'post', '/api/work-mgmt/milestones',
               {'project_id': p['id'], 'title': 'Fictional handover', 'start_date': '2026-12-01', 'target_date': '2026-12-10'})
    assert ok.status_code == 200, ok.text
    mid = ok.json()['milestone']['id']
    moved = write(admin, 'patch', f'/api/work-mgmt/milestones/{mid}', {'target_date': '2026-11-20'})
    assert moved.status_code == 422


def test_work_lists_leave_out_deleted_projects(admin):
    live, gone = _project(admin, 'Fictional Live Villa'), _project(admin, 'Fictional Gone Villa')
    for p in (live, gone):
        assert write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': p['id'], 'title': 'Fictional frame'}).status_code == 200
        assert write(admin, 'post', '/api/work-mgmt/rfis', {'project_id': p['id'], 'rfi_no': 'RFI-1', 'title': 'Fictional door'}).status_code == 200
        _task(p['id'], 'Fictional task', due_date='2026-12-20')
    _delete_project(gone['id'])
    for url, key in (('/api/work-mgmt/milestones', 'milestones'), ('/api/work-mgmt/rfis', 'rfis'), ('/api/work-mgmt/tasks', 'tasks')):
        ids = {row['project_id'] for row in admin.get(url).json()[key]}
        assert live['id'] in ids and gone['id'] not in ids, url


def test_open_tasks_come_before_finished_ones_in_the_work_task_list(admin):
    p = _project(admin)
    _task(p['id'], 'Fictional done early', due_date='2026-11-01', status='done')
    _task(p['id'], 'Fictional still open', due_date='2026-12-01')
    titles = [t['title'] for t in admin.get('/api/work-mgmt/tasks').json()['tasks'] if t['project_id'] == p['id']]
    assert titles == ['Fictional still open', 'Fictional done early']


# --- Screens --------------------------------------------------------------------------------------------------------

def test_the_link_picker_leaves_out_the_task_itself_and_tasks_already_linked():
    src = _js('taskpanel.js')
    fn = _fn(src, '// tasks this one can wait for', 'function tpRoleLabel')
    out = _node('const tpState = {editTaskId: 2};' + fn + """
const d = {dependencies: [{predecessor_id: 3}], existing_dependencies: [{predecessor_id: 4}]};
console.log(JSON.stringify(tpDependencyChoices([{id: 1}, {id: 2}, {id: 3}, {id: 4}], d).map(t => t.id)));""")
    assert json.loads(out) == [1]


def test_the_task_form_names_link_kinds_and_dates_in_plain_words():
    src = _js('taskpanel.js')
    assert 'This milestone suggests ${esc(dayText(d.suggested_due_date))}' in src
    assert "' (due ' + esc(dayText(t.due_date)) + ')'" in src
    assert '(${esc(dep.kind)})' not in src and 'Blocks (hard)' not in src
    assert 'Already linked' in src and 'existing_dependencies' in src
    assert 'cannot be before hard dependency' not in src
    fn = _fn(src, '// how two tasks are linked', '// tasks this one can wait for')
    assert _node(fn + "console.log(['hard','soft','related'].map(tpDepKindLabel).join(','))") == 'Blocks,Warning,Related'


def test_the_task_drawer_shows_times_in_local_time_not_the_stored_clock():
    src = _js('taskpanel.js')
    drawer = _fn(src, 'async function openTaskDetailDrawer', 'const drawerHtml')
    assert ".slice(0, 16).replace('T', ' ')" not in drawer
    assert 'time(c.created_at)' in drawer and 'time(r.at)' in drawer and 'time(t.created_at)' in drawer


def test_project_files_open_and_point_to_documents():
    src = _js('projectpage.js')
    files = _fn(src, "if (key === 'files')", "if (key === 'people')")
    assert '/api/documents/${Number(f.id)}/file' in files and 'data-pp="all-files"' in files and 'of ${total} files' in files
    assert "state.docPick = String(state.pp.id); switchView('documents')" in src
    assert 'NAS' not in files


def test_project_people_use_role_words_and_mark_people_who_left():
    src = _js('projectpage.js')
    people = _fn(src, "if (key === 'people')", "return '';\n}")
    assert 'tpRoleLabel' in people and 'no longer active' in people and ".replace('_', ' ')" not in people


def test_snag_severity_reads_as_a_word_and_the_chat_says_when_it_is_cut():
    src = _js('projectpage.js')
    fn = _fn(src, '// a snag’s severity', 'function ppSection') if '// a snag’s severity' in src else _fn(src, "// a snag's severity", 'function ppSection')
    assert _node(fn + "console.log([ppSeverity('high'), ppSeverity(''), ppSeverity('CRITICAL')].join('|'))") == 'High|—|Critical'
    assert 'state.pp.chat.older' in src


def test_plan_and_budget_names_what_a_budget_covers_and_says_the_rule_plainly():
    src = _js('newwork.js')
    body = _fn(src, 'function nwPlanBody', 'function nwPlanForms')
    assert "x.scope + ' ' + (x.ref_id" not in body and 'Stage: ${stageName(x.ref_id)}' in body and 'Task: ${titleOf(x.ref_id)}' in body
    assert 'Rule: ${esc(b.breach_rule)}' not in body and 'open breach' not in body
    assert 'Spending past a budget shows a warning.' in body


def test_my_time_reads_dates_plainly_and_says_when_entries_are_cut():
    src = _js('newwork.js')
    assert 'r.overloaded_days.map(x => esc(dayText(x)))' in src
    assert 'Showing the latest 40 of ${entries.length} entries.' in src


def test_drawings_and_milestones_use_plain_words_dates_and_the_full_lists():
    src = _js('work_mgmt.js')
    words = _fn(src, '// status and role words people read', 'function wmStatusSelect')
    out = _node(DAYTEXT + '\nconst tpRoleLabel = r => ({site_engineer: "Site engineer"})[r] || r;\n' + words +
                "console.log([wmWord('issued_gfc'), wmWord('pending'), wmWord('sick'), wmRole('site_engineer'), wmDay('2026-12-05'), wmDay('')].join('|'))")
    assert out == 'Issued for construction|Waiting for approval|Sick leave|Site engineer|5 Dec 2026|—'
    assert "${esc(m.start_date || '—')}" not in src and "${esc(r.due_date || '—')}" not in src
    assert '${esc(l.from_date)} → ${esc(l.to_date)}' not in src and '(${esc(u.role)})' not in src
    assert 'boq_units' in src   # leave kinds moved to People, Leave in round 5: this screen no longer has a leave form
