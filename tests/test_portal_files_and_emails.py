"""Sharing files with a client: switching it on, seeing a picture first, and the emails and notices both sides get. Fictional data only."""
import datetime as dt

import pytest
from sqlalchemy import func, select

from studioos import business_notices, client_portal_mail, portal_sender
from studioos.client_portal_models import PortalActivity
from studioos.db import Audit, Document, NotificationEvent, SessionLocal, User, now
from studioos.security import hash_password

from .conftest import write
from .test_client_portal_chat import _say
from .test_client_portal_content import _deliverable, _doc, pack, real_file  # noqa: F401
from .test_client_portal_foundation import _host, _project, _setup, _sign_in, portal_client, portal_env  # noqa: F401

PNG = b'\x89PNG\r\n\x1a\nfictional-picture'
LATER = dt.timedelta(minutes=5)


@pytest.fixture(autouse=True)
def _mailbox():
    portal_sender.MAILBOX.clear()
    yield
    portal_sender.MAILBOX.clear()


def emailed(at=None):
    with SessionLocal() as db:
        return client_portal_mail.send_due(db, (at or now()) + LATER)


def notices():
    with SessionLocal() as db:
        business_notices.client_said(db, dt.date(2026, 12, 26))
        db.commit()
        return [(e.title, e.body, e.link) for e in db.scalars(select(NotificationEvent).where(
            NotificationEvent.kind.like('client_%')).order_by(NotificationEvent.id))]


def test_file_sharing_says_it_is_off_and_the_owner_switches_it_on_here(admin):
    pid, _ = _setup(admin)
    assert admin.get(f'/api/portal/{pid}/status').json()['files_ready'] is False
    body = {'title': 'Living room', 'kind': 'Render', 'file': _doc(pid), 'release': 'Final', 'shared_with_client': True}
    refused = write(admin, 'post', f'/api/portal/{pid}/deliverables', body)
    assert refused.status_code == 422 and 'Switch on file sharing' in refused.json()['detail']
    asked = write(admin, 'post', f'/api/portal/{pid}/files-on', {}).json()
    again = write(admin, 'post', f'/api/portal/{pid}/files-on', {}).json()
    assert asked['ready'] is False and again == {'ready': False, 'ticket_id': asked['ticket_id']}      # one request, however often it is pressed
    ticket = admin.get(f"/api/tickets/{asked['ticket_id']}").json()
    assert write(admin, 'post', f"/api/tickets/{ticket['id']}/approve-and-save", {}).status_code == 200
    assert admin.get(f'/api/portal/{pid}/status').json()['files_ready'] is True
    assert write(admin, 'post', f'/api/portal/{pid}/files-on', {}).json() == {'ready': True}
    assert write(admin, 'post', f'/api/portal/{pid}/deliverables', body).status_code == 200


def test_a_file_studioos_does_not_hold_is_named_not_hidden(admin):
    pid, _ = _setup(admin)
    held = _doc(pid, 'Kitchen.png')
    with SessionLocal() as db:
        db.add(Document(project_id=pid, name='On the office computer.pdf', relative_path='Villa/plans.pdf', doc_type='pdf', size_bytes=9))
        db.commit()
    got = admin.get(f'/api/portal/{pid}/documents').json()
    assert [d['id'] for d in got['documents']] == [held] and got['others'] == ['On the office computer.pdf']


