"""Real-browser check of the new chat's dropped-connection handling (fictional data only).

Starts a throw-away server with the new chat switched on, then runs tests/chat_v2_browser.js (Node + Playwright + Chromium).
Skipped when Node, Playwright or Chromium is not installed. The Python Playwright package is not used."""
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'tests' / 'chat_v2_browser.js'
PASSWORD = 'stage1-test-password-very-long'


def _node_ready():
    node = shutil.which('node')
    if not node:
        return None, 'node is not installed'
    probe = subprocess.run([node, '-e', "const {chromium}=require('playwright');chromium.launch().then(b=>b.close()).then(()=>process.exit(0),()=>process.exit(1))"],
                           capture_output=True, timeout=60)
    return (node, '') if probe.returncode == 0 else (None, 'Node Playwright or Chromium is not available')


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def test_dropped_connection_in_a_real_browser(tmp_path):
    node, why = _node_ready()
    if not node:
        pytest.skip(why)
    port = _free_port()
    env = {**os.environ, 'STUDIOOS_CHAT_V2': 'true', 'STUDIOOS_TURN_WORKER': 'thread', 'STUDIOOS_PROVIDER': 'demo',
           'STUDIOOS_ADMIN_USERNAME': 'admin', 'STUDIOOS_ADMIN_PASSWORD': PASSWORD, 'STUDIOOS_SCHEDULER': 'off',
           'DATABASE_URL': f"sqlite:///{tmp_path / 'chat_v2_browser.db'}", 'STUDIOOS_AI_USAGE_DB': str(tmp_path / 'usage.sqlite3')}
    env.pop('STUDIOOS_TEST_DATABASE_URL', None)
    log = open(tmp_path / 'server.log', 'w')
    server = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'studioos.main:app', '--port', str(port)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=2)
            except urllib.error.HTTPError:
                break                      # any answer, even "sign in", means the server is up
            except Exception:
                time.sleep(0.5)
                if server.poll() is not None:
                    pytest.fail('The test server stopped: ' + (tmp_path / 'server.log').read_text()[-1500:])
            else:
                break
        else:
            pytest.fail('The test server did not start.')
        run = subprocess.run([node, str(SCRIPT)], cwd=ROOT / 'tests', capture_output=True, text=True, timeout=240,
                             env={**os.environ, 'BASE_URL': f'http://127.0.0.1:{port}', 'CHAT_USER': 'admin', 'CHAT_PASS': PASSWORD})
        assert run.returncode == 0, run.stdout + run.stderr
        assert run.stdout.strip().endswith('OK')
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log.close()
