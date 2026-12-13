"""M53: only visible proposals still needing review belong in chat's approval list."""
import re

from studioos.db import ApprovalTicketItem, SessionLocal
from .conftest import write
from .test_chat_actions import say
from .test_v018_time_app import staff


def test_chat_pending_approvals_distinguishes_review_from_other_queue_states(admin):
    drafts = {label: say(admin, f'Create project Fictional {label} Villa with budget ₹10 lakh')
              for label in ('Pending', 'Mixed', 'Rejected', 'Returned', 'Approved')}
    decisions = {'Mixed': 'reject', 'Rejected': 'reject', 'Returned': 'return', 'Approved': 'approve'}
    for label, decision in decisions.items():
        item_id = drafts[label]['item_id']
        response = write(admin, 'post', f'/api/tickets/items/{item_id}/{decision}',
                         {'note': 'Fictional review decision'})
        assert response.is_success, response.text
    with SessionLocal() as db:
        db.add(ApprovalTicketItem(ticket_id=drafts['Mixed']['ticket_id'],
                                  item_type='create_project', after_data={'name': 'Fictional Annex'}))
        db.commit()

    def waiting(client):
        return set(map(int, re.findall(r'(?m)^#(\d+):', say(client, 'What approvals are waiting?')['reply'])))

    assert waiting(admin) == {drafts[label]['ticket_id'] for label in ('Pending', 'Mixed')}
    queue = admin.get('/api/tickets?waiting=true').json()
    assert {ticket['id'] for ticket in queue} == {
        drafts[label]['ticket_id'] for label in ('Pending', 'Mixed', 'Returned', 'Approved')
    }
    architect, _ = staff(admin, 'fict-m53-architect', 'architect')
    try:
        assert waiting(architect) == set()
    finally:
        architect.close()
