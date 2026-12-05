"""Every money entry needs an account from the chart of accounts before it can be approved. Fictional data only."""
from uuid import uuid4

import pytest

from studioos.db import ApprovalTicket, ApprovalTicketItem, ChatSession, SessionLocal, User
from studioos.main import ticket_view

REASON = 'Choose an account from the chart of accounts.'

MISSING = [
    ('finance_expense', {'amount_paise': 50000, 'expense_account_id': None}),
    ('finance_expense', {'amount_paise': 50000}),
    ('finance_direct_bill', {'lines': [{'account_id': None, 'amount_paise': 50000}]}),
    ('finance_direct_bill', {'lines': []}),
    ('sales_invoice', {'lines': [{'amount_paise': 50000}]}),
    ('sales_receipt', {'amount_paise': 50000}),
    ('sales_advance', {'amount_paise': 50000, 'deposit_account_id': 1}),
]


def view(item_type, after):
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == 'admin').one()
        chat = ChatSession(id=uuid4().hex, user_id=user.id)
        db.add(chat)
        db.flush()
        ticket = ApprovalTicket(session_id=chat.id, submitter_id=user.id, status='draft', summary='Fictional entry')
        db.add(ticket)
        db.flush()
        db.add(ApprovalTicketItem(ticket_id=ticket.id, item_type=item_type, after_data=after, status='pending'))
        db.flush()
        result = ticket_view(db, user, ticket)
        db.rollback()
        return result


@pytest.mark.parametrize('item_type,after', MISSING)
def test_approve_is_off_without_an_account(client, admin, item_type, after):
    result = view(item_type, after)
    assert result['can_approve'] is False
    assert result['items'][0]['can_approve'] is False
    assert result['reason'] == REASON


@pytest.mark.parametrize('item_type,after', [
    ('finance_expense', {'amount_paise': 50000, 'expense_account_id': 1}),
    ('finance_direct_bill', {'lines': [{'account_id': 1, 'amount_paise': 50000}]}),
    ('sales_invoice', {'lines': [{'income_account_id': 1}]}),
    ('sales_receipt', {'deposit_account_id': 1}),
    ('sales_advance', {'deposit_account_id': 1, 'advance_account_id': 2}),
])
def test_approve_stays_on_with_an_account(client, admin, item_type, after):
    result = view(item_type, after)
    assert result['can_approve'] is True, result['reason']
