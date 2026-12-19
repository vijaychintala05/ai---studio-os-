"""Projects round 4: My work, My time, Timesheets, Working time, new project setup, the budget drawer and the client
portal's approval buttons (fictional data only).

Each test names the problem it guards. The server tests start from a fresh database; the screen tests read the page
scripts, and run small pieces of them under node where that is enough."""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.db import SessionLocal, Task, User
from studioos.mywork_routes import collect_work_items
from studioos.time_models import TimeEntry, TimerRun
from studioos.work_models import TaskLink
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


APP = _js('app.js')
HELPERS = '\n'.join([_fn(APP, 'function inr', '\n'), _fn(APP, 'function dayText', '\n')])


def _project(admin, name='Fictional Round Four House'):
    r = approved_form(admin, 'post', '/api/projects', {'name': name})
    assert r.status_code == 200, r.text
    return r.json()


def _admin_user(db):
    return db.scalar(select(User).where(User.username == 'admin'))


# --- My work (server) ----------------------------------------------------------------------------------------------

def test_my_work_names_the_person_a_blocked_task_waits_on_not_their_username(admin):
    p = _project(admin)
    with SessionLocal() as db:
        db.add(User(username='fict.ravi', display_name='Ravi Fictional', role='architect', password_hash='x'))
        first = Task(project_id=p['id'], title='Fictional shop drawings', status='open', assignee='fict.ravi')
        second = Task(project_id=p['id'], title='Fictional cabinet install', status='open', assignee='admin')
        db.add_all([first, second])
        db.flush()
        db.add(TaskLink(predecessor_id=first.id, successor_id=second.id, kind='hard'))
        db.commit()
        items, _ = collect_work_items(db, _admin_user(db), dt.date(2026, 12, 13))
    mine = next(i for i in items if i['title'] == 'Fictional cabinet install')
    assert mine['blocked_by_labels'] == ["Ravi Fictional's 'Fictional shop drawings'"]
    assert mine['waiting_on'] == 'Ravi Fictional'
    assert 'fict.ravi' not in mine['next_action']


def test_a_timesheet_to_fix_reads_its_day_as_words(admin):
    with SessionLocal() as db:
        me = _admin_user(db)
        db.add(TimeEntry(user_id=me.id, activity='Fictional site visit', work_date='2026-12-07', minutes=60,
                         status='rejected', decision_reason='Wrong day for this visit'))
        db.commit()
        items, _ = collect_work_items(db, me, dt.date(2026, 12, 13))
    fix = next(i for i in items if i['id'].startswith('timesheet:'))
    assert fix['title'] == 'Fix rejected timesheet (7 Dec 2026)'


# --- Time rules (server) -------------------------------------------------------------------------------------------

def test_a_working_time_limit_out_of_range_is_named_as_the_screen_names_it(admin):
    r = write(admin, 'post', '/api/time/propose', {'kind': 'time_setting', 'data': {'key': 'time_daily_limit_minutes', 'value': 5}})
    assert r.status_code == 400
    # The Working time screen asks in hours now (it used to ask in minutes), so the message says hours as the screen does.
    assert r.json()['detail'] == 'The most time a day must be from 1 to 24 hours.'


def test_too_many_days_off_is_said_in_plain_words(admin):
    r = write(admin, 'post', '/api/time/propose', {'kind': 'time_setting', 'data': {'key': 'work_week_off', 'value': [0, 1, 2, 3]}})
    assert r.status_code == 400
    assert r.json()['detail'] == 'Choose up to three different weekly days off.'


def test_a_timer_left_on_overnight_says_how_to_get_out(admin):
    assert write(admin, 'post', '/api/time/timer/start', {'activity': 'Fictional drawing review'}).status_code == 200
    with SessionLocal() as db:
        run = db.scalar(select(TimerRun))
        run.started_at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=30)
        db.commit()
    r = write(admin, 'post', '/api/time/timer/stop')
    assert r.status_code == 400
    assert 'Discard the timer under My time, then add the time by hand.' in r.json()['detail']


def test_a_wrong_contract_status_is_explained_without_codes(admin):
    r = write(admin, 'post', '/api/projects', {'name': 'Fictional Contract Villa', 'contract_status': 'maybe'})
    assert r.status_code == 400
    detail = r.json()['detail']
    assert 'not decided yet, estimated, or finalised' in detail and 'not_decided' not in detail


# --- My time and Timesheets (screen) -------------------------------------------------------------------------------

