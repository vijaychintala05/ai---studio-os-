"""Projects fixes, round 5: the task drawer, finishing reviewed work, quick time logs, the older Work screens,
the project page and My time. Fictional data only."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import SessionLocal, Task, User
from studioos.time_models import TimeEntry
from studioos.work_mgmt_models import LeaveRequest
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


def _project(admin, name='Fictional Round Five House'):
    r = approved_form(admin, 'post', '/api/projects', {'name': name})
    assert r.status_code == 200, r.text
    return r.json()


def _task(project_id, **extra):
    with SessionLocal() as db:
        t = Task(project_id=project_id, title=extra.pop('title', 'Fictional elevation drawing'), status='in_progress',
                 assignee='admin', **extra)
        db.add(t)
        db.commit()
        return t.id


# --- Finishing reviewed work (server) ------------------------------------------------------------------------------

def test_a_task_that_needs_review_cannot_be_marked_done_from_the_stepper_or_the_card(admin):
    p = _project(admin)
    tid = _task(p['id'], review_requirement='client')
    stepped = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'})
    assert stepped.status_code == 400
    assert "needs the client's approval before it is done. Send it for review instead." in stepped.json()['detail']
    card = write(admin, 'patch', f'/api/tasks/{tid}/complete')
    assert card.status_code == 400
    with SessionLocal() as db:
        assert db.get(Task, tid).status == 'in_progress'


def test_a_reviewed_task_is_finished_by_approving_the_review(admin):
    p = _project(admin, 'Fictional Round Five Review House')
    tid = _task(p['id'], review_requirement='internal', reviewer='Fictional Reviewer', title='Fictional kitchen layout')
    sent = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'in_review', 'evidence_url': 'https://example.com/fictional-layout.pdf'})
    assert sent.status_code == 200, sent.text
    with SessionLocal() as db:
        assert db.get(Task, tid).status == 'in_review'
    decided = write(admin, 'post', f'/api/tasks/{tid}/review-decision', {'decision': 'approve'})
    assert decided.status_code == 200, decided.text
    with SessionLocal() as db:
        assert db.get(Task, tid).status == 'done'


def test_a_task_without_a_review_can_still_be_marked_done(admin):
    p = _project(admin, 'Fictional Round Five Plain House')
    tid = _task(p['id'], review_requirement='none', title='Fictional site measure')
    assert write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'}).status_code == 200
    with SessionLocal() as db:
        assert db.get(Task, tid).status == 'done'


# --- Quick time log (server) ----------------------------------------------------------------------------------------

def test_a_quick_time_log_is_a_draft_in_my_time_on_the_firms_day(admin):
    p = _project(admin, 'Fictional Round Five Time House')
    tid = _task(p['id'], title='Fictional tile layout')
    r = write(admin, 'patch', f'/api/tasks/{tid}', {'add_time_minutes': 30, 'direct_save': True})
    assert r.status_code == 200, r.text
    assert r.json().get('direct_saved') is True
    with SessionLocal() as db:
        entry = db.scalar(select(TimeEntry).where(TimeEntry.task_id == tid))
        assert entry.status == 'draft'                       # submitted and approved like any other time
        assert entry.work_date == local_today().isoformat()
        assert entry.minutes == 30


# --- Older leave screen (server) -----------------------------------------------------------------------------------

def test_a_decided_leave_request_cannot_be_decided_again(admin):
    with SessionLocal() as db:
        db.add(User(username='fict.meera', display_name='Meera Fictional', role='architect', password_hash='x'))
        db.flush()
        uid = db.scalar(select(User.id).where(User.username == 'fict.meera'))
        row = LeaveRequest(user_id=uid, kind='leave', from_date='2026-12-20', to_date='2026-12-20', status='pending')
        db.add(row)
        db.commit()
        lid = row.id
    assert write(admin, 'patch', f'/api/work-mgmt/leave/{lid}', {'status': 'rejected'}).status_code == 200
    again = write(admin, 'patch', f'/api/work-mgmt/leave/{lid}', {'status': 'approved'})
    assert again.status_code == 409
    assert 'already been decided or cancelled' in again.json()['detail']
    with SessionLocal() as db:
        assert db.get(LeaveRequest, lid).status == 'rejected'


# --- Task drawer (screen) ------------------------------------------------------------------------------------------

TP = _js('taskpanel.js')


def _tp(expr):
    script = '\n'.join([_fn(TP, 'const TP_REVIEW_RULE_WORDS', 'function tpRenderPanel'), f'console.log(JSON.stringify({expr}));'])
    return json.loads(_node(script))


def test_the_task_drawer_reads_in_plain_words_and_hours():
    assert _tp('[tpHoursText(135), tpHoursText(45), tpHoursText(120)]') == ['2 h 15 min', '45 min', '2 h']
    assert _tp('[tpStageWords("client_pending"), tpStageWords("changes_requested")]') == ['Waiting for client approval', 'Changes requested']
    assert _tp('[TP_REVIEW_RULE_WORDS.internal_and_client, TP_VISIBILITY_WORDS.private]') == ['Internal review, then client approval', 'Only me']
    drawer = _fn(TP, 'async function openTaskDetailDrawer', '\n}\n')
    assert 'TP_REVIEW_RULE_WORDS[t.review_requirement' in drawer and 'TP_VISIBILITY_WORDS[t.visibility' in drawer
    assert 'tpHoursText(t.time_spent_minutes)' in drawer and "'Client approval' : 'Internal review'" in drawer and 'esc(r.stage)' not in drawer   # the history names the review, never the stored key
    assert "tpStageWords(t.review_stage || 'internal_pending')" in drawer


def test_the_reviewer_list_and_task_dates_read_as_words():
    assert 'TP_ROLE_LABELS[p.role]' in _fn(TP, 'function tpRenderReviewSection', '\n}\n')
    assert 'tpRenderPreview' not in TP              # the compact form is its own preview: each chip reads as words
    assert 'return dayText(iso);' in _fn(_js('compactform.js'), 'function fcDateWords', '\n}\n')


def test_quick_time_log_is_not_offered_on_finished_tasks_and_says_where_the_time_went():
    drawer = _fn(TP, 'async function openTaskDetailDrawer', '\n}\n')
    assert "!taskIsClosed(t)" in drawer   # app.js's one rule: the server's is_closed, else its finished-status list
    assert 'to My time for today as a draft. Submit it there for approval.' in TP


# --- Older Work screens ----------------------------------------------------------------------------------------------

WM = _js('work_mgmt.js')


def test_the_old_leave_section_sends_people_to_people_leave():
    tab = _fn(WM, 'function wmTasksLeaveTab', '\n}\n')
    assert 'data-wm-open-leave' in tab and 'People, Leave' in tab
    assert 'wmLeaveForm' not in WM and 'data-wm-leave=' not in WM
    assert "switchView('leave')" in WM


def test_overdue_rfis_are_flagged_and_quantities_are_tidy():
    script = '\n'.join(['const localTodayIso = () => "2026-12-13";', _fn(WM, 'function wmRfiLate', '\n}\n') + '\n}',
                        _fn(WM, 'function wmQty', '\n}\n') + '\n}',
                        'console.log(JSON.stringify([wmRfiLate({due_date: "2026-12-01", status: "open"}), wmRfiLate({due_date: "2026-12-01", status: "closed"}),'
                        ' wmRfiLate({due_date: "2026-12-20", status: "open"}), wmQty(0.1 + 0.2), wmQty(12)]));'])
    assert json.loads(_node(script)) == [True, False, False, '0.3', '12']
    tab = _fn(WM, 'function wmRfiBoqTab', '\n}\n')
    assert "r.kind === 'rfi' ? 'RFI' : 'Submittal'" in tab and 'toUpperCase' not in tab


# --- Project page --------------------------------------------------------------------------------------------------

PP = _js('projectpage.js')


def test_overdue_snags_and_an_overspent_budget_are_flagged():
    section = _fn(PP, 'function ppSection', '\nfunction ppContacts')
    assert "String(x.due) < localTodayIso() ? pill(dayText(x.due), 'critical')" in section
    assert 'Over the approved budget.' in section and 'Budget used' in section
    assert 'Client Sales Invoice' not in section and 'They count against the budget once you set it from an approved client invoice.' in section


# --- My time -------------------------------------------------------------------------------------------------------

NW = _js('newwork.js')


def test_my_time_lists_your_own_leave_in_words_and_says_drafts_are_not_submitted():
    view = _fn(NW, 'function nwTimeView', '\n}\n')
    assert 'Number(l.user_id) === Number(state.user?.id)' in view and 'NW_LEAVE_WORDS[l.kind]' in view
    assert "state.user?.role === 'admin' ? 'You can decide on your own time.'" in view
    assert 'Nobody approves their own time' not in NW
    assert "draft: 'Not submitted'" in NW


def test_the_workload_check_offers_known_people():
    script = '\n'.join(['const state = {users: [{display_name: "Fictional Asha", active: true}, {display_name: "Fictional Left", active: false}],'
                        ' tasks: [{assignee: "Fictional Bala"}, {assignee: "Fictional Asha"}, {assignee: ""}]};',
                        _fn(NW, 'function nwPeopleNames', '\n}\n') + '\n}', 'console.log(JSON.stringify(nwPeopleNames()));'])
    assert json.loads(_node(script)) == ['Fictional Asha', 'Fictional Bala']
    assert 'list="nwWorkloadPeople"' in _fn(NW, 'function nwWorkloadPanel', '\n}\n')
