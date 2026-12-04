"""A project naming a client who is not in contacts drafts that client first, in the same ticket."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import Party, Project, SessionLocal
from .conftest import write
from .test_v098_universal_accounting import finance_setup
from .test_v0914_chart_of_accounts import approve, chat

NAME = 'Fictional Asha Rao'


def _items(admin, ticket_id):
    return admin.get(f'/api/tickets/{ticket_id}').json()['items']


def _linked_once():
    with SessionLocal() as db:
        clients = db.scalars(select(Party).where(Party.name == NAME)).all()
        assert len(clients) == 1
        assert db.scalar(select(Project.client_id).where(Project.name == 'Fictional Lake House')) == clients[0].id


def test_typed_form_drafts_the_client_first(admin):
    finance_setup(admin)
    body = write(admin, 'post', '/api/projects', {'name': 'Fictional Lake House', 'client': NAME}).json()
    assert body['new_client'] == NAME
    assert [i['item_type'] for i in _items(admin, body['ticket_id'])] == ['create_client', 'create_project']
    r = write(admin, 'post', f"/api/tickets/{body['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'ok'})
    assert r.status_code == 200, r.text
    _linked_once()


def test_chat_drafts_the_client_first_and_says_so(admin):
    finance_setup(admin)
    reply = chat(admin, f'Create a project called Fictional Lake House, client is {NAME}')
    assert 'not in your contacts' in reply['reply']
    assert [i['item_type'] for i in reply['preview']['items']] == ['create_client', 'create_project']
    r = approve(admin, reply)
    assert r.status_code == 200, r.text
    _linked_once()


def test_known_client_gets_no_extra_draft(admin):
    finance_setup(admin)
    with SessionLocal() as db:
        db.add(Party(kind='client', name=NAME))
        db.commit()
    body = write(admin, 'post', '/api/projects', {'name': 'Fictional Lake House', 'client': NAME}).json()
    assert 'new_client' not in body
    assert [i['item_type'] for i in _items(admin, body['ticket_id'])] == ['create_project']


def test_a_similar_client_name_is_asked_about_not_drafted(admin):
    finance_setup(admin)
    with SessionLocal() as db:
        db.add(Party(kind='client', name=NAME))
        db.commit()
    body = write(admin, 'post', '/api/projects', {'name': 'Fictional Lake House', 'client': NAME + 'a'}).json()
    items = _items(admin, body['ticket_id'])
    assert [i['item_type'] for i in items] == ['create_project']
    assert any('near_match_existing_client' in flag for flag in items[0]['flags'])