TW = _js('timework.js')
TW_PURE = '\n'.join(line for line in TW.split('\n') if line.startswith(('const TW_', 'const twMins', 'const twTasks', 'const twTaskName',
                                                                          'const twOn', 'const twLeaveWord', 'const twHours')))
TW_MINUTES = _fn(TW, 'function twMinutes', '\n}\n') + '\n}\n'


def _tw(expr, tasks=()):
    script = 'const state = {tasks: %s};\nconst esc = s => String(s);\n%s\n%s\nconsole.log(JSON.stringify(%s));' % (
        json.dumps(list(tasks)), TW_PURE, TW_MINUTES, expr)
    return json.loads(_node(script))


def test_finished_tasks_are_not_offered_for_new_time():
    tasks = [{'id': 1, 'title': 'Open one', 'status': 'open'}, {'id': 2, 'title': 'Done one', 'status': 'done'},
             {'id': 3, 'title': 'Closed one', 'status': 'closed'}, {'id': 4, 'title': 'Dropped one', 'status': 'cancelled'}]
    assert _tw('twTasks().map(t => t.title)', tasks) == ['Open one']


def test_time_entries_name_the_task_not_its_number():
    tasks = [{'id': 7, 'title': 'Fictional facade drawing', 'status': 'open'}]
    assert _tw('[twOn({task_id: 7}), twOn({task_id: 99}), twOn({activity: "Site visit"})]', tasks) == [
        'Fictional facade drawing', 'Task 99', 'Site visit']


def test_hours_are_checked_in_hours_and_prefilled_in_hours():
    assert _tw('twMinutes("1.5")') == 90
    assert _tw('twHours(90)') == '1.5'
    with pytest.raises(subprocess.CalledProcessError) as err:
        _tw('twMinutes("30")')
    assert 'One entry can be at most 24 hours.' in err.value.stderr
    with pytest.raises(subprocess.CalledProcessError) as blank:
        _tw('twMinutes("")')
    assert 'Give the time in hours, for example 1.5.' in blank.value.stderr


def test_leave_kinds_read_as_words():
    assert _tw('["sick", "leave", "comp_off"].map(twLeaveWord)') == ['Sick', 'Leave', 'Comp off']


def test_a_rejected_entry_is_listed_so_it_can_be_fixed_and_its_hours_are_prefilled():
    panel = _fn(TW, 'function twMyPanels', '\n}\n')
    assert "e.status === 'draft' || e.status === 'rejected'" in panel
    assert "e.status === 'draft' ? gkButton('submit'" in panel          # only a draft can be submitted
    # Change opens the entry's own form with its date, hours and note filled in (walk round 1), not an hours-only prompt.
    assert "gkButton('edit', 'Change', `data-id=\"${Number(e.id)}\"`)" in panel and 'twEditForm(editing)' in panel
    edit = _fn(TW, 'function twEditForm', '\n}\n')
    assert "'text', twHours(e.minutes))" in edit and "'date', e.work_date" in edit and "e.note || ''" in edit


def test_time_and_leave_lists_show_readable_days_and_upcoming_leave_first():
    panel = _fn(TW, 'function twMyPanels', '\n}\n')
    assert 'esc(dayText(e.work_date))' in panel and 'esc(dayText(l.start_date))' in panel
    assert '[...ahead, ...past]' in panel and 'twLeaveWord(l.kind)' in panel
    settings = _fn(TW, 'function twSettingsView', '\n}\n')
    assert 'esc(dayText(h.date))' in settings and 'esc(dayText(r.effective_from))' in settings


def test_timesheets_let_the_owner_decide_on_their_own_time_and_show_totals():
    sheets = _fn(TW, 'function twSheetsView', '\n}\n')
    assert "e.user_id === state.user.id && state.user.role !== 'admin'" in sheets
    assert 'Nobody approves their own' not in sheets
    assert 'twOn(e)' in sheets and 'esc(dayText(e.work_date))' in sheets and 'totals[e.user_id]' in sheets and 'gkDecisionCards' in sheets


# --- My work (screen) ----------------------------------------------------------------------------------------------

MW = _js('mywork.js')


def test_done_items_say_when_they_were_finished():
    script = '\n'.join([
        'const state = {mywork: {data: {date: "2026-12-13"}}};',
        _fn(MW, 'function mwShortDate', '\n}\n') + '\n}',
        _fn(MW, 'function mwDoneDay', '\n}\n') + '\n}',
        _fn(MW, 'function mwWhen', '\n}\n') + '\n}',
        'console.log(JSON.stringify([mwWhen({status: "done", completed_at: "2026-12-10", due_date: "2026-12-01"}),'
        ' mwWhen({status: "open", due_date: "2026-12-13", overdue: false})]));',
    ])
    assert json.loads(_node(script)) == ['Done 10 Dec', 'Due today']