def test_a_client_sees_a_picture_only_of_files_shared_with_them(admin, portal_client, pack, real_file):  # noqa: F811
    real_file.write_bytes(PNG)
    pid, _ = _setup(admin)
    other, _ = _setup(admin, name='Villa Two', slug='villa-two', phone='9123456780', email='ravi@example.test')
    mine, hidden = _deliverable(admin, pid, _doc(pid)), _deliverable(admin, pid, _doc(pid, n=2), 'Not shared', 'Final', False)
    theirs, plan = _deliverable(admin, other, _doc(other, n=3)), _deliverable(admin, pid, _doc(pid, 'Plan.pdf', n=4), 'Plan')
    path = '/portal-api/deliverables/{}/picture'
    assert portal_client.get(path.format(mine), headers=_host('villa-one')).status_code == 401      # signed out
    _sign_in(portal_client, 'villa-one')
    shown = {i['title']: i['picture'] for i in portal_client.get('/portal-api/deliverables', headers=_host('villa-one')).json()['items']}
    assert shown == {'Living room render': True, 'Plan': False}
    r = portal_client.get(path.format(mine), headers=_host('villa-one'))
    assert r.status_code == 200 and r.headers['content-type'] == 'image/png' and r.content == PNG
    for ident in (hidden, theirs, plan):
        assert portal_client.get(path.format(ident), headers=_host('villa-one')).status_code == 404
    real_file.write_bytes(b'<script>fictional</script>')       # a file that only calls itself a picture is never shown on the page
    assert portal_client.get(path.format(mine), headers=_host('villa-one')).status_code == 404


def test_a_client_is_emailed_once_that_a_file_waits_and_never_its_words(admin, portal_client, pack):  # noqa: F811
    pid, cid = _setup(admin)
    _deliverable(admin, pid, _doc(pid), 'Secret wardrobe drawing')
    write(admin, 'post', f'/api/portal/{pid}/chat', {'body': 'The marble costs 45000'})
    assert emailed(now() - LATER) == 0                 # still settling: the studio may be typing the next message
    assert emailed() == 1 and emailed() == 0
    (mail,) = portal_sender.MAILBOX
    assert mail['to'] == 'asha@example.test' and mail['subject'].startswith('Villa One: ')
    assert 'Your design team sent you a message.' in mail['text'] and 'https://villa-one.' in mail['text']
    assert 'marble' not in mail['text'] and '45000' not in mail['text'] and 'wardrobe' not in mail['text']
    with SessionLocal() as db:
        row = db.scalar(select(Audit).where(Audit.action == 'portal_client_email'))
        assert row.entity_id == cid and 'marble' not in row.description


def test_no_email_when_the_client_has_seen_it_or_it_is_switched_off_or_old(admin, portal_client, monkeypatch):  # noqa: F811
    pid, _ = _setup(admin)
    write(admin, 'post', f'/api/portal/{pid}/chat', {'body': 'Hello'})
    assert emailed(now() + dt.timedelta(days=2)) == 0             # old news stays unsent
    monkeypatch.setattr(client_portal_mail, 'setting', lambda key, db: False)
    assert emailed() == 0                                         # the owner's switch
    monkeypatch.undo()
    monkeypatch.setenv('STUDIOOS_PORTAL_DOMAIN', 'portal.example.test')
    monkeypatch.setenv('STUDIOOS_PORTAL_SENDER', 'memory')
    _sign_in(portal_client, 'villa-one')
    assert emailed() == 0                                         # signed in after the message, so it has been seen


def test_the_studio_hears_of_a_client_message_until_it_is_read(admin, portal_client):  # noqa: F811
    pid, _ = _setup(admin)
    with SessionLocal() as db:
        db.add(User(username='fictional_site', display_name='Site', role='site_engineer', password_hash=hash_password('CobaltTest-Strong92!'), active=True))
        db.commit()
    _sign_in(portal_client, 'villa-one')
    for words in ('When will the tiles come?', 'Also the paint?'):
        assert _say(portal_client, 'villa-one', words).status_code == 200
    first = notices()
    assert len(first) == 1 and notices() == first                 # two messages, one notice, told once
    title, body, link = first[0]
    assert title == 'A client wrote to you' and body.startswith('Villa One: ') and body.endswith('and 1 more message') and link == f'/#/portal/{pid}'
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PortalActivity)) == 2


def test_nobody_is_told_of_a_message_they_have_already_read(admin, portal_client):  # noqa: F811
    pid, _ = _setup(admin)
    _sign_in(portal_client, 'villa-one')
    assert _say(portal_client, 'villa-one', 'Hello').status_code == 200
    assert write(admin, 'post', f'/api/portal/{pid}/inbox/seen', {}).status_code == 200
    assert admin.get(f'/api/portal/{pid}/inbox').json()['unread'] == 0 and notices() == []
