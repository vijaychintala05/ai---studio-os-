"""Email notices and private calendar links. Fictional people, projects and addresses only.

No real email is sent: every email goes to a fake sender or to the in-memory outbox (email_notices.OUTBOX).
Google is never contacted: the calendar link is read here with the test client.

Covers: email is off until the mail server is set up; each person's choice (off, important, all) is kept; a notice is
emailed once; quiet hours hold email too; amounts never reach a site engineer by email or calendar; a calendar link shows
only the person's own open tasks with due dates on projects they may see; a new link stops the old one; switching off
or an inactive person stops the link.
"""
import datetime as dt
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import calendar_feed, email_notices, improve_core, notifications
from studioos.db import CalendarFeed, NotificationEmail, SessionLocal, Task, User
from studioos.main import app
from studioos.security import hash_password
from .conftest import approved_form, write

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
PASSWORD = 'CobaltTest-Strong92!'


@pytest.fixture(autouse=True)
def _fresh(client):
    email_notices.OUTBOX.clear()
    yield
    email_notices.OUTBOX.clear()


def ist(hour, minute=0, day=4):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=IST).astimezone(dt.timezone.utc)


def person(db, username, role='architect', email='fictional@example.test', active=True):
    user = User(username=username, display_name=username.title(), role=role, password_hash=hash_password(PASSWORD),
                active=active, email=email)
    db.add(user)
    db.flush()
    return user


def outcome(db, event_id):
    row = db.get(NotificationEmail, event_id)
    return None if row is None else (row.sent, row.outcome)


# ------------------------------------------------------------------ email

def test_tests_never_use_the_real_mail_server():
    assert isinstance(email_notices.sender(), email_notices.MemorySender)


def test_nothing_is_emailed_or_recorded_until_the_mail_server_is_set_up():
    with SessionLocal() as db:
        u = person(db, 'fictional_off')
        (eid,) = notifications.send(db, [u.id], kind='t1', urgency='urgent', title='Site meeting moved', at=ist(11))
        db.commit()
        assert email_notices.deliver_due(db, mail=improve_core.NoSender(), at=ist(11, 5)) == 0
        assert outcome(db, eid) is None   # once mail is set up, a notice from the last day can still go out


def test_by_default_only_needs_action_and_urgent_are_emailed_and_only_once():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_default', email='asha@example.test')
        (normal,) = notifications.send(db, [u.id], kind='t1', urgency='normal', title='Holiday on Monday', at=ist(11))
        (urgent,) = notifications.send(db, [u.id], kind='t2', urgency='urgent', title='You have overdue tasks',
                                       body='Fix the false ceiling', link='/#tasks', at=ist(11))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, 5)) == 1
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, 10)) == 0   # never twice
        assert [m['to'] for m in mail.sent] == ['asha@example.test']
        assert mail.sent[0]['subject'] == '[StudioOS] Urgent: You have overdue tasks'
        assert 'Fix the false ceiling' in mail.sent[0]['text']
        assert outcome(db, normal) == (False, 'not wanted by email') and outcome(db, urgent) == (True, 'sent')


def test_each_person_chooses_off_or_every_notice():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        quiet, keen = person(db, 'fictional_quiet', email='quiet@example.test'), person(db, 'fictional_keen', email='keen@example.test')
        email_notices.set_mode(db, quiet, 'off')
        email_notices.set_mode(db, keen, 'all')
        with pytest.raises(ValueError):
            email_notices.set_mode(db, keen, 'sometimes')
        notifications.send(db, [quiet.id, keen.id], kind='t1', urgency='urgent', title='Data safety check', at=ist(11))
        notifications.send(db, [quiet.id, keen.id], kind='t2', urgency='normal', title='Holiday on Monday', at=ist(11))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, 5)) == 2
        assert {m['to'] for m in mail.sent} == {'keen@example.test'}
        assert email_notices.mode_for(db, keen.id) == 'all'


