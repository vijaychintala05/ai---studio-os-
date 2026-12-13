"""Stored times are read as the studio's day, not the server's UTC day.

A site report saved at 12:30 AM in India is kept as 7 PM UTC the day before. Where no date was
typed, screens fell back to the UTC day, so the report counted for yesterday.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
import re

from studioos import chart_of_accounts
from studioos.db import SessionLocal, SiteReport
from tests.conftest import write

LATE_UTC = dt.datetime(2030, 6, 10, 19, 0)          # 12:30 AM on 11 June in India


def test_local_date_reads_stored_times_in_the_studio_zone():
    assert chart_of_accounts.local_date(LATE_UTC) == dt.date(2030, 6, 11)
    assert chart_of_accounts.local_date(LATE_UTC.replace(tzinfo=dt.timezone.utc)) == dt.date(2030, 6, 11)
    assert chart_of_accounts.local_date(None) is None


def test_no_screen_reads_a_stored_time_as_a_utc_day():
    root = Path(__file__).resolve().parents[1] / 'studioos'
    found = [f'{p.name}:{n}' for p in root.glob('*.py')
             for n, line in enumerate(p.read_text(encoding='utf-8').splitlines(), 1)
             if re.search(r'\.created_at\.date\(\)', line)]
    assert found == []


def test_project_list_dates_an_undated_site_report_by_the_studio_day(admin):
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Teak House'})
    assert pr.status_code == 200, pr.text
    r = write(admin, 'post', f"/api/tickets/{pr.json()['ticket_id']}/approve-and-save", {'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text
    pid = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Teak House')
    with SessionLocal() as db:
        db.add(SiteReport(project_id=pid, note='Fictional late-night report', report_date='', created_at=LATE_UTC))
        db.commit()
    reg = admin.get('/api/projects/register')
    assert reg.status_code == 200, reg.text
    row = next(p for p in reg.json()['projects'] if p['id'] == pid)
    assert row['last_report'] == '2030-06-11'
