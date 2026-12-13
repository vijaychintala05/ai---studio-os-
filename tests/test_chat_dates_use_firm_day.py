"""Words like "today" in chat and in record entries mean the studio's day, not the server's.

The server clock runs in UTC. Between midnight and 5:30 AM in India the server is still on
yesterday, so "pay today" or "visited today" used to land on the wrong date. The fake day
below is far from the real clock, so these tests fail whenever the code reads the machine's
own date.
"""
from __future__ import annotations

import datetime as dt

from studioos import chart_of_accounts, chat_forms, record_logic as L
from studioos import field_spec as F
from tests.conftest import write

FIRM_DAY = dt.date(2030, 6, 11)


def _firm_day(monkeypatch):
    monkeypatch.setattr(chart_of_accounts, 'local_today', lambda *a, **k: FIRM_DAY)


def _design():
    base = {'table_name': 'client_site_visit_feedback', 'description': 'client site visit feedback', 'fields': [
        {'name': 'visit_date', 'type': 'date', 'description': 'Date of the visit', 'required': True},
        {'name': 'rating', 'type': 'integer', 'description': 'Rating out of 5', 'required': True}]}
    return F.normalize_design(base, required_names={'visit_date', 'rating'})


def test_chat_words_for_days_use_the_studio_day(monkeypatch):
    _firm_day(monkeypatch)
    assert chat_forms.parse_date('today') == '2030-06-11'
    assert chat_forms.parse_date('tomorrow') == '2030-06-12'
    assert chat_forms.parse_date('yesterday') == '2030-06-10'


def test_record_entry_today_uses_the_studio_day(monkeypatch):
    _firm_day(monkeypatch)
    data, _, _ = L.prefill(_design(), 'Site visit feedback today: rated 4', [])
    assert data['visit_date'] == '2030-06-11'
    fields = {f['name']: f for f in L.user_fields(_design())}
    assert L.coerce_value(fields['visit_date'], 'today') == '2030-06-11'
    assert L.coerce_value(fields['visit_date'], 'yesterday') == '2030-06-10'


def _approve(client, ticket_id):
    r = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text


def test_stage_template_due_dates_count_from_the_studio_day(admin, monkeypatch):
    pr = write(admin, 'post', '/api/projects', {'name': 'Fictional Birch Loft', 'stage': 'Design and planning'})
    assert pr.status_code == 200, pr.text
    _approve(admin, pr.json()['ticket_id'])
    proj_id = next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == 'Fictional Birch Loft')
    tpl = write(admin, 'post', '/api/tasks/templates', {
        'name': 'Fictional Birch Template', 'stage': 'Design and planning', 'task_type': 'general',
        'title': 'Fictional birch mood board', 'priority': 'Medium', 'due_offset_days': 3,
    })
    assert tpl.status_code == 200, tpl.text
    _approve(admin, tpl.json()['ticket_id'])
    templates = admin.get('/api/tasks/templates', params={'stage': 'Design and planning'}).json()
    tpl_id = next(t['id'] for t in (templates.get('templates') if isinstance(templates, dict) else templates)
                  if t['title'] == 'Fictional birch mood board')

    _firm_day(monkeypatch)
    applied = write(admin, 'post', f'/api/projects/{proj_id}/apply-stage-templates',
                    {'stage': 'Design and planning', 'template_ids': [tpl_id]})
    assert applied.status_code == 200, applied.text
    _approve(admin, applied.json()['ticket_id'])
    task = next(t for t in admin.get('/api/tasks').json() if t['title'] == 'Fictional birch mood board')
    assert task['due_date'] == '2030-06-14'
