"""Problems 350 to 359: pasted phone numbers, drawings to site, snag notices, tasks outside the project, rules that fill the Inbox,
off-track projects, handover and client sign-in codes. Fictional data only."""
import datetime as dt
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from studioos import business_notices as B
from studioos.db import ApprovalTicket, FlexibleRecord, NotificationEvent, Project, SessionLocal

from .conftest import write
from .test_client_sign_in_page import _page
from .test_intake_document_files import _up, propose, save as keep
from .test_sitework import drawings, home, ok, photo, report_snag, save, sheet_pdf, site, staff, use      # noqa: F401 (fixtures)

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
TODAY = dt.date(2026, 12, 20)
PASTED = ['9848033001', '919848033001', '+91 98480 33001', '+91-98480-33001', '09848033001', '(98480) 33001', '\u202a+91 98480 33001\u202c', '98480\u00a033001', '98480\u201333001']


def test_a_phone_number_is_read_however_it_was_pasted():
    from studioos.validators import phone_digits
    assert {phone_digits(p) for p in PASTED} == {'9848033001'}
    assert [phone_digits(p) for p in ('984803300', '12345', '98480330011', '1848033001', '9848033001 ext 4', '')] == [None] * 6


@pytest.mark.skipif(not shutil.which('node'), reason='node is not installed')
def test_the_phone_box_reads_a_pasted_number_the_same_way_and_never_cuts_it():
    import json
    source = (STATIC / 'books.js').read_text(encoding='utf-8')
    code = re.search(r'^function phoneDigits\(.*?^}', (STATIC / 'format.js').read_text(encoding='utf-8'), re.S | re.M)[0]
    tries = [*PASTED, '984803300', '98480330011', '1848033001', 'call me']
    out = subprocess.run(['node', '-e', f'{code}\nconsole.log(JSON.stringify({json.dumps(tries)}.map(phoneDigits)))'], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == ['9848033001'] * len(PASTED) + [''] * 4
    box = next(line for line in source.splitlines() if "{name: 'phone'" in line)
    assert 'maxlength="10"' not in box and 'data-phone' in box


def test_a_drawing_with_a_file_reaches_the_site_screen_and_a_revision_can_be_ended(drawings):       # noqa: F811
    d, admin, pid = drawings, drawings['admin'], drawings['pid']
    sent = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'B-1', 'title': 'Loft', 'send_for_revision': True,
                                                          'revision_assignee_id': d['mgr_id'], 'document_id': _doc(admin, pid, 'b1', 40)}).json()['drawing']
    assert use(d['mgr'], d, sent['id']).status_code == 422                      # sent back for changes
    done = write(admin, 'patch', f"/api/work-mgmt/drawings/{sent['id']}", {'status': 'approved'}).json()['drawing']
    assert (done['status'], done['send_for_revision'], done['revision_assignee_id']) == ('approved', False, None)
    ok(use(d['mgr'], d, sent['id']))
    plain = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'B-2', 'title': 'Stair'}).json()['drawing']
    changed = write(admin, 'patch', f"/api/work-mgmt/drawings/{plain['id']}", {'document_id': _doc(admin, pid, 'b2', 60)})
    assert changed.status_code == 200 and changed.json()['drawing']['file_href']
    ok(use(d['mgr'], d, plain['id']))


def _doc(admin, pid, name, x):
    upload = _up(admin, f'{name}.pdf', sheet_pdf(x, 1)).json()
    return keep(admin, propose(admin, 'intake_file_accept', {'intake_id': upload['id'], 'name': f'{name}.pdf', 'project_id': pid}))['id']


def test_a_designer_sends_the_revised_drawing_from_my_work(drawings):       # noqa: F811
    d, admin, pid = drawings, drawings['admin'], drawings['pid']
    arch, arch_id = staff(admin, 'arch.revise', 'architect')
    other, other_id = staff(admin, 'arch.other', 'architect')
    try:
        assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [d['sup_id'], arch_id, other_id]}).status_code == 200
        old = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'C-7', 'title': 'Kitchen', 'revision': 'R0', 'send_for_revision': True,
                                                             'revision_assignee_id': arch_id, 'document_id': _doc(admin, pid, 'c7', 80)}).json()['drawing']
        mine = lambda: [i for i in arch.get('/api/my-work?section=assigned').json()['items'] if i['work_type'] == 'drawing_revision']      # noqa: E731
        assert mine()[0]['source']['revision'] == 'R0' and mine()[0]['source']['sent_in'] is False

        def send(client, revision, seed):
            upload = _up(client, f'{revision}-{seed}.pdf', sheet_pdf(seed, 1)).json()
            return write(client, 'post', '/api/universal/proposals', {'kind': 'intake_file_accept', 'evidence': 'Revised file', 'data': {
                'intake_id': upload['id'], 'name': 'kitchen-r1.pdf', 'project_id': pid, 'drawing_id': old['id'], 'revision': revision}})
        assert 'already has R0' in send(arch, 'R0', 81).text
        assert 'not sent to you' in send(other, 'R1', 82).text
        asked = send(arch, 'R1', 83)
        assert asked.status_code == 200, asked.text
        assert mine()[0]['source']['sent_in'] is True
        ticket = admin.get(f"/api/tickets/{asked.json()['ticket_id']}").json()
        facts = {f['label']: f['value'] for f in ticket['items'][0]['facts']}
        assert facts['Revised drawing'] == 'C-7 R1, Kitchen' and facts['Comes after'] == 'R0'
        keep(admin, asked.json())
        assert mine() == []
        rows = {r['revision']: r for r in admin.get(f'/api/work-mgmt/drawings?project_id={pid}').json()['drawings'] if r['drawing_no'] == 'C-7'}
        assert rows['R1']['status'] == 'in_review' and rows['R1']['document_id'] and rows['R0']['send_for_revision'] is False
        ok(use(d['mgr'], d, rows['R1']['id']))
        assert 'no longer waiting' in send(arch, 'R2', 84).text
    finally:
        arch.close()
        other.close()