def test_people_without_an_email_address_or_inactive_get_nothing():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        none = person(db, 'fictional_noaddress', email='')
        bad = person(db, 'fictional_badaddress', email='not an address')
        (a,) = notifications.send(db, [none.id], kind='t1', urgency='urgent', title='Data safety check', at=ist(11))
        (b,) = notifications.send(db, [bad.id], kind='t1', urgency='urgent', title='Data safety check', at=ist(11))
        bad.active = False
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, 5)) == 0 and not mail.sent
        assert outcome(db, a) == (False, 'no email address') and outcome(db, b) == (False, 'person not active')


def test_amounts_reach_money_roles_only():
    mail = improve_core.FakeSender()
    body = 'Invoice INV-7 for Fictional Villa is 12 days late: Rs 48,500 due'
    with SessionLocal() as db:
        site = person(db, 'fictional_site', role='site_engineer', email='site@example.test')
        books = person(db, 'fictional_books', role='accounts', email='books@example.test')
        notifications.send(db, [site.id, books.id], kind='t1', urgency='urgent', title='An invoice is past due', body=body, at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    texts = {m['to']: m['text'] for m in mail.sent}
    assert 'Rs 48,500' in texts['books@example.test']
    assert '48,500' not in texts['site@example.test'] and 'Rs' not in texts['site@example.test']
    assert 'Open StudioOS to see the details.' in texts['site@example.test']


def test_quiet_hours_hold_email_until_the_morning():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_night', email='night@example.test')
        (eid,) = notifications.send(db, [u.id], kind='t1', urgency='needs_action', title='Please check the plan', at=ist(23, 0, day=4))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(23, 30, day=4)) == 0 and outcome(db, eid) is None
        assert email_notices.deliver_due(db, mail=mail, at=ist(7, 5, day=5)) == 1


def test_a_notice_older_than_a_day_is_never_emailed_late():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_late', email='late@example.test')
        notifications.send(db, [u.id], kind='t1', urgency='urgent', title='Data safety check', at=ist(11, day=1))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, day=4)) == 0 and not mail.sent


def test_a_mail_server_failure_is_recorded_and_does_not_stop_the_scheduler():
    with SessionLocal() as db:
        u = person(db, 'fictional_fail', email='fail@example.test')
        (eid,) = notifications.send(db, [u.id], kind='t1', urgency='urgent', title='Data safety check', at=ist(11))
        db.commit()
        assert email_notices.deliver_due(db, mail=improve_core.FakeSender(ok=False), at=ist(11, 5)) == 0
        assert outcome(db, eid) == (False, 'could not send')


def test_the_email_links_to_the_app_only_with_a_safe_address(monkeypatch):
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://app.example.test/')
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_link', email='link@example.test')
        notifications.send(db, [u.id], kind='t1', urgency='urgent', title='A task is given to you', link='/#tasks', at=ist(11))
        notifications.send(db, [u.id], kind='t2', urgency='urgent', title='Another task', link='//evil.example/x', at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    assert 'Open StudioOS: https://app.example.test/#tasks' in mail.sent[0]['text']
    assert 'evil.example' not in mail.sent[1]['text'] and 'Open StudioOS: https://app.example.test/' in mail.sent[1]['text']
    monkeypatch.setenv('STUDIOOS_APP_URL', 'javascript:alert(1)')
    assert email_notices.app_url() == ''


def test_email_choice_and_test_email_through_the_app(admin):
    r = admin.get('/api/notifications/email')
    assert r.status_code == 200 and r.json()['mode'] == 'important' and r.json()['configured'] is True
    assert r.json()['has_email'] is False
    assert write(admin, 'post', '/api/notifications/email/test').status_code == 400   # no address on the account yet
    assert write(admin, 'put', '/api/notifications/email', {'mode': 'sometimes'}).status_code == 400
    r = write(admin, 'put', '/api/notifications/email', {'mode': 'all'})
    assert r.status_code == 200 and r.json()['mode'] == 'all'
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == 'admin')).email = 'owner@example.test'
        db.commit()
    r = write(admin, 'post', '/api/notifications/email/test')
    assert r.status_code == 200, r.text
    assert [m['to'] for m in email_notices.OUTBOX] == ['owner@example.test']


def test_email_settings_need_a_signed_in_person(client):
    assert client.get('/api/notifications/email').status_code == 401
    assert client.get('/api/notifications/calendar').status_code == 401


