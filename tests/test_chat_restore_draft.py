"""J5: a draft discarded from the chat can be restored, as new rows. J3: chat opened on a project is about it. Fictional data."""
from pathlib import Path

from studioos.db import ApprovalTicketItem, SessionLocal

from .conftest import write
from .test_v0914_chart_of_accounts import chat


def discard(client, reply):
    for item in reply['preview']['items']:
        r = write(client, 'post', f"/api/tickets/items/{item['id']}/reject", {'note': 'Discarded from the chat'})
        assert r.status_code == 200, r.text


def rows(ticket_id):
    with SessionLocal() as db:
        found = db.query(ApprovalTicketItem).filter(ApprovalTicketItem.ticket_id == ticket_id).order_by(ApprovalTicketItem.id).all()
        return [(i.id, i.status, i.after_data) for i in found]


def test_restore_adds_a_new_waiting_row_and_keeps_the_discarded_one(admin):
    reply = chat(admin, 'Create a project called Fictional Restore House')
    ticket = reply['preview']['id']
    discard(admin, reply)
    before = rows(ticket)
    r = write(admin, 'post', f'/api/tickets/{ticket}/restore-draft', {})
    assert r.status_code == 200, r.text
    assert r.json()['can_approve'] is True, r.json()['reason']
    after = rows(ticket)
    assert after[:len(before)] == before
    assert [status for _, status, _ in after] == ['rejected', 'pending']
    assert after[1][2] == before[0][2]
    assert write(admin, 'post', f'/api/tickets/{ticket}/restore-draft', {}).status_code == 409


def test_only_a_discarded_draft_can_be_restored(admin):
    reply = chat(admin, 'Create a project called Fictional Open House')
    assert write(admin, 'post', f"/api/tickets/{reply['preview']['id']}/restore-draft", {}).status_code == 409
    assert write(admin, 'post', '/api/tickets/999999/restore-draft', {}).status_code == 404


def test_the_chat_offers_restore_and_takes_the_open_project():
    static = Path('studioos/static')
    chat_js = (static / 'chat.js').read_text(encoding='utf-8')
    assert 'cx-restore-draft' in chat_js and '/restore-draft' in chat_js
    assert 'ovScopeFromPage' in (static / 'overlays.js').read_text(encoding='utf-8')
    assert 'ovScopeFromPage' in (static / 'sense_ux.js').read_text(encoding='utf-8')