def _notices():
    with SessionLocal() as db:
        B.snag_steps(db, TODAY)
        db.commit()
        again = B.snag_steps(db, TODAY)
        db.commit()
        assert again == 0                                                        # once each, however often the check runs
        return [(e.kind.split(':')[0], e.recipient_id, e.title, e.body, e.link) for e in db.scalars(select(NotificationEvent).where(
            NotificationEvent.kind.like('snag_%')).order_by(NotificationEvent.id))]


def test_people_are_told_when_a_snag_is_given_fixed_and_sent_back(site):       # noqa: F811
    sup, mgr, pid = site['sup'], site['mgr'], site['pid']
    own = report_snag(site)                                                      # reported for oneself: no notice
    assert _notices() == []
    rid = ok(save(mgr, 'snag', {'project_id': pid, 'title': 'Loose hinge', 'severity': 'High', 'owner': site['sup_id']}))
    got = _notices()
    assert got == [('snag_new', site['sup_id'], 'A snag was given to you', 'Loose hinge', f'/#/sitework/{pid}')]
    photo(sup, pid, 'snag', 31, owner_id=rid, slot='after')
    ok(save(sup, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'fixed'}))
    fixed = [n for n in _notices() if n[0] == 'snag_fixed']
    assert site['mgr_id'] in {n[1] for n in fixed} and site['sup_id'] not in {n[1] for n in fixed}
    ok(save(mgr, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'sent_back', 'note': 'Still loose'}))
    back = [n for n in _notices() if n[0] == 'snag_back']
    assert back == [('snag_back', site['sup_id'], 'A snag was sent back to you', 'Loose hinge: Still loose', f'/#/sitework/{pid}')]
    assert own != rid


def test_the_site_work_list_is_read_again_by_itself():
    fresh, page = ((STATIC / name).read_text(encoding='utf-8') for name in ('freshen.js', 'sitework.js'))
    assert re.search(r"state\.view === 'sitework'[^\n]*await swLoad\(\)", fresh)
    assert re.search(r"switchView = function \(view\) \{[^}]*view === 'sitework'[^}]*swLoad\(\)", page)


def test_giving_a_task_to_somebody_outside_the_project_asks_first(site):       # noqa: F811
    admin, name = site['admin'], 'sup.site'
    ask = lambda project, token='ask': admin.post('/api/tasks', headers={'X-CSRF-Token': admin.cookies.get('studioos_csrf'), 'X-StudioOS-Checks': token},  # noqa: E731
                                                  json={'project_id': project, 'title': 'Measure the lobby', 'assignee': name})
    first = ask(site['other'])
    assert first.status_code == 409, first.text
    assert 'not in the team of Cedar Hidden Site' in first.json()['check_first'][0]
    assert ask(site['other'], first.json()['check_token']).status_code == 200    # still possible, once read
    assert ask(site['pid']).status_code == 200


def _issue_rule(key='old_issues'):
    return {'key': key, 'type_key': 'work_issue', 'event': 'daily', 'condition': {'field': 'issue_status', 'op': 'eq', 'value': 'Open'},
            'message': 'Look at this issue', 'action': {'propose': 'open_task', 'title': 'Follow up: {title}', 'due_in_days': 3}}


