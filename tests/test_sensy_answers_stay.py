"""Being given a project takes nothing away, so Sensy's earlier answers stay. Losing one, or another role, hides them.
Fictional data only."""
import pytest
from sqlalchemy import select

from studioos.chat_query import scope_key, scopes_still_covered
from studioos.db import ChatBlockSnapshot, ChatMessage, Project, SessionLocal, User
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, make_records  # noqa: F401 (fixture)
from tests.test_chat_memory import model_context, turn
from tests.test_v0100_one_graph import add_user, client_for

HIDDEN = 'You no longer have access to the sources for this reply.'
TABLE = {'kind': 'table', 'title': 'Fictional sites', 'columns': ['Site'], 'rows': [['Lake House']]}


def add_project(name):
    with SessionLocal() as db:
        project = Project(name=name, stage='Design')
        db.add(project)
        db.commit()
        return project.id


def members(admin, project, *user_ids):
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': list(user_ids)}).status_code == 200


def last_reply(client, session_id):
    return client.get('/api/chat/history/' + session_id).json()['messages'][-1]


def with_table(message_id, username):
    """The reply also showed a table, stored with the person's access at that moment."""
    from studioos.main import _access_scope
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        db.add(ChatBlockSnapshot(message_id=message_id, scope=_access_scope(db, user), payload=[TABLE]))
        db.commit()


def test_the_owners_earlier_answers_stay_after_new_projects(admin):
    first = turn(admin, 'Show my open tasks')
    with_table(first['message_id'], 'admin')
    before = last_reply(admin, first['session_id'])
    assert before['content'] == 'No open task is given to you.' and before['blocks']
    for name in ('Fictional Lake House', 'Pretend Hill Office'):
        add_project(name)
        after = last_reply(admin, first['session_id'])
        assert after['content'] == before['content'] and after['blocks'] == before['blocks']
    found = admin.get('/api/chat/sessions', params={'q': 'open task is given'})
    assert found.status_code == 200 and first['session_id'] in found.text


def test_staff_keep_answers_when_given_a_project_and_lose_them_with_one(admin):
    older, first = add_project('Fictional Old Villa'), add_project('Fictional Lake House')
    user_id = add_user(admin, 'fictional.staying', 'architect')
    members(admin, first, user_id)
    with client_for('fictional.staying') as staff:
        asked = turn(staff, 'Show my open tasks')
        sid, words = asked['session_id'], asked['reply']
        with_table(asked['message_id'], 'fictional.staying')
        members(admin, older, user_id)                              # an older project, given later
        assert last_reply(staff, sid)['content'] == words and last_reply(staff, sid)['blocks']
        members(admin, older)
        newer = add_project('Fictional New Office')
        members(admin, newer, user_id)
        assert last_reply(staff, sid)['content'] == words
        members(admin, first)                                       # the project the answer was written under is taken away
        gone = last_reply(staff, sid)
        assert gone['content'] == HIDDEN and not gone.get('blocks')
        assert sid not in staff.get('/api/chat/sessions', params={'q': words[:20]}).text


def test_another_role_still_hides_earlier_answers(admin):
    user_id = add_user(admin, 'fictional.moving', 'manager')
    with client_for('fictional.moving') as staff:
        sid = turn(staff, 'Show my open tasks')['session_id']
        with SessionLocal() as db:
            db.get(User, user_id).role = 'accountant'
            db.commit()
        assert last_reply(staff, sid)['content'] == HIDDEN


def test_sensy_remembers_the_conversation_after_a_project_is_added(admin, ai):
    make_records(admin)
    ai['answer'] = {'intent': 'answer', 'reply': 'We looked at the Lake House first.'}
    sid = turn(admin, 'Could you describe the first site?')['session_id']
    add_project('Fictional New Office')
    ai['answer'] = {'intent': 'answer', 'reply': 'It has two fictional floors.'}
    turn(admin, 'And how many floors?', sid)
    assert 'We looked at the Lake House first.' in model_context(ai)


@pytest.mark.parametrize('role, then, today, kept', [
    ('architect', {1, 2}, {1, 2}, True),
    ('architect', {1, 2}, {1, 2, 3, 4, 5}, True),       # several new projects
    ('architect', {2, 5}, {1, 2, 5}, True),             # one older project given later
    ('architect', set(), {1, 2}, True),
    ('architect', {1, 2}, {1}, False),
    ('architect', {1, 2}, {1, 3, 4}, False),            # one lost, others gained
    ('manager', {1, 2}, {1, 2}, False),
])
def test_only_access_that_lost_nothing_counts(role, then, today, kept):
    assert (scope_key(role, then) in scopes_still_covered('architect', today)) is kept
