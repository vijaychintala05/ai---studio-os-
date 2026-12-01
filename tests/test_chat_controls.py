"""The chat controls only operate on the signed-in person's replies."""
from sqlalchemy import create_engine, inspect, select, text

from studioos.chain import verify
from studioos.db import ChatFeedback, ChatMessage, ChatRevision, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, ask, make_records  # noqa: F401 (fixture)
from tests.test_v0100_one_graph import add_user, client_for


def test_feedback_is_private_and_survives_reopening(admin, ai):
    make_records(admin)
    result = ask(admin)
    history_url = '/api/chat/history/' + result['session_id']
    history = admin.get(history_url).json()
    user_message, reply = history['messages']
    assert result['message_id'] == reply['id']
    assert reply['feedback'] is None
    assert len(result['suggestions']) == 3

    def rate(client, message_id, rating, reason=''):
        return write(client, 'post', '/api/chat/feedback', {
            'message_id': message_id, 'rating': rating, 'reason': reason,
        })

    add_user(admin, 'fictionalviewer', 'viewer')
    viewer = client_for('fictionalviewer')
    try:
        assert rate(viewer, reply['id'], 'up').status_code == 404
        assert rate(admin, user_message['id'], 'up').status_code == 404
        assert rate(admin, reply['id'], 'maybe').status_code == 422
        assert rate(admin, reply['id'], 'down', 'login code: 000123').status_code == 422
        assert rate(admin, reply['id'], 'up').json() == {'rating': 'up', 'reason': ''}
        assert rate(admin, reply['id'], 'down', '  The answer missed my question.  ').json() == {
            'rating': 'down', 'reason': 'The answer missed my question.',
        }
        after = admin.get(history_url).json()['messages']
        assert after == [user_message, {**reply, 'feedback': {
            'rating': 'down', 'reason': 'The answer missed my question.',
        }}]
    finally:
        viewer.close()


def test_revisions_archive_the_exact_old_rows_and_refresh_model_context(admin, ai):
    make_records(admin)
    first = ask(admin, 'Could you summarize the original fictional drawings?')
    session_id = first['session_id']
    url = '/api/chat/history/' + session_id
    original = admin.get(url).json()['messages']

    def revise(result, mode, message):
        return write(admin, 'post', '/api/chat', {
            'session_id': session_id, 'revision': mode, 'revise_reply_id': result['message_id'], 'message': message,
        })

    ai['answer'] = {'intent': 'answer', 'reply': 'Here is the updated answer about finishes.'}
    changed = revise(first, 'edit', 'Could you summarize the fictional finishes?')
    assert changed.status_code == 200
    assert changed.json()['replaced_messages'] == [row['id'] for row in original]
    assert 'original fictional drawings' not in ai['sent'][-1]
    assert revise(first, 'regenerate', 'sent by mistake').status_code == 409

    ai['answer'] = {'intent': 'answer', 'reply': 'Here is another explanation of the finishes.'}
    regen = revise(changed.json(), 'regenerate', 'This message is ignored by regeneration.')
    assert regen.status_code == 200
    assert 'fictional finishes' in ai['sent'][-1]
    assert 'message is ignored' not in ai['sent'][-1]
    assert 'updated answer about finishes' not in ai['sent'][-1]
    rows = admin.get(url).json()['messages']
    assert rows[:2] == [{**row, 'superseded': True} for row in original]
    assert len(rows) == 6
    assert [row['content'] for row in rows if not row['superseded']][0] == 'Could you summarize the fictional finishes?'
    with SessionLocal() as db:
        history = db.execute(select(ChatMessage.__table__).order_by(ChatMessage.id)).mappings()
        assert verify('chat_messages', history)['ok']


def test_an_existing_draft_is_not_recreated_by_regeneration(admin, ai):
    make_records(admin)
    ai['answer'] = {'intent': 'create_task', 'data': {'project': 'Fictional Lake House', 'title': 'Check the tiles'}}
    first = ask(admin, 'Please add a task to check the tiles.')
    assert first['preview']
    before = len(ai['sent'])
    response = write(admin, 'post', '/api/chat', {
        'session_id': first['session_id'], 'message': 'Try again',
        'revision': 'regenerate', 'revise_reply_id': first['message_id'],
    })
    assert response.status_code == 409
    assert len(ai['sent']) == before


def test_controls_upgrade_matches_fresh_schema(tmp_path):
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    try:
        apply_migrations(upgraded)
        with upgraded.begin() as connection:
            ChatFeedback.__table__.drop(connection)
            ChatRevision.__table__.drop(connection)
            connection.execute(text('DELETE FROM schema_migrations WHERE version >= 74'))
        apply_migrations(upgraded)
        apply_migrations(fresh)
        old_schema, new_schema = inspect(upgraded), inspect(fresh)
        for table in ('chat_feedback', 'chat_revisions'):
            for method in ('get_columns', 'get_pk_constraint', 'get_foreign_keys', 'get_check_constraints', 'get_indexes'):
                old = getattr(old_schema, method)(table)
                new = getattr(new_schema, method)(table)
                if method == 'get_columns':
                    old = [{**row, 'type': str(row['type'])} for row in old]
                    new = [{**row, 'type': str(row['type'])} for row in new]
                assert old == new
        with upgraded.connect() as connection:
            assert connection.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
    finally:
        upgraded.dispose()
        fresh.dispose()
