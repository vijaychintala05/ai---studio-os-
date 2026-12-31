"""Projects, tasks, time and people fixes from the 172-problem walk (fictional data only)."""
import datetime as dt
import uuid

from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import Audit, Project, SessionLocal, Task, User
from studioos.schedule_core import load_key
from tests.conftest import write
from tests.test_fix172_money import approve, ask
from tests.test_people_phase1 import propose, staff


def _project(name='Fictional Flat', **extra):
    with SessionLocal() as db:
        p = Project(name=name, **extra)
        db.add(p)
        db.commit()
        return p.id


def _task(pid, title='Fictional drawing', **extra):
    with SessionLocal() as db:
        t = Task(title=title, project_id=pid, **extra)
        if pid and hasattr(t, 'project'):
            t.project = db.get(Project, pid).name
        db.add(t)
        db.commit()
        return t.id


def test_two_people_editing_one_task_do_not_wipe_each_other(admin):
    boss, _ = staff(admin, 'fict.boss', 'manager')
    tid = _task(_project())
    send = lambda who, notes, token='ask': who.patch(f'/api/tasks/{tid}', json={'description': notes, 'seen': {'description': ''}, 'direct_save': True},
                                                     headers={'X-CSRF-Token': who.cookies.get('studioos_csrf', ''), 'X-StudioOS-Checks': token})
    first = send(boss, 'Fictional note from the manager')
    assert first.status_code == 200, first.text
    if not first.json().get('direct_saved') and not first.json().get('applied'):
        approve(admin, first)
    second = send(admin, 'Fictional note from the owner')
    assert second.status_code == 409 and 'Fictional note from the manager' in second.json()['detail'], second.text
    assert send(admin, 'Fictional note from the owner', second.json()['check_token']).status_code == 200


def test_work_is_not_given_to_somebody_who_left_or_does_not_exist(admin):
    pid = _project()
    gone, gone_id = staff(admin, 'fict.gone', 'architect')
    with SessionLocal() as db:
        db.get(User, gone_id).active = False
        db.commit()
    send = lambda who, token='ask': admin.post('/api/tasks', json={'title': 'Fictional task', 'project': 'Fictional Flat', 'project_id': pid, 'assignee': who},
                                               headers={'X-CSRF-Token': admin.cookies.get('studioos_csrf', ''), 'X-StudioOS-Checks': token})
    left = send('Fict.Gone')
    assert left.status_code in (400, 422) and 'has left' in left.text, left.text
    nobody = send('Nobody Real')
    assert nobody.status_code == 409 and 'Nobody in StudioOS is called Nobody Real' in nobody.json()['detail'], nobody.text


def test_a_milestone_is_added_once_and_a_holiday_waits_once(admin):
    pid = _project()
    boss, _ = staff(admin, 'fict.boss', 'manager')
    data = {'date': '2027-08-15', 'name': 'Independence Day'}
    first = propose(boss, 'holiday_add', data, url='/api/time/propose')
    assert first.status_code == 200, first.text
    if not first.json().get('direct_saved'):
        again = propose(boss, 'holiday_add', data, url='/api/time/propose')
        assert again.status_code in (400, 422) and 'already waiting' in again.text, again.text
    step = {'project_id': pid, 'title': 'Fictional handover', 'phase': 'Design', 'target_date': '2027-02-01'}
    assert write(boss, 'post', '/api/work-mgmt/milestones', step).status_code == 200
    twice = write(boss, 'post', '/api/work-mgmt/milestones', {**step, 'title': 'fictional  handover'})
    assert twice.status_code == 422 and 'already has a milestone' in twice.json()['detail']
    assert write(boss, 'post', '/api/work-mgmt/milestones', {**step, 'target_date': '2027-03-01'}).status_code == 200
    from studioos.send_checks import refuse_repeat
    from studioos.work_models import ProjectStage
    with SessionLocal() as db:
        db.add(ProjectStage(project_id=pid, name='Site handover'))
        db.commit()
        try:
            refuse_repeat(db, 'work_stage', {'project_id': pid, 'name': 'site handover '})
        except ValueError as ex:
            assert 'already has a milestone' in str(ex)
        else:
            raise AssertionError('a second milestone of one name went through')


def test_leave_time_and_attendance_have_one_place(admin):
    for kind, words in (('leave_request', 'People, Leave'), ('attendance_entry', 'People, Attendance'), ('timesheet_entry', 'My time'),
                        ('employee_profile', 'kept in People')):
        from studioos.send_checks import refuse_repeat
        with SessionLocal() as db:
            try:
                refuse_repeat(db, 'metadata_record', {'type_key': kind, 'values': {'decision': 'Approved'}})
            except ValueError as ex:
                assert words in str(ex)
            else:
                raise AssertionError(kind)


def test_one_rule_says_how_busy_a_person_is():
    assert load_key(0, 40) == load_key(0, 40, 0)
    assert load_key(0, 40, 3) != load_key(0, 40, 0)       # tasks with no hours are not "free"
    assert load_key(50, 40) != load_key(20, 40)


