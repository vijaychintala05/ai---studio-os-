"""Wave 2 reliability tests: scheduler env parsing, lock release, crashed job health reporting."""
from __future__ import annotations

import datetime as dt

from studioos import improve_core, improve_wiring
from studioos.db import Config, JobRun, SessionLocal, now


def test_env_int_and_smtp_port_tolerate_malformed_env(monkeypatch):
    monkeypatch.setenv('STUDIOOS_TZ_OFFSET_MINUTES', 'not-a-number')
    monkeypatch.setenv('STUDIOOS_JOBS_HOUR', '99')
    assert improve_wiring._env_int('STUDIOOS_TZ_OFFSET_MINUTES', 330, lo=-720, hi=840) == 330
    assert improve_wiring._env_int('STUDIOOS_JOBS_HOUR', 7, lo=0, hi=23) == 23
    s = improve_core.SmtpSender({'STUDIOOS_SMTP_HOST': 'mail.example', 'STUDIOOS_SMTP_PORT': 'bad', 'STUDIOOS_SMTP_FROM': 'a@b'})
    assert s.port == 587


def test_scheduler_lock_release_allows_immediate_reacquire(admin):
    holder_a = 'proc-a'
    holder_b = 'proc-b'
    with SessionLocal() as db:
        assert improve_wiring._take_lock(db, holder_a, ttl=600) is True
        assert improve_wiring._take_lock(db, holder_b, ttl=600) is False
    improve_wiring._release_lock(holder_a)
    with SessionLocal() as db:
        assert improve_wiring._take_lock(db, holder_b, ttl=600) is True


def test_health_counts_crashed_outcome_none_jobs(admin):
    with SessionLocal() as db:
        db.add(JobRun(job='daily_rules', started_at=now() - dt.timedelta(minutes=30), outcome=None))
        db.commit()
        h = improve_wiring.health(db)
    jobs_check = next(c for c in h['checks'] if 'job' in c['key'] or 'Job' in c['title'] or 'Automatic' in c['title'])
    assert jobs_check['level'] in ('warn', 'fail')
