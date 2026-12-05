"""Section C, defects 59-61: one open undo per saved ticket; the card says so. Fictional data only."""
from sqlalchemy import select

from studioos.db import ApprovalTicket, ApprovalTicketItem, ChatSession, SessionLocal, User
from studioos.main import open_undo_ticket_id


def _undo_request(db, user, session_id, original_id, status):
    session = ChatSession(id=session_id, user_id=user.id, pending=None)
    db.add(session)
    db.flush()
    ticket = ApprovalTicket(session_id=session_id, submitter_id=user.id, status=status)
    db.add(ticket)
    db.flush()
    db.add(ApprovalTicketItem(ticket_id=ticket.id, item_type='reverse_saved_ticket',
                              after_data={'original_ticket_id': original_id}, status='pending'))
    db.flush()
    return ticket.id


def test_only_an_open_undo_blocks_a_second_one(admin):
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == 'admin')).first()
        open_id = _undo_request(db, user, 'undo-open-test', 9001, 'draft')
        _undo_request(db, user, 'undo-rejected-test', 9002, 'rejected')
        db.commit()
    with SessionLocal() as db:
        assert open_undo_ticket_id(db, 9001) == open_id
        assert open_undo_ticket_id(db, 9002) is None
        assert open_undo_ticket_id(db, 9003) is None


def test_card_js_shows_the_open_undo_and_no_second_button():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js')
    text = open(path, encoding='utf-8').read()
    assert 'Undo requested, waiting for approval' in text
    assert 'Change request #${Number(card.undo_ticket_id)}' in text
    assert "'Change request #'+undo.ticket_id+' opened" in text
