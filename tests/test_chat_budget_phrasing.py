"""Section A, defect 70: 'Villa A budget' and 'what is the budget for Villa A?' get the same budget answer.
This pins the server answer. The browser path that failed in the review was not reproduced here."""
from tests.conftest import write, approved_form


def ask(client, text):
    r = write(client, 'post', '/api/chat', {'message': text})
    assert r.status_code == 200, r.text
    return r.json()['reply']


def test_short_and_long_budget_questions_get_the_same_budget_answer(client, admin):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Pinned Budget Site', 'budget': '10000'})
    short = ask(client, 'Fictional Pinned Budget Site budget')
    long = ask(client, 'what is the budget for Fictional Pinned Budget Site?')
    assert 'approved budget' in short.casefold(), short
    assert short == long
