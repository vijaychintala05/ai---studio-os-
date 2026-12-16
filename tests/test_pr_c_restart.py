"""Recovery across separate Python processes, using only a private SQLite marker database."""
import os
import subprocess
import sys


def test_automation_restart_preserves_claim_and_honours_rollback(tmp_path):
    path = tmp_path / 'fictional-markers.sqlite3'
    env = dict(os.environ, DATABASE_URL='sqlite:///' + str(path), STUDIOOS_SCHEDULER='off',
               STUDIOOS_PROVIDER='demo', STUDIOOS_CHAT_AUTOMATIONS='true', STUDIOOS_CHAT_V2='true')
    env.pop('STUDIOOS_TEST_DATABASE_URL', None)
    script = """
import os
import sys
from datetime import datetime
from types import SimpleNamespace
from sqlalchemy import select
from studioos import chat_automations as auto
from studioos.db import engine, SessionLocal, JobRun, SummaryDelivery
assert engine.url.get_backend_name() == 'sqlite' and engine.url.database == sys.argv[1]
owner = SimpleNamespace(id=1, role='admin', active=True)
auto._context = lambda db, key: (owner, owner, None) if key == 'leave' else None
auto.settings.value = lambda *args: 9
auto._card = lambda *args: {'key': 'fixture', 'text': 'Fictional conflict'}
local = datetime(2027, 1, 14, 9, 5)
if sys.argv[2] == 'first':
    for table in (JobRun, SummaryDelivery):
        table.__table__.create(engine)
    assert auto.tick(local) == [{'job': 'ask_auto_leave', 'outcome': 'ok'}]
else:
    assert auto.tick(local) == []
    assert auto.run('ask_auto_leave', local, requested_by=1)['outcome'] == 'already_prepared'
    with SessionLocal() as db:
        assert len(auto.cards(db, owner, local.date())) == 1
        os.environ['STUDIOOS_CHAT_V2'] = 'false'
        assert auto.tick(local.replace(minute=20)) == []
        assert auto.cards(db, owner, local.date()) == []
        os.environ['STUDIOOS_CHAT_V2'] = 'true'
        assert len(auto.cards(db, owner, local.date())) == 1
        assert len(db.scalars(select(SummaryDelivery)).all()) == 1
"""
    for phase in ('first', 'restart'):
        subprocess.run([sys.executable, '-c', script, str(path), phase], env=env, check=True, timeout=60)
