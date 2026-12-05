"""Section B, defect 68: a line about your own edit reads 'You edited ...', not your name. Fictional data only."""
from sqlalchemy import select
from studioos.db import ChatMessage, ChatSession, SessionLocal, User
from studioos.tickets import person


def test_your_own_edit_reads_you(client, admin):
    sid = 'sys-line-test-session'
    with SessionLocal() as db:
        me = db.scalars(select(User).where(User.role == 'admin')).first()
        db.add(ChatSession(id=sid, user_id=me.id, pending=None))
        db.flush()
        db.add(ChatMessage(session_id=sid, user_id=me.id, speaker='system',
                           content=f'{person(me)} edited the task: Due to 6 Dec'))
        db.commit()
    r = client.get(f'/api/chat/history/{sid}')
    assert r.status_code == 200, r.text
    contents = [m['content'] for m in r.json()['messages'] if m['speaker'] == 'system']
    assert contents and contents[0].startswith('You edited the task'), contents