def test_task_history_reads_in_words_and_names(admin):
    boss, _ = staff(admin, 'fict.boss', 'manager')
    pid = _project()
    r = write(admin, 'post', '/api/tasks', {'title': 'Fictional kitchen drawing', 'project': 'Fictional Flat', 'project_id': pid})
    assert r.status_code == 200, r.text
    if r.json().get('ticket_id') and not (r.json().get('applied') or r.json().get('direct_saved')):
        approve(admin, r)
    with SessionLocal() as db:
        tid = db.scalar(select(Task.id).where(Task.title == 'Fictional kitchen drawing'))
    r = write(boss, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'})
    assert r.status_code == 200, r.text
    if not r.json().get('applied'):
        approve(admin, r)
    from studioos.activity_words import task_history
    with SessionLocal() as db:
        rows = db.scalars(select(Audit).where(Audit.entity_type == 'task', Audit.entity_id == tid).order_by(Audit.id.desc())).all()
        said = [f"{x['actor']}: {x['description']}" for x in task_history(db, rows)]
    assert any('Made this task' in x for x in said) and any('Not started to Done' in x for x in said), said
    assert not any('update_task' in x or '#' in x for x in said), said


def test_a_full_name_after_the_at_sign_tells_that_person(admin):
    from studioos.task_controls import _extract_mentions
    people = [('Fictional Asha Rao', 'asha'), ('Fictional Asha', 'asha2')]
    assert _extract_mentions('@Fictional Asha Rao please check', people) == ['asha']
    assert _extract_mentions('@fictional asha, and @asha.', people) == ['asha2', 'asha']


def test_a_timer_goes_into_my_time_and_stops_with_its_task(admin):
    pid = _project()
    tid = _task(pid)
    boss, boss_id = staff(admin, 'fict.boss', 'manager')
    assert write(boss, 'post', '/api/time/timer/start', {'task_id': tid}).status_code == 200
    r = write(admin, 'post', f'/api/tasks/{tid}/transition', {'status': 'done'})
    assert r.status_code == 200, r.text
    if not r.json().get('applied'):
        approve(admin, r)
    from studioos.time_models import TimeEntry, TimerRun
    with SessionLocal() as db:
        assert db.scalar(select(TimerRun).where(TimerRun.stopped_at.is_(None), TimerRun.discarded.is_(False))) is None
        entry = db.scalar(select(TimeEntry).where(TimeEntry.user_id == boss_id))
        assert entry.task_id == tid and entry.source == 'timer'


def test_the_quick_time_button_keeps_the_daily_limit(admin):
    pid = _project()
    boss, _ = staff(admin, 'fict.boss', 'manager')
    tid = _task(pid)
    seen = []
    for _ in range(8):
        r = write(boss, 'patch', f'/api/tasks/{tid}', {'add_time_minutes': 120, 'direct_save': True})
        seen.append((r.status_code, r.text[:200]))
        if r.status_code != 200:
            break
    assert seen[-1][0] in (400, 422) and 'daily limit' in seen[-1][1], seen


def test_a_scope_change_price_is_known_once_it_is_in_the_contract(admin):
    from studioos.project_delivery import scope_in_contract
    pid = _project(contract_value_paise=10_000_000) if hasattr(Project, 'contract_value_paise') else _project()
    from studioos.db import ApprovalTicket, ApprovalTicketItem, ChatSession
    with SessionLocal() as db:
        me = db.scalar(select(User.id))
        for summary, status in (('Scope change #12 price 1: Fictional extra wardrobe', 'needs_review'), ('Scope change #13 price 2: Fictional door', 'committed'),
                                ('Scope change #14 price 1: Refused', 'rejected')):
            chat = ChatSession(id=str(uuid.uuid4()), user_id=me, pending=None)
            db.add(chat)
            db.flush()
            t = ApprovalTicket(session_id=chat.id, summary=summary, status=status, submitter_id=me)
            db.add(t)
            db.flush()
            db.add(ApprovalTicketItem(ticket_id=t.id, item_type='update_project', after_data={'id': pid}, status='pending'))
        db.flush()
        assert scope_in_contract(db, pid) == {'12:1': 'waiting', '13:2': 'added'}
        db.rollback()


def test_home_gives_a_new_owner_the_first_steps_until_they_are_done(admin):
    steps = admin.get('/api/home').json().get('first_steps')
    assert steps == {'company': False, 'accounts': False, 'opening': False, 'project': False, 'people': False}
    boss, _ = staff(admin, 'fict.boss', 'manager')
    assert 'first_steps' not in boss.get('/api/home').json()
    from tests.test_zoho_bookkeeping import _setup_with_chart
    _setup_with_chart(admin)
    assert 'first_steps' not in admin.get('/api/home').json()


def test_settings_history_names_the_setting_and_its_new_value(admin):
    r = write(admin, 'post', '/api/time/propose', {'kind': 'time_setting', 'data': {'key': 'time_daily_limit_minutes', 'value': 600}})
    assert r.status_code == 200, r.text
    if not (r.json().get('applied') or r.json().get('direct_saved')):
        approve(admin, r)
    rows = admin.get('/api/settings/all/history').json()
    assert any('The most time a day: 10 h' in str(x) for x in rows), rows


def test_chat_history_leaves_out_forms(admin):
    pid = _project()
    write(admin, 'post', '/api/tasks', {'title': 'Fictional form task', 'project': 'Fictional Flat', 'project_id': pid})
    listed = admin.get('/api/chat/sessions').json()
    listed = listed if isinstance(listed, list) else listed.get('sessions')
    assert listed == []


def test_the_change_counter_moves_when_somebody_saves(admin):
    boss, _ = staff(admin, 'fict.boss', 'manager')
    before = boss.get('/api/changes').json()
    pid = _project()
    r = write(admin, 'post', '/api/tasks', {'title': 'Fictional new task', 'project': 'Fictional Flat', 'project_id': pid})
    assert r.status_code == 200 and boss.get('/api/changes').json() != before


def test_closing_a_job_with_work_left_asks_first(admin):
    from studioos.send_checks import closing_questions
    pid = _project()
    _task(pid)
    with SessionLocal() as db:
        said = ' '.join(closing_questions(db, db.get(Project, pid), 'Handover and closure'))
    assert 'task' in said


def test_old_time_and_long_past_dates_are_questions(admin):
    from studioos.send_checks import questions
    old = (local_today() - dt.timedelta(days=500)).isoformat()
    with SessionLocal() as db:
        assert questions(db, 'time_log', {'work_date': old, 'minutes': 60})
        assert not questions(db, 'time_log', {'work_date': local_today().isoformat(), 'minutes': 60})


def test_the_activity_log_reads_in_plain_words():
    from types import SimpleNamespace as Row
    from studioos.activity_words import _plain_audit
    names = {'fxstaff03': 'Fictional Asha', 'fxstaff12': 'Fictional Ravi'}
    said = lambda text, action='x': _plain_audit(Row(action=action, description=text), None, names)
    assert said('Change request #225, item #228: Fictional Asha: Loss of pay from 2026-11-01 to 2026-11-30 (25 days)') == (
        'Fictional Asha: Loss of pay from 1 Nov 2026 to 30 Nov 2026 (25 days)')
    assert said('Posted client receipt UTRT3 (journal #24)') == 'Posted client receipt UTRT3'
    assert said("Members of Fictional Site 09: added ['fxstaff03'], removed []") == 'Members of Fictional Site 09: added Fictional Asha, removed nobody'
    assert said('Deactivated fxstaff12: Left the firm') == 'Deactivated Fictional Ravi: Left the firm'
    assert said('Set project budget to ₹118,400.00 from invoice INV/26-27/002') == 'Set project budget to ₹1,18,400 from invoice INV/26-27/002'
    assert said('Ticket #188 applied metadata_record', 'universal_metadata_record') == 'Saved: Record'


def test_quick_time_reads_as_time_in_a_tasks_history():
    from types import SimpleNamespace as Row
    from studioos.activity_words import _task_change
    before = {'id': 1, 'title': 'Fictional drawing', 'status': 'open'}
    assert _task_change(Row(item_type='update_task', before_data=before, after_data={**before, 'add_time_minutes': 120})) == 'Added 2 h of time'
    assert _task_change(Row(item_type='update_task', before_data=before, after_data={**before, 'status': 'done'})) == 'Status: Not started to Done'


def test_every_way_to_mark_a_task_blocked_asks_what_stops_it():
    import pathlib
    static = pathlib.Path('studioos/static')
    board, panel = (static / 'taskboard.js').read_text(), (static / 'taskpanel.js').read_text()
    asks = panel[panel.index('function tpAskBlocked'):][:300]
    assert "initial: ''" in asks, 'without a starting value the question has no box to answer in'
    assert "nextStatus === 'blocked' ? await tpAskBlocked()" in board and 'await tpAskBlocked()' in panel


def test_a_saved_project_can_be_opened_from_its_message(admin):
    """The message looks for the same field the server sends, so the button is really there."""
    import pathlib
    ticket = write(admin, 'post', '/api/projects', {'name': 'Fictional Attic', 'stage': 'Enquiry'}).json()['ticket_id']
    saved = write(admin, 'post', f'/api/tickets/{ticket}/approve-and-save').json()
    assert [r['type'] for r in saved['committed_records'] if r['id']] == ['project']
    assert "row.type==='project'" in pathlib.Path('studioos/static/app.js').read_text()


def test_a_request_opens_wherever_its_button_stands():
    import pathlib
    app = pathlib.Path('studioos/static/app.js').read_text()
    assert "fromHome=!['tickets','approvals'].includes(state.view)" in app, 'Review did nothing on Files to sort'