def test_a_first_load_that_fails_does_not_claim_an_older_list_is_shown():
    if not NODE:
        pytest.skip('node is not installed')
    from tests.test_mywork_ui import run_node

    got = run_node("""
        api = async () => { throw new Error('Fictional outage'); };
        await mwLoad();
        const firstFailure = myworkView();
        api = async () => ({items: [], counts: {}, needs_attention: []});
        await mwLoad();
        api = async () => { throw new Error('Fictional outage'); };
        await mwLoad();
        return {firstFailure, refreshFailure: myworkView()};
    """)
    assert 'Could not load your work.' in got['firstFailure']
    assert 'data-mw="refresh"' in got['firstFailure']
    assert 'Showing the last list that loaded.' not in got['firstFailure']
    assert 'Showing the last list that loaded.' in got['refreshFailure']


def test_recent_activity_says_when_and_the_status_filter_covers_every_state():
    assert '${h.created_at ? ` <small class="muted">${esc(time(h.created_at))}</small>` : \'\'}' in MW
    for key, label in (('open', 'Not started'), ('blocked', 'Blocked'), ('waiting', 'Waiting')):
        assert f"['{key}', '{label}']" in MW


# --- New project and the budget drawer (screen) --------------------------------------------------------------------

PP = _js('projectpanel.js')


def test_the_project_preview_shows_the_contract_value_in_rupees():
    script = HELPERS + '\n' + _fn(PP, 'function ppRupees', '\n}\n') + '\n}\n' + \
        'console.log(JSON.stringify([ppRupees("25,00,000"), ppRupees("2500000"), ppRupees("about 25 lakh"), ppRupees("")]));'
    assert json.loads(_node(script)) == ['₹25,00,000', '₹25,00,000', 'about 25 lakh', '']
    assert 'esc(ppRupees(d.contract_value)' in PP


def test_the_budget_drawer_shows_the_budget_the_choice_gives():
    fake = '''
const out = {textContent: ''};
function form(basis, pct) {
  return {querySelector: () => out, elements: {invoice_id: {selectedOptions: [{dataset: {pretax: '10000000'}}]},
          basis: {value: basis}, margin_bps_pct: {value: pct, disabled: false}}};
}
const r = [];
ppBudgetResult(form('after_target_margin', '20')); r.push(out.textContent);
ppBudgetResult(form('full_invoice', '20')); r.push(out.textContent);
ppBudgetResult(form('after_target_margin', '95')); r.push(out.textContent);
console.log(JSON.stringify(r));'''
    script = HELPERS + '\n' + _fn(PP, 'function ppBudgetResult', '\n}\n') + '\n}\n' + fake
    assert json.loads(_node(script)) == ['The project budget will be ₹80,000.', 'The project budget will be ₹1,00,000.',
                                         'Give a target margin from 0 to 90%.']
    assert 'esc(dayText(inv.invoice_date))' in PP


# --- Client portal (screen) ----------------------------------------------------------------------------------------

def test_an_approved_file_cannot_be_approved_again_and_an_empty_kind_shows_no_tag():
    portal = _js('portal.js')
    assert "if (a.state === 'approved') { approve.disabled = true;" in portal
    assert "b.disabled = b === approve && a.state === 'approved';" in portal
    assert "if (it.kind) row.appendChild(el('span', 'tag', it.kind));" in portal


def test_my_time_sends_leave_to_people_leave_requests():
    # Leave drafted under My time skipped People leave balances, the monthly limit and a manager's
    # approval, so the panel now points to People, Leave instead of recording leave itself.
    from tests.gk_harness import run as gk_run
    from tests.test_time_ui import SETUP
    if NODE is None:
        pytest.skip('node is not installed')
    got = gk_run(['timework.js'], SETUP + r"""
(async () => {
  const page = await settle(twMyPanels);
  const any = GK_SCREENS._any;
  let went = '';
  globalThis.switchView = v => { went = v; };
  await any.click.askLeave({dataset: {}});
  console.log(JSON.stringify({page, went, leaveSubmit: typeof any.submit.leave}));
})();
""")
    assert 'data-gk-click="askLeave"' in got['page'] and 'People, Leave' in got['page']
    assert 'data-gk-form="leave"' not in got['page']
    assert got['went'] == 'leave' and got['leaveSubmit'] == 'undefined'
