"""Tasks sent to a person's own Todoist. Fictional people and tasks only.

Todoist is never contacted: todoist_sync._http is replaced by a fake that records what would be sent.
"""
import datetime as dt

import pytest
from fastapi.testclient import TestClient

from studioos import secret_box, todoist_sync
from studioos.db import SessionLocal, Task, TodoistConnection, User, now
from studioos.main import app
from studioos.security import hash_password
from studioos.work_rules_core import CLOSED_TASK_STATUSES
from .conftest import write

PASSWORD = 'CobaltTest-Strong92!'
TODAY = dt.date(2026, 12, 10)
TOKEN = 'a1b2c3d4e5' * 4


class FakeTodoist:
    def __init__(self):
        self.calls, self.fail, self.made = [], None, 0

    def __call__(self, method, url, token, **kw):
        assert token == TOKEN
        if self.fail:
            raise todoist_sync.TodoistError('refused', self.fail)
        if method == 'GET':
            return {'results': []}
        path = url[len(todoist_sync.API):]
        self.calls.append((method, path, kw.get('json')))
        if path == '/tasks':
            self.made += 1
            return {'id': f'td{self.made}'}
        return {}


@pytest.fixture
def todoist(client, monkeypatch, tmp_path):
    key = tmp_path / 'key'
    secret_box.create_key_file(str(key))
    monkeypatch.setenv('STUDIOOS_2FA_KEY_FILE', str(key))
    fake = FakeTodoist()
    monkeypatch.setattr(todoist_sync, '_http', fake)
    return fake


def make_person(username='asha'):
    with SessionLocal() as db:
        u = User(username=username, display_name=username.title(), role='architect', password_hash=hash_password(PASSWORD), active=True)
        db.add(u)
        db.commit()
        return u.id


def connected(username='asha'):
    uid = make_person(username)
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    r = write(c, 'put', '/api/todoist/connection', {'token': TOKEN})
    assert r.status_code == 200 and r.json()['connected'], r.text
    return c, uid


def add_task(title, due='2026-12-12', assignee='Asha'):
    with SessionLocal() as db:
        t = Task(title=title, assignee=assignee, due_date=due, status='open')
        db.add(t)
        db.commit()
        return t.id


def change(task_id, **values):
    with SessionLocal() as db:
        t = db.get(Task, task_id)
        for name, value in values.items():
            setattr(t, name, value)
        db.commit()


def run():
    with SessionLocal() as db:
        return todoist_sync.sync_due(db, TODAY)


def test_off_without_a_key_file(client, monkeypatch):
    monkeypatch.delenv('STUDIOOS_2FA_KEY_FILE', raising=False)
    assert run() == 0


def test_one_task_is_added_once_then_updated_ticked_reopened_and_removed(todoist):
    connected()
    tid = add_task('Check the sample board')
    assert run() == 1 and run() == 0
    assert todoist.calls[0][:2] == ('POST', '/tasks') and todoist.calls[0][2]['due_date'] == '2026-12-12'
    change(tid, due_date='2026-12-15')
    assert run() == 1 and todoist.calls[-1][1] == '/tasks/td1'
    change(tid, status=sorted(CLOSED_TASK_STATUSES)[0])
    assert run() == 1 and todoist.calls[-1][1] == '/tasks/td1/close' and run() == 0
    change(tid, status='open')
    assert run() == 1 and [c[1] for c in todoist.calls[-2:]] == ['/tasks/td1/reopen', '/tasks/td1']
    change(tid, deleted_at=now())
    assert run() == 1 and todoist.calls[-1][:2] == ('DELETE', '/tasks/td1')
    assert todoist.made == 1


def test_undated_tasks_go_and_money_and_phone_numbers_do_not(todoist):
    connected()
    add_task('Collect Rs 50,000 from the site', due='')
    add_task('Call 98765 43210 about tiles', due='')
    add_task('Someone else’s work', assignee='Ravi')
    assert run() == 2
    sent = ' '.join(str(c[2]) for c in todoist.calls)
    assert '50,000' not in sent and '43210' not in sent and 'Someone else' not in sent and 'due_date' not in sent


def test_token_is_encrypted_and_disconnecting_does_not_add_twice_later(todoist):
    c, uid = connected()
    add_task('Order handles')
    run()
    with SessionLocal() as db:
        assert TOKEN not in db.get(TodoistConnection, uid).token_enc
    csrf = {'X-CSRF-Token': c.cookies.get('studioos_csrf', '')}
    assert c.delete('/api/todoist/connection', headers=csrf).json()['connected'] is False
    assert run() == 0
    assert write(c, 'put', '/api/todoist/connection', {'token': TOKEN}).status_code == 200
    assert run() == 0 and todoist.made == 1


def test_refused_token_is_reported_and_outage_is_retried(todoist):
    c, uid = connected()
    add_task('Order handles')
    todoist.fail = 503
    assert run() == 0
    todoist.fail = None
    assert run() == 1 and todoist.made == 1
    add_task('Order hinges')
    todoist.fail = 401
    run()
    assert 'Connect Todoist again' in c.get('/api/todoist/connection').json()['problem']
