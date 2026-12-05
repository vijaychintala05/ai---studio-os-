"""Section C, defect 58: a failed proposal never leaves an empty change request behind. Fictional data only."""
import pytest
from sqlalchemy import select

from studioos import tickets
from studioos.db import ApprovalTicket, ChatMessage, ChatSession, SessionLocal, User


def test_a_failed_proposal_leaves_no_empty_change_request(admin, monkeypatch):
    def boom(*args, **kwargs):
        raise ValueError('boom while building the item')
    monkeypatch.setattr(tickets, 'snapshot_for_edit', boom)
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == 'admin')).first()
        session = ChatSession(id='empty-ticket-test', user_id=user.id, pending=None)
        db.add(session)
        db.flush()
        msg = ChatMessage(session_id=session.id, user_id=user.id, speaker='user', content='Add task: Fix gate')
        db.add(msg)
        db.commit()
        with pytest.raises(ValueError):
            tickets.add_proposal(db, session, 'create_task', {'title': 'Fix gate', 'project': 'Nowhere'}, msg.id)
        db.commit()
    with SessionLocal() as db:
        empty = db.scalars(select(ApprovalTicket).where(ApprovalTicket.session_id == 'empty-ticket-test')).all()
        assert empty == [], 'an empty change request was left behind'
