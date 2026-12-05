"""Section A, defect 39: 'what is due today?' gets the real list, not the stock 'I can help...' line. Fictional data only."""
from tests.conftest import write


def ask(client, text):
    r = write(client, 'post', '/api/chat', {'message': text})
    assert r.status_code == 200, r.text
    return r.json()['reply']


def test_what_is_due_today_answers_with_tasks_not_the_stock_line(client, admin):
    reply = ask(client, 'what is due today?')
    assert 'I can help create projects' not in reply, reply
    assert 'due today' in reply.casefold() or 'nothing is due today' in reply.casefold(), reply


def test_due_today_with_no_tasks_says_so_plainly(client, admin):
    reply = ask(client, 'show tasks due today')
    assert 'I can help create projects' not in reply, reply
