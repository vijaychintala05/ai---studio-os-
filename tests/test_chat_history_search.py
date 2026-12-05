"""Section G: past conversations search and filters (endpoint /api/chat/sessions with filter parameters). Fictional data only."""
from sqlalchemy import select

from studioos.db import ApprovalTicket, ApprovalTicketItem, ChatMessage, ChatSession, SessionLocal, User


def _seed():
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == 'admin')).first()
        # chat 1: a sand expense with an amount, linked to a change request
        s1 = ChatSession(id='hist-sand', user_id=user.id, pending=None)
        db.add(s1); db.flush()
        m1 = ChatMessage(session_id=s1.id, user_id=user.id, speaker='user', content='Expense: sand and cement 12500 rupees')
        db.add(m1); db.flush()
        t1 = ApprovalTicket(session_id=s1.id, submitter_id=user.id, status='draft')
        db.add(t1); db.flush()
        db.add(ApprovalTicketItem(ticket_id=t1.id, item_type='finance_expense', status='pending',
                                  after_data={'amount_paise': 1250000, 'note': 'sand and cement'},
                                  source_message_id=m1.id))
        # chat 2: a file-only chat, no change request
        s2 = ChatSession(id='hist-photo', user_id=user.id, pending=None)
        db.add(s2); db.flush()
        db.add(ChatMessage(session_id=s2.id, user_id=user.id, speaker='user', content='Attached slab-photo.jpg'))
        db.commit()


def test_titles_and_status_for_each_chat(admin):
    _seed()
    r = admin.get('/api/chat/sessions', params={'sort': 'newest'})
    assert r.status_code == 200, r.text
    body = r.json()
    by_id = {row['id']: row for row in body['items']}
    assert by_id['hist-photo']['title'] == 'File: slab-photo.jpg'       # defect 93: not "Attached files"
    assert by_id['hist-photo']['status'] == 'Question only'
    assert by_id['hist-sand']['status'] == 'Open draft'
    assert by_id['hist-sand']['amount_paise'] == 1250000                   # integer paise
    assert 'next_cursor' in body and 'facets' in body and 'reads' in body


def test_status_and_kind_filters_and_facets(admin):
    _seed()
    open_only = admin.get('/api/chat/sessions', params={'status': 'Open draft'}).json()
    assert {row['id'] for row in open_only['items']} == {'hist-sand'}
    expense = admin.get('/api/chat/sessions', params={'kind': 'Expense or bill'}).json()
    assert {row['id'] for row in expense['items']} == {'hist-sand'}
    assert expense['facets']['kind']['Expense or bill'] >= 1
    assert expense['reads'].startswith('Showing chats about expense or bill')


def test_words_in_the_search_box_match_the_text(admin):
    _seed()
    body = admin.get('/api/chat/sessions', params={'q': 'cement'}).json()
    assert {row['id'] for row in body['items']} == {'hist-sand'}
    assert 'cement' in body['items'][0]['snippet'].lower()
    assert 'that mention cement' in body['reads']


def test_amount_range_uses_paise(admin):
    _seed()
    body = admin.get('/api/chat/sessions', params={'min_paise': 1000000}).json()
    assert {row['id'] for row in body['items']} == {'hist-sand'}
    none = admin.get('/api/chat/sessions', params={'min_paise': 5000000}).json()
    assert none['total'] == 0
