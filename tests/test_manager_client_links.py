"""A project manager can send a client their one-time sign-in link, only for projects they can see, and cannot change the portal."""
import pytest
from sqlalchemy import select

from studioos import portal_sender
from studioos.db import Audit, SessionLocal
from studioos.passkey_models import EnrolmentLink
from .conftest import write
from .test_client_passkeys import DOMAIN, make_portal, me, sign_in, use_link
from .test_v0100_one_graph import add_user, client_for


@pytest.fixture(autouse=True)
def portal_env(monkeypatch):
    monkeypatch.setenv('STUDIOOS_PORTAL_DOMAIN', DOMAIN)
    monkeypatch.setenv('STUDIOOS_PORTAL_SENDER', 'off')
    portal_sender.OUTBOX.clear()


def staff(admin, username, role, project_id=None):
    user_id = add_user(admin, username, role)
    if project_id is not None:
        assert write(admin, 'put', f'/api/projects/{project_id}/members', {'user_ids': [user_id]}).status_code == 200
    return user_id


def body(purpose='first_passkey', reason='Fictional: given to the client in person'):
    return {'reason': reason, 'purpose': purpose}


def test_a_manager_on_the_project_sends_a_link_and_the_client_uses_it(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    staff(admin, 'fictional.pm', 'manager', pid)
    with client_for('fictional.pm') as manager:
        status = manager.get(f'/api/portal/{pid}')
        assert status.status_code == 200 and status.json()['can_manage'] is False
        assert [c['name'] for c in status.json()['contacts']] == ['Asha Fictional']
        made = write(manager, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', body())
    assert made.status_code == 200 and '/portal-api/ui/enrol.html#' in made.json()['link']
    token = made.json()['link'].split('#', 1)[1]
    client, device, done = use_link(token, 'villa-one')
    assert done.status_code == 200 and me(client, 'villa-one').json()['project'] == 'Villa One'
    assert sign_in(device, 'villa-one')[1].status_code == 200
    with SessionLocal() as db:
        link = db.scalars(select(EnrolmentLink)).one()
        assert link.created_by == 'fictional.pm' and 'in person' in link.reason
        event = db.scalars(select(Audit).where(Audit.action == 'passkey_link_created')).one()
        assert event.actor == 'fictional.pm'                                  # who sent it is on the record


def test_a_manager_can_also_send_a_lost_device_link(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    staff(admin, 'fictional.pm', 'manager', pid)
    with client_for('fictional.pm') as manager:
        made = write(manager, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', body('recovery', 'Fictional lost phone'))
    assert made.status_code == 200 and made.json()['purpose'] == 'recovery'


def test_a_manager_sees_every_project_as_elsewhere_in_the_app_and_the_project_check_is_wired_in(admin, monkeypatch):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    other_pid, _ = make_portal(admin, 'Villa Two', 'villa-two', phone='9876500000', email='ravi@example.test')
    staff(admin, 'fictional.pm', 'manager', other_pid)                          # assigned to Villa Two only
    with client_for('fictional.pm') as manager:
        assert manager.get(f'/api/portal/{pid}').status_code == 200             # managers see all projects (app rule)
        from studioos import access

        monkeypatch.setattr(access, 'can_access_project', lambda db, user, project_id: False)
        assert manager.get(f'/api/portal/{pid}').status_code == 404             # if that rule ever narrows, the link follows it
        assert write(manager, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', body()).status_code == 404
        monkeypatch.undo()
    with SessionLocal() as db:
        assert db.scalars(select(EnrolmentLink)).all() == []                    # nothing was made


@pytest.mark.parametrize('role', ['architect', 'site_engineer', 'accounts', 'viewer'])
def test_other_roles_cannot_see_or_send_client_links(admin, role):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    staff(admin, f'fictional.{role}', role, pid)
    with client_for(f'fictional.{role}') as person:
        assert person.get(f'/api/portal/{pid}').status_code == 403
        assert write(person, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', body()).status_code == 403


def test_a_manager_cannot_change_the_portal_itself(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    staff(admin, 'fictional.pm', 'manager', pid)
    with client_for('fictional.pm') as manager:
        assert write(manager, 'put', f'/api/portal/{pid}', {'slug': 'villa-hijack', 'enabled': True}).status_code == 403
        assert write(manager, 'post', f'/api/portal/{pid}/contacts', {'name': 'Intruder', 'phone': '9000000000', 'email': 'i@example.test'}).status_code == 403
        assert write(manager, 'patch', f'/api/portal/{pid}/contacts/{cid}', {'active': False}).status_code == 403
    assert admin.get(f'/api/portal/{pid}').json()['can_manage'] is True
    assert [c['name'] for c in admin.get(f'/api/portal/{pid}').json()['contacts']] == ['Asha Fictional']


def test_the_staff_passkey_links_stay_admin_only(admin):
    pid, _ = make_portal(admin, 'Villa One', 'villa-one')
    other = staff(admin, 'fictional.target', 'architect', pid)
    staff(admin, 'fictional.pm', 'manager', pid)
    with client_for('fictional.pm') as manager:
        assert write(manager, 'post', f'/api/users/{other}/enrolment-link', {'reason': 'Fictional', 'purpose': 'first_passkey'}).status_code == 403
