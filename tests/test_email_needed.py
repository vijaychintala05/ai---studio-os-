"""Everyone needs an email address on their account before StudioOS opens. Fictional data only."""
import pytest
from sqlalchemy import select

from studioos.db import Audit, SessionLocal, User

from tests.conftest import write
from tests.test_v0100_one_graph import add_user, client_for


def needed(client):
    return client.get('/api/auth/me').json()['email_needed']


def test_asked_until_an_address_is_saved(admin):
    add_user(admin, 'meera.rao', 'viewer')
    meera = client_for('meera.rao')
    assert needed(meera) is True
    r = write(meera, 'post', '/api/auth/email', {'email': ' meera@example.com '})
    assert r.status_code == 200, r.text
    assert needed(meera) is False and needed(admin) is True     # only their own account
    signed = client_for('meera.rao')
    assert needed(signed) is False
    with SessionLocal() as db:
        assert db.scalar(select(User.email).where(User.username == 'meera.rao')) == 'meera@example.com'
        note = db.scalar(select(Audit).where(Audit.action == 'email_added'))
        assert note is not None and 'example.com' not in (note.description)


@pytest.mark.parametrize('bad', ['meera', 'meera@example', 'a b@example.com', 'a@example.com\r\nBcc: b@example.com', 'a@x.com,b@x.com'])
def test_an_address_that_cannot_work_is_refused(admin, bad):
    assert write(admin, 'post', '/api/auth/email', {'email': bad}).status_code == 400
    assert needed(admin) is True


def test_a_working_address_is_not_replaced_here(admin):
    assert write(admin, 'post', '/api/auth/email', {'email': 'owner@example.com'}).status_code == 200
    assert write(admin, 'post', '/api/auth/email', {'email': 'other@example.com'}).status_code == 409


def test_needs_sign_in(client):
    assert client.post('/api/auth/email', json={'email': 'a@example.com'}).status_code == 401


def test_owner_still_setting_up_two_factor_can_save_it(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_REQUIRE_ADMIN_2FA', 'true')
    assert admin.get('/api/projects').status_code == 403
    assert write(admin, 'post', '/api/auth/email', {'email': 'owner@example.com'}).status_code == 200
