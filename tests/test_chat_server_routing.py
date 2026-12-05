"""Section A: the server, not the browser, decides whether a message is a report question. Fictional data only."""
import os

from tests.conftest import write, approved_form


def chat(client, message, sid=None):
    body = {'message': message, 'report_view': True}   # what the browser sends
    if sid:
        body['session_id'] = sid
    r = write(client, 'post', '/api/chat', body)
    assert r.status_code == 200, r.text
    return r.json()


def _seed(admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Routed Site', 'budget': '10000'}).json()['id']
    approved_form(admin, 'post', '/api/tasks', {'project_id': p, 'title': 'Routed pour'})


def test_a_report_question_sent_to_chat_gets_the_report(admin):
    _seed(admin)
    reply = chat(admin, 'how many tasks are open at Fictional Routed Site?')
    assert reply['view_answer']['status'] == 'ok'
    assert reply['view_question'] == 'how many tasks are open at Fictional Routed Site?'
    assert 'CHAT-VIEW-QUESTION' not in reply['reply']
    rows = admin.get(f"/api/chat/history/{reply['session_id']}").json()['messages']
    assert [m['speaker'] for m in rows] == ['user', 'assistant']
    assert 'CHAT-VIEW-QUESTION' not in rows[1]['content']


def test_a_follow_up_also_returns_the_report_without_the_marker(admin):
    _seed(admin)
    first = chat(admin, 'how many tasks are open at Fictional Routed Site?')
    second = chat(admin, 'and for Fictional Routed Site only', first['session_id'])
    assert second.get('view_answer', {}).get('status') == 'ok'
    assert 'CHAT-VIEW-QUESTION' not in second['reply']


def test_an_entry_is_not_treated_as_a_report(admin):
    _seed(admin)
    reply = chat(admin, 'Add task: check the routed formwork at Fictional Routed Site')
    assert 'view_answer' not in reply


def test_the_browser_only_sends_text():
    static = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')
    views = open(os.path.join(static, 'views.js'), encoding='utf-8').read()
    assert '/api/views/classify' not in views
    assert 'whichKind' not in views
    assert 'view_answer' in open(os.path.join(static, 'chat.js'), encoding='utf-8').read()
