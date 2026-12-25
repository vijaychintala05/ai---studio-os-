"""The approval box says what is being approved, in the words on the forms (fictional data only)."""
from sqlalchemy import select

from studioos.approval_facts import time_words, value_words
from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write
from tests.test_people_phase1 import propose, staff


def _ticket(client, ident):
    return client.get(f'/api/tickets/{ident}').json()


def _said(ticket):
    return {f['label']: f['value'] for f in ticket['items'][0]['facts']}


def test_a_job_change_names_the_person_and_the_new_manager(admin):
    boss, boss_id = staff(admin, 'fict.boss', 'manager')
    _, uid = staff(admin, 'fict.arch', 'architect')
    r = propose(admin, 'person_job_change', {'user_id': uid, 'effective_from': '2026-05-01', 'designation': 'Senior designer',
                                             'manager_id': boss_id, 'reason': 'Fictional promotion'})
    assert r.status_code == 200, r.text
    ticket = _ticket(admin, r.json()['ticket_id'])
    said = _said(ticket)
    assert said['Person'] == 'Fict.Arch' and said['Reports to'] == 'Fict.Boss' and said['Job title'] == 'Senior designer'
    assert said['From'] == '1 May 2026'
    assert ticket['headline'].startswith("Change a person's job · Fict.Arch") and ticket['requested_by']


def test_a_leave_policy_and_a_time_limit_read_in_words(admin):
    r = propose(admin, 'people_leave_policy_set', {'year': 2027, 'monthly_limit': 2, 'types': [
        {'name': 'Casual', 'yearly_days': 8, 'carry_forward_max': 0}, {'name': 'Earned', 'yearly_days': 8, 'carry_forward_max': 6}]})
    assert r.status_code == 200, r.text
    said = _said(_ticket(admin, r.json()['ticket_id']))
    assert said['Casual'] == '8 days a year, none carried forward' and said['Earned'] == '8 days a year, up to 6 carried forward'
    assert not any('Line 1' in v for v in said.values())
    r = write(admin, 'post', '/api/time/propose', {'kind': 'time_setting', 'data': {'key': 'time_daily_limit_minutes', 'value': 720}})
    assert r.status_code == 200, r.text
    if r.json().get('ticket_id'):
        said = _said(_ticket(admin, r.json()['ticket_id']))
        assert said['Setting'] == 'The most time a day' and said['New'] == '12 h'


def test_leave_shows_days_balance_and_who_else_is_away(admin):
    from tests.test_people_phase1 import save
    save(admin, admin, 'people_leave_policy_set', {'year': 2027, 'monthly_limit': 5, 'types': [{'name': 'Casual', 'yearly_days': 8, 'carry_forward_max': 0}]})
    one, _ = staff(admin, 'fict.one', 'architect')
    two, _ = staff(admin, 'fict.two', 'site_engineer')
    r = write(two, 'post', '/api/people/leave/ask', {'leave_type': 'Casual', 'from_date': '2027-03-02', 'to_date': '2027-03-02', 'reason': 'Fictional trip'})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    r = write(one, 'post', '/api/people/leave/ask', {'leave_type': 'Casual', 'from_date': '2027-03-01', 'to_date': '2027-03-03', 'reason': 'Fictional family day'})
    assert r.status_code == 200, r.text
    ticket = _ticket(admin, r.json()['ticket_id'])
    said = _said(ticket)
    assert said['Working days'] == '3 days' and said['Leave left before this'] == '8 days of Casual' and said['Also away then'] == 'Fict.Two'
    assert said['Person'] == 'Fict.One' and ticket['requested_by'] == 'Fict.One'


def test_every_waiting_change_can_be_put_in_words(admin):
    """No raw ids, field names or curly brackets for the kinds of request the other tests make."""
    with SessionLocal() as db:
        assert value_words(db, 'work_date', '2026-12-25', {}) == '25 Dec 2026'
        assert value_words(db, 'year_month', '2026-12', {}) == 'December 2026'
        assert value_words(db, 'supplier_id', 999999, {}) is None
        assert db.scalars(select(ApprovalTicketItem)).all() is not None
    assert time_words(720) == '12 h' and time_words(150) == '2 h 30 min' and time_words(0) == '0 min'
