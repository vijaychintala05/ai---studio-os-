"""PR C: a real separate server process is killed and restarted while a draft waits, and while the client keeps retrying.

Nothing is posted by the draft, the draft is still there after the restart, a request sent while the server is down fails
cleanly (and can be sent again), and approving the draft more than once, even at the same moment, saves one record.
Demo (offline) provider, fictional data, a temporary database. No network, no AI."""
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = 'stage1-test-password-very-long'


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class _Server:
    def __init__(self, tmp_path, port):
        self.port, self.tmp_path, self.process = port, tmp_path, None

    def start(self):
        env = {**os.environ, 'STUDIOOS_CHAT_V2': 'true', 'STUDIOOS_TURN_WORKER': 'thread', 'STUDIOOS_PROVIDER': 'demo',
               'STUDIOOS_ADMIN_USERNAME': 'admin', 'STUDIOOS_ADMIN_PASSWORD': PASSWORD, 'STUDIOOS_SCHEDULER': 'off',
               'DATABASE_URL': f"sqlite:///{self.tmp_path / 'restart.db'}",
               'STUDIOOS_AI_USAGE_DB': str(self.tmp_path / 'usage.sqlite3')}
        env.pop('STUDIOOS_TEST_DATABASE_URL', None)
        log = open(self.tmp_path / 'server.log', 'a')
        self.process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'studioos.main:app', '--port', str(self.port)],
                                        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        for _ in range(120):
            try:
                httpx.get(f'http://127.0.0.1:{self.port}/api/health', timeout=2)
                return
            except httpx.HTTPError:
                time.sleep(0.5)
                assert self.process.poll() is None, (self.tmp_path / 'server.log').read_text()[-1500:]
        pytest.fail('The test server did not start.')

    def kill(self):
        """A crash, not a polite shutdown: no cleanup code runs."""
        self.process.send_signal(signal.SIGKILL)
        self.process.wait(timeout=10)


def _client(port):
    client = httpx.Client(base_url=f'http://127.0.0.1:{port}', timeout=20)
    login = client.post('/api/auth/login', json={'username': 'admin', 'password': PASSWORD})
    assert login.status_code == 200, login.text
    return client


def _post(client, url, body):
    return client.post(url, json=body, headers={'X-CSRF-Token': client.cookies.get('studioos_csrf', '')})


def _projects(client, name):
    return [p for p in client.get('/api/projects').json() if p['name'] == name]


def test_draft_survives_a_killed_server_and_repeated_or_simultaneous_approval_saves_once(tmp_path):
    port = _free_port()
    server = _Server(tmp_path, port)
    server.start()
    name = 'Fictional Restart House'
    try:
        client = _client(port)
        reply = _post(client, '/api/chat', {'message': f'create a project called {name}'})
        assert reply.status_code == 200, reply.text
        body = reply.json()
        assert body.get('item_id') and body.get('ticket_id'), body            # a draft is waiting for a person
        ticket_id = body['ticket_id']
        assert not _projects(client, name)                                    # and nothing is saved yet
        client.close()

        server.kill()                                                         # the process dies mid-day
        with pytest.raises(httpx.TransportError):                             # a request made now fails cleanly
            httpx.post(f'http://127.0.0.1:{port}/api/chat', json={'message': 'hello'}, timeout=3)

        server.start()                                                        # the same database, a new process
        client = _client(port)
        assert not _projects(client, name)                                    # the restart saved nothing
        pending = client.get('/api/tickets').json()
        pending = pending if isinstance(pending, list) else pending.get('tickets', pending.get('items', []))
        assert any(t.get('id') == ticket_id for t in pending), 'the waiting draft was lost by the restart'

        statuses = []

        def approve():
            c = _client(port)
            statuses.append(_post(c, f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']}).status_code)
            c.close()

        threads = [threading.Thread(target=approve) for _ in range(4)]       # four people or four retries at once
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert statuses.count(200) == 1, statuses
        assert len(_projects(client, name)) == 1

        server.kill()                                                         # a second crash right after saving
        server.start()
        client = _client(port)
        assert len(_projects(client, name)) == 1                              # the saved project is still there, once
        again = _post(client, f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
        assert again.status_code != 200, again.text
        assert len(_projects(client, name)) == 1
        client.close()
    finally:
        if server.process and server.process.poll() is None:
            server.process.terminate()
            try:
                server.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.process.kill()
