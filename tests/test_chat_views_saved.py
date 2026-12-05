"""Section A, server-side routing: an answer to a report question is saved in the conversation, so it survives a reload.
Fictional data only. Written before the change."""
from tests.conftest import write, approved_form


def ask_view(client, question, session_id=None):
    body = {'question': question}
    if session_id:
        body['session_id'] = session_id
    r = write(client, 'post', '/api/views/ask', body)
    assert r.status_code == 200, r.text
    return r.json()


def history(client, sid):
    r = client.get(f'/api/chat/history/{sid}')
    assert r.status_code == 200, r.text
    return r.json()['messages']


def test_answer_to_a_report_question_is_saved_and_survives_reload(client, admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Saved Site', 'budget': '10000'}).json()['id']
    approved_form(admin, 'post', '/api/tasks', {'project_id': p, 'title': 'Saved answer pour'})
    out = ask_view(client, 'how many tasks are open at Fictional Saved Site?')
    assert out['status'] == 'ok'
    sid = out['session_id']
    messages = history(client, sid)
    assert [m['speaker'] for m in messages] == ['user', 'assistant'], messages
    assert messages[0]['content'] == 'how many tasks are open at Fictional Saved Site?'
    assert messages[1]['content'].strip(), 'the answer text was not saved'
    assert 'CHAT-VIEW-QUESTION' not in messages[1]['content']


def test_a_second_report_question_joins_the_same_conversation(client, admin):
    first = ask_view(client, 'how many tasks are open at Fictional Saved Site?')
    second = ask_view(client, 'how many tasks are open at Fictional Saved Site?', session_id=first['session_id'])
    assert second['session_id'] == first['session_id']
    assert len(history(client, first['session_id'])) == 4


def test_a_follow_up_keeps_the_question_and_changes_only_the_place(client, admin):
    a = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Follow Site', 'budget': '10000'}).json()['id']
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Other Site', 'budget': '10000'})
    approved_form(admin, 'post', '/api/tasks', {'project_id': a, 'title': 'Follow pour'})
    first = ask_view(client, 'how many tasks are open at Fictional Follow Site?')
    sid = first['session_id']
    r = write(client, 'post', '/api/chat', {'message': 'and for Fictional Other Site only', 'session_id': sid})
    assert r.status_code == 200, r.text
    saved = [m['content'] for m in history(client, sid) if m['speaker'] == 'assistant']
    import json
    from studioos.chat_views import VIEW_MARK
    from studioos.db import ChatMessage, SessionLocal
    from sqlalchemy import select
    with SessionLocal() as db:
        contents = db.scalars(select(ChatMessage.content).where(ChatMessage.session_id == sid,
                                                              ChatMessage.speaker == 'assistant').order_by(ChatMessage.id)).all()
    last = json.loads(contents[-1].partition(VIEW_MARK)[2])['question']
    assert 'Fictional Other Site' in last and 'Fictional Follow Site' not in last, last
    assert last.startswith('how many tasks are open at'), last