# ------------------------------------------------------------------ calendar

def _member(admin, username, role):
    r = write(admin, 'post', '/api/users', {'username': username, 'display_name': username.title(), 'role': role, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c, r.json()['id']


def _token(url):
    return re.search(r'/cal/([A-Za-z0-9_-]+)\.ics$', url).group(1)


def test_a_calendar_link_shows_only_my_open_dated_tasks_on_projects_i_may_see(admin):
    site, sid = _member(admin, 'site.cal', 'site_engineer')
    try:
        mine = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Lake House'}).json()
        other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hill Villa'}).json()
        assert write(admin, 'put', f'/api/projects/{mine["id"]}/members', {'user_ids': [sid]}).status_code == 200
        today = dt.datetime.now(IST).date()
        with SessionLocal() as db:
            db.add_all([
                Task(project_id=mine['id'], title='Check tiling, bathroom 2', assignee='Site.Cal', due_date=(today + dt.timedelta(days=3)).isoformat()),
                Task(project_id=mine['id'], title='Collect Rs 25,000 advance', assignee='Site.Cal', due_date=today.isoformat()),
                Task(project_id=mine['id'], title='Fix the gate latch', assignee='Site.Cal', due_date=(today - dt.timedelta(days=2)).isoformat()),
                Task(project_id=mine['id'], title='Finished job', assignee='Site.Cal', due_date=today.isoformat(), status='done'),
                Task(project_id=mine['id'], title='No date yet', assignee='Site.Cal', due_date=''),
                Task(project_id=mine['id'], title='Someone else', assignee='Other Person', due_date=today.isoformat()),
                Task(project_id=other['id'], title='Hidden project work', assignee='Site.Cal', due_date=today.isoformat()),
            ])
            db.commit()
        assert site.get('/api/notifications/calendar').json()['on'] is False
        r = write(site, 'post', '/api/notifications/calendar/link')
        assert r.status_code == 200, r.text
        url = r.json()['url']
        reader = TestClient(app)   # Google cannot sign in: the link must work on its own
        feed = reader.get(f'/cal/{_token(url)}.ics')
        assert feed.status_code == 200 and feed.headers['content-type'].startswith('text/calendar')
        text = feed.text.replace('\r\n ', '')
        assert text.startswith('BEGIN:VCALENDAR') and text.rstrip().endswith('END:VCALENDAR')
        assert 'SUMMARY:Check tiling\\, bathroom 2' in text
        assert f'DTSTART;VALUE=DATE:{(today + dt.timedelta(days=3)).strftime("%Y%m%d")}' in text
        assert 'SUMMARY:Overdue: Fix the gate latch' in text
        assert 'in StudioOS\\nProject: Fictional Lake House\\nDue: ' in text and 'Status: open' in text
        for hidden in ('Finished job', 'No date yet', 'Someone else', 'Hidden project work', 'Fictional Hill Villa', '25,000', 'Rs '):
            assert hidden not in text, hidden
        assert text.count('BEGIN:VEVENT') == 3   # tiling, the hidden-amount task, the overdue one
        with SessionLocal() as db:
            row = db.get(CalendarFeed, sid)
            assert row.last_read_at is not None and _token(url) not in row.token_hash   # only a fingerprint is kept
    finally:
        site.close()


def test_a_new_link_stops_the_old_one_and_switching_off_stops_both(admin):
    site, sid = _member(admin, 'site.link', 'site_engineer')
    try:
        reader = TestClient(app)
        first = _token(write(site, 'post', '/api/notifications/calendar/link').json()['url'])
        second = _token(write(site, 'post', '/api/notifications/calendar/link').json()['url'])
        assert first != second
        assert reader.get(f'/cal/{first}.ics').status_code == 404
        assert reader.get(f'/cal/{second}.ics').status_code == 200
        assert site.get('/api/notifications/calendar').json()['on'] is True
        off = site.delete('/api/notifications/calendar', headers={'X-CSRF-Token': site.cookies.get('studioos_csrf', '')})
        assert off.json() == {'on': False, 'made_at': None}
        assert reader.get(f'/cal/{second}.ics').status_code == 404
        assert reader.get('/cal/short.ics').status_code == 404
    finally:
        site.close()


def test_an_inactive_persons_link_stops_working():
    with SessionLocal() as db:
        u = person(db, 'fictional_leaver')
        url = calendar_feed.make_link(db, u, 'https://app.example.test')['url']
        db.commit()
        token = _token(url)
        assert calendar_feed.user_for_token(db, token) is not None
        u.active = False
        db.commit()
        assert calendar_feed.user_for_token(db, token) is None


def test_long_lines_are_folded_and_text_is_escaped():
    line = 'SUMMARY:' + 'Kitchen; shutters, hinges\\ and handles ' * 4
    folded = calendar_feed._fold('SUMMARY:' + calendar_feed._escape('Kitchen; shutters, hinges\\ and handles ' * 4))
    assert all(len(part.encode()) <= 75 for part in folded.split('\r\n'))
    joined = folded.replace('\r\n ', '')
    assert '\\;' in joined and '\\,' in joined and '\\\\' in joined
    assert line  # the raw text above would break a calendar reader; the escaped one does not


def test_each_email_also_comes_as_a_card_that_loads_nothing_from_outside(monkeypatch):
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://app.example.test')
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_card', email='card@example.test')
        notifications.send(db, [u.id], kind='t1', urgency='urgent', title='You have overdue tasks <b>now</b>',
                           body='Fix shutter; Check <script>alert(1)</script> grout', link='/#tasks', at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    html = mail.sent[0]['html']
    assert html.startswith('<!DOCTYPE html>') and 'Urgent' in html and 'Open in StudioOS' in html
    assert '<script>' not in html and '&lt;script&gt;' in html and '<b>now</b>' not in html
    assert 'href="https://app.example.test/#tasks"' in html
    assert 'src=' not in html and 'url(' not in html and '<link' not in html and '<img' not in html
    assert html.count('href=') == 1   # the one button, nothing else to click
    assert '- Fix shutter' in mail.sent[0]['text']   # the plain-text version lists the same items


def test_a_site_engineer_sees_the_safe_tasks_and_only_the_money_ones_are_hidden():
    mail = improve_core.FakeSender()
    body = 'Check waterproofing; Pay tile vendor Rs 45,000 advance; Fix shutter; A; B and 3 more'
    with SessionLocal() as db:
        site = person(db, 'fictional_site2', role='site_engineer', email='site2@example.test')
        books = person(db, 'fictional_books2', role='accounts', email='books2@example.test')
        notifications.send(db, [site.id, books.id], kind='t1', urgency='needs_action', title='You have tasks due today',
                           body=body, at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    got = {m['to']: m for m in mail.sent}
    site_mail, books_mail = got['site2@example.test'], got['books2@example.test']
    for part in ('text', 'html'):
        assert 'Check waterproofing' in site_mail[part] and 'Fix shutter' in site_mail[part]
        assert '45,000' not in site_mail[part] and 'tile vendor' not in site_mail[part]
        assert 'and 4 more in StudioOS' in site_mail[part]          # 1 hidden + 3 only counted
        assert 'Rs 45,000' in books_mail[part] and 'and 3 more in StudioOS' in books_mail[part]
    assert 'Needs your action' in site_mail['html']


def test_the_card_has_no_button_without_a_safe_app_address(monkeypatch):
    monkeypatch.delenv('STUDIOOS_APP_URL', raising=False)
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_nobutton', email='nobutton@example.test')
        notifications.send(db, [u.id], kind='t1', urgency='normal', title='A draft is ready', at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=improve_core.FakeSender(), at=ist(11, 5))
        email_notices.set_mode(db, u, 'all')
        db.commit()
    with SessionLocal() as db:
        notifications.send(db, [u.id], kind='t2', urgency='normal', title='Another draft', at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 6))
    html = mail.sent[-1]['html']
    assert 'href=' not in html and 'Open StudioOS to see it.' in html and 'For your information' in html


def _task_notice_setup(db, suffix):
    from studioos.db import Project, ProjectMember
    site = person(db, f'fictional_ai_site{suffix}', role='site_engineer', email=f'aisite{suffix}@example.test')
    books = person(db, f'fictional_ai_books{suffix}', role='accounts', email=f'aibooks{suffix}@example.test')
    project = Project(name=f'Fictional Lotus Flat {suffix}')
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=site.id))
    day = '2026-12-04'
    water = Task(project_id=project.id, title='Check bathroom waterproofing', assignee=site.display_name, due_date=day, priority='high')
    money = Task(project_id=project.id, title='Pay tile vendor Rs 45,000 advance', assignee=site.display_name, due_date=day)
    release = Task(project_id=project.id, title='Release Rs 1,20,000 to carpenter', assignee=books.display_name, due_date=day)
    db.add_all([water, money, release])
    db.flush()
    for u in (site, books):
        notifications.send(db, [u.id], kind=f'task_today:{day}', urgency='needs_action', title='You have tasks due today',
                           body='(list)', link='/', at=ist(11))
    db.commit()
    return site, books, project, water, money, release


def test_a_task_email_carries_the_facts_an_assistant_needs(monkeypatch):
    import json, re
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://app.example.test')
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        site, books, project, water, money, release = _task_notice_setup(db, 'a')
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    got = {m['to']: m for m in mail.sent}
    s, b = got['aisitea@example.test'], got['aibooksa@example.test']
    assert s['subject'] == '[StudioOS] Needs your action: You have tasks due today'
    text = s['text']
    for line in (f'Task #{water.id}: Check bathroom waterproofing', f'  Project: {project.name}',
                 '  Due: 2026-12-04 (due today)', '  Status: open', '  Priority: high',
                 'What to do: Finish these tasks today', 'Notice: #', 'Urgency: Needs your action',
                 'More: 1 more in StudioOS'):
        assert line in text, line
    assert s['headers'] == {'X-StudioOS-Notice': s['headers']['X-StudioOS-Notice'], 'X-StudioOS-Type': 'task_today',
                            'X-StudioOS-Urgency': 'needs_action', 'X-StudioOS-Tasks': str(water.id)}
    data = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', s['html']).group(1))
    assert data['@type'] == 'EmailMessage' and data['potentialAction']['url'] == 'https://app.example.test/'
    assert [t['id'] for t in data['studioos']['tasks']] == [water.id] and data['studioos']['more_in_studioos'] == 1
    assert data['about'][0]['endTime'] == '2026-12-04'
    # the amount task never reaches the site engineer, in any part of the email
    for part in (s['text'], s['html'], json.dumps(s['headers'])):
        assert '45,000' not in part and 'tile vendor' not in part
    assert str(money.id) not in s['headers']['X-StudioOS-Tasks'].split(',')
    # the accounts person may see amounts
    assert 'Release Rs 1,20,000 to carpenter' in b['text'] and 'Rs 1,20,000' in b['html']


def test_the_data_block_cannot_break_out_of_the_email(monkeypatch):
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_ld', email='ld@example.test')
        notifications.send(db, [u.id], kind='t1', urgency='urgent', title='Bad </script><img src=x> title', at=ist(11))
        db.commit()
        email_notices.deliver_due(db, mail=mail, at=ist(11, 5))
    html = mail.sent[0]['html']
    assert html.count('</script>') == 1 and '<img' not in html and '\\u003c/script\\u003e' in html


def test_calendar_events_carry_the_task_facts_and_a_checked_link(monkeypatch):
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://app.example.test')
    with SessionLocal() as db:
        site, books, project, water, money, release = _task_notice_setup(db, 'c')
        text = calendar_feed.feed_text(db, site, dt.date(2026, 12, 5), base_url=email_notices.app_url()).replace('\r\n ', '')
    assert f'Task #{water.id} in StudioOS\\nProject: {project.name}\\nDue: 2026-12-04 (1 day late)' in text
    assert 'Priority: high' in text and f'Assigned to: {site.display_name}' in text and 'What to do: Finish it' in text
    assert 'CATEGORIES:StudioOS,Task,Overdue' in text
    assert 'URL:https://app.example.test/' in text
    assert '45,000' not in text and 'tile vendor' not in text
