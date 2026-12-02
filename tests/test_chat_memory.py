"""Chat history remains intact while model memory follows current access."""
from datetime import timedelta
import json

from sqlalchemy import create_engine, inspect, select, text

from studioos.db import ChatMessage, ChatSession, ContextSummary, SessionLocal, now
from studioos.migrations import LATEST_VERSION, apply_migrations
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, make_records  # noqa: F401 (fixture)
from tests.test_v0100_one_graph import add_user, client_for


def turn(client, message, session_id=''):
    response = write(client, 'post', '/api/chat', {'message': message, 'session_id': session_id})
    assert response.status_code == 200, response.text
    return response.json()


def model_context(ai):
    system = json.loads(ai['sent'][-1])['messages'][0]['content']
    return system.partition('Historical conversation notes')[2]


def test_manager_follow_up_can_reference_the_earlier_reply(admin, ai):
    make_records(admin)
    add_user(admin, 'fictional.manager', 'manager')
    with client_for('fictional.manager') as manager:
        ai['answer'] = {'intent': 'answer', 'reply': 'We looked at the Lake House first.'}
        first = turn(manager, 'Could you describe the first site?')

        def answer(request):
            assert 'We looked at the Lake House first.' in request
            return {'intent': 'answer', 'reply': 'The other job is the Pretend Hill Office.'}

        ai['answer'] = answer
        second = turn(manager, 'And the other one?', first['session_id'])
    assert 'Pretend Hill Office' in second['reply']
    assert 'Could you describe the first site?' in model_context(ai)


def test_losing_a_project_removes_replies_and_summaries_even_if_access_returns(admin, ai):
    first_site, second_site = make_records(admin)
    user_id = add_user(admin, 'fictional.architect', 'architect')
    paths = [f'/api/projects/{project}/members' for project in (first_site, second_site)]
    for path in paths:
        assert write(admin, 'put', path, {'user_ids': [user_id]}).status_code == 200
    with client_for('fictional.architect') as staff:
        ai['answer'] = {'intent': 'answer', 'reply': 'The Pretend Hill Office has a private drawing review.'}
        initial = turn(staff, 'Could you look at both drawings? Ravi Not Real asked for a review.')
        sid = initial['session_id']
        with SessionLocal() as db:
            db.add(ContextSummary(session_id=sid, through_message_id=initial['message_id'],
                                  summary='A fictional summary of the private drawing review at Pretend Hill Office.'))
            db.commit()
        assert write(admin, 'put', paths[1], {'user_ids': []}).status_code == 200
        ai['answer'] = {'intent': 'answer', 'reply': 'I can help with the site you can see.'}
        turn(staff, 'And the one still assigned to me?', sid)
        assert 'Pretend Hill Office' not in ai['sent'][-1]
        assert 'Ravi Not Real' not in ai['sent'][-1]
        assert 'private drawing review' not in model_context(ai)
        assert 'Could you look at both drawings?' in model_context(ai)
        history = staff.get('/api/chat/history/' + sid).json()['messages']
        assert 'Ravi Not Real asked for a review.' in history[0]['content']
        assert write(admin, 'put', paths[1], {'user_ids': [user_id]}).status_code == 200
        turn(staff, 'Could you tell me what you found before?', sid)
        assert 'private drawing review' not in model_context(ai)
        assert 'Could you look at both drawings?' in model_context(ai)
    with SessionLocal() as db:
        assert db.get(ChatSession, sid).memory_scope_hash is None


def test_reply_memory_expires_without_dropping_the_persons_own_words(admin, ai):
    make_records(admin)
    ai['answer'] = {'intent': 'answer', 'reply': 'This is an older fictional finish suggestion.'}
    first = turn(admin, 'Could you compare the finish samples?')
    sid = first['session_id']
    with SessionLocal() as db:
        db.get(ChatSession, sid).created_at = now() - timedelta(hours=24)
        db.commit()
    ai['answer'] = {'intent': 'answer', 'reply': 'Please tell me which finish you are referring to.'}
    turn(admin, 'Which of those should I choose?', sid)
    assert 'older fictional finish suggestion' not in model_context(ai)
    assert 'Could you compare the finish samples?' in model_context(ai)


def test_regenerate_resends_redacted_words_after_access_changes(admin, ai):
    project, _ = make_records(admin)
    user_id = add_user(admin, 'fictional.regeneration', 'architect')
    membership = f'/api/projects/{project}/members'
    assert write(admin, 'put', membership, {'user_ids': [user_id]}).status_code == 200
    message = 'Could you suggest a finish for Asha Made Up?'
    with client_for('fictional.regeneration') as staff:
        first = turn(staff, message)
        assert write(admin, 'put', membership, {'user_ids': []}).status_code == 200
        result = write(staff, 'post', '/api/chat', {
            'message': message, 'session_id': first['session_id'], 'revision': 'regenerate',
            'revise_reply_id': first['message_id'],
        })
        assert result.status_code == 200, result.text
        assert result.json()['replaced_messages'] == [first['user_message_id'], first['message_id']]
        request = json.loads(ai['sent'][-1])['messages'][-1]['content']
        assert 'suggest a finish for [client name]' in request
        assert 'Asha Made Up' not in ai['sent'][-1]


def test_forget_leaves_history_and_disables_all_earlier_context(admin, ai):
    make_records(admin)
    ai['answer'] = {'intent': 'answer', 'reply': 'Try the fictional gray finish.'}
    first = turn(admin, 'Could you suggest a paint finish?')
    sid = first['session_id']
    path = '/api/chat/history/' + sid
    original = admin.get(path).json()['messages']
    add_user(admin, 'fictional.viewer', 'viewer')
    with client_for('fictional.viewer') as viewer:
        assert write(viewer, 'post', '/api/chat/forget', {'session_id': sid}).status_code == 404
    for _ in range(2):
        assert write(admin, 'post', '/api/chat/forget', {'session_id': sid}).json() == {'memory_forgotten': True}
    history = admin.get(path).json()
    assert history['messages'] == original and history['memory_forgotten']
    ai['answer'] = {'intent': 'answer', 'reply': 'Tell me what you would like to check.'}
    turn(admin, 'What did we discuss earlier?', sid)
    assert not model_context(ai)
    assert len(admin.get(path).json()['messages']) == 4


def test_memory_columns_upgrade_matches_fresh_and_old_history_is_not_trusted(tmp_path):
    old = create_engine(f'sqlite:///{tmp_path / "before_memory.db"}')
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    try:
        apply_migrations(old)
        with old.begin() as conn:
            conn.execute(text('ALTER TABLE chat_sessions DROP COLUMN memory_scope_hash'))
            conn.execute(text('ALTER TABLE chat_sessions DROP COLUMN memory_forgotten'))
            conn.execute(text('ALTER TABLE chat_messages DROP COLUMN memory_words'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 76'))
            conn.execute(text("INSERT INTO chat_sessions(id,created_at) VALUES ('fictional-legacy', CURRENT_TIMESTAMP)"))
        apply_migrations(old)
        apply_migrations(fresh)

        def columns(engine, table):
            return {c['name']: (str(c['type']), c['nullable'], c['default'])
                    for c in inspect(engine).get_columns(table)}

        assert columns(old, 'chat_sessions') == columns(fresh, 'chat_sessions')
        assert columns(old, 'chat_messages') == columns(fresh, 'chat_messages')
        with old.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
            row = conn.execute(select(ChatSession.memory_scope_hash, ChatSession.memory_forgotten)).one()
            assert row == (None, False)
            assert conn.execute(select(ChatMessage.memory_words)).all() == []
    finally:
        old.dispose()
        fresh.dispose()
