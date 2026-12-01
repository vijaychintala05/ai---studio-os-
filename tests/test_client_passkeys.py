"""Client portal passkeys: Admin-made links, sign-in, one project per passkey, passkey-only mode. Fictional data only."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from studioos import portal_sender
from studioos.client_portal_models import ClientContact, ClientSession
from studioos.db import Audit, Project, SessionLocal, now
from studioos.main import app
from studioos.passkey_models import EnrolmentLink, Passkey
from .conftest import write
from .passkey_authenticator import SoftAuthenticator

DOMAIN = 'portal.example.test'
BAD = 'This sign-in link is not valid or has expired. Ask the Admin for a new one.'


@pytest.fixture(autouse=True)
def portal_env(monkeypatch):
    monkeypatch.setenv('STUDIOOS_PORTAL_DOMAIN', DOMAIN)
    monkeypatch.setenv('STUDIOOS_PORTAL_SENDER', 'memory')
    portal_sender.OUTBOX.clear()


def host(slug):
    return f'{slug}.{DOMAIN}'


def origin(slug):
    return f'https://{host(slug)}'


def make_portal(admin, name, slug, phone='9876543210', email='asha@example.test'):
    with SessionLocal() as db:
        p = Project(name=name, client='Fictional Client')
        db.add(p)
        db.commit()
        pid = p.id
    assert write(admin, 'put', f'/api/portal/{pid}', {'slug': slug, 'enabled': True}).status_code == 200
    r = write(admin, 'post', f'/api/portal/{pid}/contacts', {'name': 'Asha Fictional', 'phone': phone, 'email': email})
    assert r.status_code == 200, r.text
    return pid, r.json()['id']


def make_link(admin, pid, cid, purpose='first_passkey'):
    r = write(admin, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', {'reason': 'Fictional first sign-in', 'purpose': purpose})
    assert r.status_code == 200, r.text
    link = r.json()['link']
    assert '/portal-api/ui/enrol.html#' in link
    return link.split('#', 1)[1]


def use_link(token, slug, device=None):
    client, device = TestClient(app), device or SoftAuthenticator()
    h = {'host': host(slug)}
    options = client.post('/portal-api/passkey/enrol/options', json={'token': token}, headers=h)
    if options.status_code != 200:
        return client, device, options
    credential = device.register(options.json(), origin=origin(slug), rp_id=host(slug))
    return client, device, client.post('/portal-api/passkey/enrol/verify', json={'token': token, 'credential': credential}, headers=h)


def sign_in(device, slug, **kw):
    client, h = TestClient(app), {'host': host(slug)}
    options = client.post('/portal-api/passkey/login/options', headers=h).json()
    kw.setdefault('origin', origin(slug))
    kw.setdefault('rp_id', host(slug))
    return client, client.post('/portal-api/passkey/login/verify', json={'credential': device.sign_in(options, **kw)}, headers=h)


def me(client, slug):
    return client.get('/portal-api/me', headers={'host': host(slug)})


def test_a_client_makes_a_passkey_with_the_admin_link_and_signs_in(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    token = make_link(admin, pid, cid)
    info = TestClient(app).post('/portal-api/passkey/enrol/info', json={'token': token}, headers={'host': host('villa-one')})
    assert info.status_code == 200 and info.json()['display_name'] == 'Asha Fictional'
    client, device, r = use_link(token, 'villa-one')
    assert r.status_code == 200, r.text
    assert me(client, 'villa-one').json()['project'] == 'Villa One'              # signed in by finishing the link
    again, r = sign_in(device, 'villa-one')
    assert r.status_code == 200 and me(again, 'villa-one').status_code == 200
    with SessionLocal() as db:
        actions = [a.action for a in db.scalars(select(Audit))]
        assert {'passkey_link_created', 'passkey_added', 'portal_sign_in'} <= set(actions)


def test_a_link_works_once_and_only_on_its_own_address(admin):
    pid_a, cid_a = make_portal(admin, 'Villa One', 'villa-one')
    make_portal(admin, 'Villa Two', 'villa-two', phone='9876500000', email='ravi@example.test')
    token = make_link(admin, pid_a, cid_a)
    wrong = TestClient(app).post('/portal-api/passkey/enrol/options', json={'token': token}, headers={'host': host('villa-two')})
    assert wrong.status_code == 400 and wrong.json()['detail'] == BAD
    assert use_link(token, 'villa-one')[2].status_code == 200
    again = TestClient(app).post('/portal-api/passkey/enrol/options', json={'token': token}, headers={'host': host('villa-one')})
    assert again.status_code == 400 and again.json()['detail'] == BAD


def test_a_passkey_from_one_project_does_not_work_on_another(admin):
    pid_a, cid_a = make_portal(admin, 'Villa One', 'villa-one')
    make_portal(admin, 'Villa Two', 'villa-two', phone='9876500000', email='ravi@example.test')
    _c, device, r = use_link(make_link(admin, pid_a, cid_a), 'villa-one')
    assert r.status_code == 200
    # the address the browser is on is villa-two, so the device would sign for villa-two
    _c, r = sign_in(device, 'villa-two')
    assert r.status_code == 401
    # a device that signed for villa-one but is sent to villa-two is refused too
    _c, r = sign_in(device, 'villa-two', origin=origin('villa-one'), rp_id=host('villa-one'))
    assert r.status_code == 401


def test_wrong_origin_and_unknown_passkeys_are_refused(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    _c, device, _r = use_link(make_link(admin, pid, cid), 'villa-one')
    assert sign_in(device, 'villa-one', origin='https://evil.example')[1].status_code == 401
    assert sign_in(SoftAuthenticator(), 'villa-one')[1].status_code == 401


def test_a_switched_off_client_cannot_sign_in_or_use_a_link(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    _c, device, _r = use_link(make_link(admin, pid, cid), 'villa-one')
    token = make_link(admin, pid, cid)
    assert write(admin, 'patch', f'/api/portal/{pid}/contacts/{cid}', {'active': False}).status_code == 200
    assert sign_in(device, 'villa-one')[1].status_code == 401
    assert TestClient(app).post('/portal-api/passkey/enrol/info', json={'token': token}, headers={'host': host('villa-one')}).status_code == 400


def test_a_recovery_link_replaces_the_old_passkeys_and_signs_the_client_out(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    first, old_device, r = use_link(make_link(admin, pid, cid), 'villa-one')
    assert r.status_code == 200 and me(first, 'villa-one').status_code == 200
    _c, new_device, r = use_link(make_link(admin, pid, cid, 'recovery'), 'villa-one')
    assert r.status_code == 200, r.text
    assert me(first, 'villa-one').status_code == 401                                  # the old session is gone
    assert sign_in(old_device, 'villa-one')[1].status_code == 401
    assert sign_in(new_device, 'villa-one')[1].status_code == 200
    with SessionLocal() as db:
        rows = list(db.scalars(select(Passkey).where(Passkey.subject_type == 'client_contact', Passkey.subject_id == cid)))
        assert len(rows) == 2 and sum(1 for p in rows if p.revoked_at is None) == 1


def test_expired_and_made_up_links_are_refused_and_limited(admin, monkeypatch):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    token = make_link(admin, pid, cid)
    with SessionLocal() as db:
        db.execute(update(EnrolmentLink).values(expires_at=now() - timedelta(minutes=1)))
        db.commit()
    h = {'host': host('villa-one')}
    client = TestClient(app)
    assert client.post('/portal-api/passkey/enrol/info', json={'token': token}, headers=h).json()['detail'] == BAD
    monkeypatch.setenv('STUDIOOS_PORTAL_MAX_BAD_CODES_PER_IP', '2')
    assert client.post('/portal-api/passkey/enrol/info', json={'token': 'not-a-real-link-at-all-0123456789'}, headers=h).status_code == 400
    assert client.post('/portal-api/passkey/enrol/info', json={'token': 'not-a-real-link-at-all-0123456789'}, headers=h).status_code == 429


def test_only_the_admin_makes_client_links_for_a_working_portal(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    body = {'reason': 'Fictional reason', 'purpose': 'first_passkey'}
    assert TestClient(app).post(f'/api/portal/{pid}/contacts/{cid}/enrolment-link', json=body).status_code == 401
    assert write(admin, 'post', f'/api/portal/{pid}/contacts/999999/enrolment-link', body).status_code == 404
    other_pid, _ = make_portal(admin, 'Villa Two', 'villa-two', phone='9876500000', email='ravi@example.test')
    assert write(admin, 'post', f'/api/portal/{other_pid}/contacts/{cid}/enrolment-link', body).status_code == 404   # wrong project
    assert write(admin, 'put', f'/api/portal/{pid}', {'slug': 'villa-one', 'enabled': False}).status_code == 200
    assert write(admin, 'post', f'/api/portal/{pid}/contacts/{cid}/enrolment-link', body).status_code == 409


def test_the_staff_screen_shows_how_many_passkeys_each_client_has(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    assert admin.get(f'/api/portal/{pid}').json()['contacts'][0]['passkeys'] == 0
    use_link(make_link(admin, pid, cid), 'villa-one')
    assert admin.get(f'/api/portal/{pid}').json()['contacts'][0]['passkeys'] == 1


def test_client_passkey_sign_in_keeps_the_portal_rules(admin):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    client, _device, _r = use_link(make_link(admin, pid, cid), 'villa-one')
    h = {'host': host('villa-one')}
    assert client.get('/api/auth/me', headers=h).status_code in (404, 401)           # no staff pages on a portal address
    assert client.get('/portal-api/me', headers=h).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(ClientSession).where(ClientSession.contact_id == cid)) is not None


def test_the_portal_serves_the_link_page_and_its_scripts_only_on_a_portal_address(admin):
    make_portal(admin, 'Villa One', 'villa-one')
    c = TestClient(app)
    h = {'host': host('villa-one')}
    page = c.get('/portal-api/ui/enrol.html', headers=h)
    assert page.status_code == 200 and 'passkey_codec.js' in page.text and 'style=' not in page.text
    for name in ('enrol.js', 'passkey_codec.js', 'portal_passkey.js'):
        assert c.get(f'/portal-api/ui/{name}', headers=h).status_code == 200
    assert c.get('/portal-api/ui/enrol.html', headers={'host': host('nobody-here')}).status_code == 404
    assert c.get('/portal-api/ui/../static/app.js', headers=h).status_code == 404


# ---- clients passkey-only (STUDIOOS_PORTAL_PASSWORDLESS) ---------------------------------------------------

def test_codes_are_off_when_clients_are_passkey_only(admin, monkeypatch):
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    _c, device, _r = use_link(make_link(admin, pid, cid), 'villa-one')
    h = {'host': host('villa-one')}
    monkeypatch.setenv('STUDIOOS_PORTAL_PASSWORDLESS', 'true')
    assert TestClient(app).get('/portal-api/passkey/status', headers=h).json() == {'available': True, 'passkey_only': True}
    c = TestClient(app)
    asked = c.post('/portal-api/login/request', json={'identifier': '9876543210'}, headers=h)
    assert asked.status_code == 200 and not portal_sender.OUTBOX                       # same words, nothing sent
    assert c.post('/portal-api/login/verify', json={'identifier': '9876543210', 'code': '123456'}, headers=h).status_code == 403
    assert sign_in(device, 'villa-one')[1].status_code == 200
    monkeypatch.setenv('STUDIOOS_PORTAL_PASSWORDLESS', 'false')
    assert TestClient(app).get('/portal-api/passkey/status', headers=h).json()['passkey_only'] is False
    c.post('/portal-api/login/request', json={'identifier': '9876543210'}, headers=h)
    assert portal_sender.OUTBOX                                                        # codes work again


def test_client_readiness(admin, monkeypatch):
    from studioos import passkey_readiness as R
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    with SessionLocal() as db:
        found = R.client_problems(db)
    assert len(found) == 1 and 'Asha Fictional' in found[0] and 'Villa One' in found[0]
    monkeypatch.setenv('STUDIOOS_PORTAL_PASSWORDLESS', 'true')
    with pytest.raises(RuntimeError, match='Asha Fictional'):
        R.ensure_ready_at_start()
    use_link(make_link(admin, pid, cid), 'villa-one')
    with SessionLocal() as db:
        assert R.client_problems(db) == []
    R.ensure_ready_at_start()
    monkeypatch.setenv('STUDIOOS_PORTAL_DOMAIN', '')
    with pytest.raises(RuntimeError, match='STUDIOOS_PORTAL_DOMAIN'):
        R.ensure_ready_at_start()


def test_switched_off_portals_and_people_do_not_block_the_switch(admin):
    from studioos import passkey_readiness as R
    pid, cid = make_portal(admin, 'Villa One', 'villa-one')
    write(admin, 'patch', f'/api/portal/{pid}/contacts/{cid}', {'active': False})
    with SessionLocal() as db:
        assert R.client_problems(db) == []