def test_a_daily_rule_says_how_many_it_matches_and_leaves_one_request(site):       # noqa: F811
    from studioos import universal_engine as u
    admin, pid = site['admin'], site['pid']
    with SessionLocal() as db:
        before = db.scalar(select(func.count(ApprovalTicket.id)))
    for n in range(4):
        report_snag(site, title=f'Fictional gap {n}')
    from studioos.send_checks import questions
    with SessionLocal() as db:
        assert questions(db, 'metadata_workflow', _issue_rule()) == ['4 records match this rule today, so it will propose 4 changes the first time it runs, in 1 request in the Inbox.']
        before = db.scalar(select(func.count(ApprovalTicket.id)))
    keep(admin, propose(admin, 'metadata_workflow', _issue_rule()))
    with SessionLocal() as db:
        assert u.run_daily_rules(db, TODAY) == 4
        db.commit()
        made = db.scalars(select(ApprovalTicket).order_by(ApprovalTicket.id.desc()).limit(1)).one()
        assert db.scalar(select(func.count(ApprovalTicket.id))) == before + 2    # the rule itself and one request for the four
        ticket = made.id
    view = admin.get(f'/api/tickets/{ticket}').json()
    assert len(view['items']) == 4 and {i['status'] for i in view['items']} == {'pending'}
    assert write(site['sup'], 'post', f'/api/tickets/{ticket}/reject-all', {'note': ''}).status_code in (403, 404)
    gone = write(admin, 'post', f'/api/tickets/{ticket}/reject-all', {'note': 'Not needed'})
    assert gone.status_code == 200 and {i['status'] for i in gone.json()['items']} == {'rejected'}
    assert write(admin, 'post', f'/api/tickets/{ticket}/reject-all', {'note': ''}).status_code == 409
    assert pid


def test_an_off_track_update_is_what_home_and_the_projects_list_say(site):       # noqa: F811
    from studioos.rhythm_core import with_update
    admin, pid = site['admin'], site['pid']
    say = lambda health: write(admin, 'post', f'/api/projects/{pid}/updates', {'health': health, 'done': 'Fictional week'})      # noqa: E731
    row = lambda: next(p for p in admin.get('/api/projects/register').json()['projects'] if p['id'] == pid)                     # noqa: E731
    assert row()['status'] == 'on_track'
    assert say('off_track').status_code == 200
    assert row()['status'] == 'off_track'
    page = admin.get(f'/api/projects/{pid}/page').json()['health']
    assert page['status'] == 'off_track' and 'marked Off track on' in page['blocking']['reason']
    widget = next(w for w in admin.get('/api/home').json()['widgets'] if w['key'] == 'project_health')
    assert widget['critical'] == 1 and any(r['status'] == 'Off track' and r['tone'] == 'critical' for r in widget['rows'])
    say('on_track')
    assert row()['status'] == 'on_track'
    late = {'status': 'delayed', 'overdue': 1, 'open': 1, 'blocking': {'task_id': 5, 'title': 'x', 'reason': 'y'}}
    assert with_update(late, {'health': 'at_risk', 'day': '2026-12-20'}) is late and with_update(late, {'health': 'on_track', 'day': '2026-12-20'}) is late


def test_handover_is_still_work_and_completed_is_its_own_step(site):       # noqa: F811
    from studioos.send_checks import closing_questions
    admin, pid = site['admin'], site['pid']
    report_snag(site)

    def move(stage):
        r = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'data': {'id': pid, 'stage': stage}, 'evidence': 'Fictional stage move'})
        assert r.status_code == 200, r.text
        assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {'confirmed': []}).status_code == 200
    move('Handover and closure')
    data = admin.get('/api/projects/register').json()
    assert next(p for p in data['projects'] if p['id'] == pid)['closed'] is False and data['stages'][-1] == 'Completed'
    with SessionLocal() as db:
        assert '1 snag is still open.' in closing_questions(db, db.get(Project, pid), 'Completed')
        assert db.scalar(select(func.count(FlexibleRecord.id))) >= 1
    move('Completed')
    assert next(p for p in admin.get('/api/projects/register').json()['projects'] if p['id'] == pid)['closed'] is True


def test_the_client_page_does_not_promise_a_code_it_cannot_send(monkeypatch):
    from studioos import portal_sender
    out = _page({'studio': 'Fictional Studio', 'email': False, 'phone': False})
    assert 'send sign-in codes yet' in out['how'] and 'sign-in link' in out['how']
    for key in ('STUDIOOS_PORTAL_SMTP_HOST', 'STUDIOOS_PORTAL_SMTP_FROM', 'STUDIOOS_PORTAL_WEBHOOK_URL'):
        monkeypatch.delenv(key, raising=False)
    for names in ('off', 'smtp', 'webhook', 'smtp,webhook'):
        monkeypatch.setenv('STUDIOOS_PORTAL_SENDER', names)
        assert portal_sender.ready() == {'email': False, 'phone': False}, names
    monkeypatch.setenv('STUDIOOS_PORTAL_SMTP_HOST', 'mail.example.test')
    monkeypatch.setenv('STUDIOOS_PORTAL_SMTP_FROM', 'studio@example.test')
    assert portal_sender.ready() == {'email': True, 'phone': False}
    admin_page = (STATIC / 'portal_admin.js').read_text(encoding='utf-8')
    assert 'can’t get a sign-in code yet' in admin_page
