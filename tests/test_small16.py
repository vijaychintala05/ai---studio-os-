"""Sixteen small points left over from the walk through the app: each one that lives on the server, plus the screens' own promises."""
from pathlib import Path

from sqlalchemy import select

from studioos.db import ApprovalTicket, ChatSession, ProjectMember, SessionLocal, User
from studioos.time_models import TimeEntry
from tests.conftest import write
from tests.test_fix172_work import _project
from tests.test_people_phase1 import staff

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _time(user_id, status='submitted'):
    with SessionLocal() as db:
        db.add(TimeEntry(user_id=user_id, work_date='2026-12-01', minutes=60, activity='Fictional visit', status=status))
        db.commit()


def test_the_inbox_counts_timesheets_the_person_may_decide_on(admin):
    boss, boss_id = staff(admin, 'fict.boss', 'manager')
    site, site_id = staff(admin, 'fict.site', 'site_engineer')
    _time(boss_id), _time(site_id), _time(site_id, 'draft')
    assert admin.get('/api/work-queue').json()['timesheets'] == 2            # the owner decides on everyone's
    assert boss.get('/api/work-queue').json()['timesheets'] == 1             # never on their own
    assert site.get('/api/work-queue').json()['timesheets'] == 0
    assert "sheets" in _js('nav.js')


def test_my_work_opens_for_those_who_decide_while_a_timesheet_waits(admin):
    # The day is kept as text; reading it as a date stopped My work, Home and the chat's alerts for the owner and managers.
    boss, _ = staff(admin, 'fict.boss', 'manager')
    _, site_id = staff(admin, 'fict.site', 'site_engineer')
    _time(site_id)
    for person in (admin, boss):
        for url in ('/api/my-work?section=approvals&period=all', '/api/my-work?section=assigned&work_type=snag', '/api/my-work/brief',
                    '/api/chat/alerts'):
            r = person.get(url)
            assert r.status_code == 200, (url, r.text)
        titles = [row['title'] for row in person.get('/api/my-work?section=approvals&period=all').json()['items']]
        assert 'Timesheet: Fict.Site (1 h on 1 Dec 2026)' in titles, titles


def test_a_rejected_request_is_finished_and_a_returned_one_is_still_work(admin):
    boss, _ = staff(admin, 'fict.boss', 'manager')

    def ask(name):
        r = write(boss, 'post', '/api/projects', {'name': name})
        assert r.status_code == 200, r.text
        return r.json()

    no, back, wait = ask('Fictional No'), ask('Fictional Back'), ask('Fictional Wait')
    assert write(admin, 'post', f"/api/tickets/items/{no['item_id']}/reject", {'note': 'Not this year'}).status_code == 200
    assert write(admin, 'post', f"/api/tickets/items/{back['item_id']}/return", {'note': 'Add the client'}).status_code == 200
    rows = {}

    def walk(node):
        if isinstance(node, dict):
            if str(node.get('id', '')).startswith('ticket:'):
                rows[node['id']] = node
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for section in ('assigned', 'approvals', 'waiting_blocked', 'done_recently'):
        walk(boss.get(f'/api/my-work?section={section}&period=all').json())
    rejected, returned, waiting = (rows[f"ticket:{t['ticket_id']}"] for t in (no, back, wait))
    assert rejected['status'] == 'done' and rejected['next_action'] == 'Rejected. Open it to read why.'
    assert returned['status'] == 'open' and returned['next_action'] == 'Fix and send again'
    assert waiting['status'] != 'done'


def test_a_person_page_lists_their_projects_for_the_owner_and_managers_only(admin):
    boss, _ = staff(admin, 'fict.boss', 'manager')
    viewer, viewer_id = staff(admin, 'fict.view', 'viewer')
    url = f'/api/people/{viewer_id}'
    assert admin.get(url).json()['projects'] == {'all': False, 'list': []}
    pid = _project('Fictional Loft')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [viewer_id]}).status_code == 200
    assert admin.get(url).json()['projects'] == {'all': False, 'list': [{'id': pid, 'name': 'Fictional Loft'}]}
    assert boss.get(url).json()['projects']['list'][0]['id'] == pid
    assert 'projects' not in viewer.get(url).json()
    with SessionLocal() as db:
        assert db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == pid)).all() == [viewer_id]


def test_request_numbers_run_on_after_one_that_was_not_saved(admin):
    first = write(admin, 'post', '/api/projects', {'name': 'Fictional One'}).json()['ticket_id']
    with SessionLocal() as db:                                               # a form that fails halfway keeps no number
        owner = db.scalar(select(User.id).where(User.role == 'admin'))
        chat = ChatSession(id='fictional-lost', title='Fictional lost', user_id=owner)
        db.add(chat)
        db.flush()
        lost = ApprovalTicket(session_id=chat.id, submitter_id=owner)
        db.add(lost)
        db.flush()
        assert lost.id == first + 1
        db.rollback()
    assert write(admin, 'post', '/api/projects', {'name': 'Fictional Two'}).json()['ticket_id'] == first + 1


def test_screens_keep_their_promises():
    assert "gkScreen('billsdue'" in _js('moneylists.js')                     # its own page, not a panel over Books
    assert 'toggle-due' not in _js('books.js')
    assert 'Saved, but not submitted yet. A manager sees it after you submit it.' in _js('timework.js')
    assert 'Tap the spot on the drawing where the pin goes.' in _js('project_ops.js')
    assert 'bfImportWhy' in _js('bankfeed.js')
    assert 'Nothing on your agenda today.' in _js('home.js')
    assert 'peOrgChart' in _js('people.js')
