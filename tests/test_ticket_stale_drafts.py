"""Section B, defect 24: a draft left untouched for more than 24 hours is marked stale in the Inbox list.
A fresh draft is not. Fictional data only."""
from datetime import timedelta

from sqlalchemy import select

from studioos.db import ApprovalTicket, SessionLocal, now
from tests.conftest import write


def _draft(client, text):
    r = write(client, 'post', '/api/chat', {'message': text})
    assert r.status_code == 200, r.text
    return r.json()['session_id']


def _rows(client):
    r = client.get('/api/tickets?limit=200')
    assert r.status_code == 200, r.text
    return r.json()


def test_an_old_untouched_draft_is_marked_stale_and_a_new_one_is_not(client, admin):
    old_sid = _draft(client, 'Add task: Fix old gate at Fictional Stale Site')
    new_sid = _draft(client, 'Add task: Fix new gate at Fictional Stale Site')
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == old_sid))
        ticket.created_at = now() - timedelta(hours=49)
        db.commit()
    rows = {t['session_id']: t for t in _rows(client)}
    assert rows[old_sid].get('stale') is True, rows[old_sid]
    assert rows[new_sid].get('stale') is False, rows[new_sid]
