"""Section A (plan): greetings, thanks and short answers get a plain reply, saved in history, and never create a draft.
Fictional data only. Written before the change: the first run fails for the reason in each test's name."""
import pytest

from studioos import chat_small_talk
from studioos.db import ChatMessage, ChatSession, SessionLocal
from tests.conftest import write


def say(client, text, session_id=None):
    body = {'message': text}
    if session_id:
        body['session_id'] = session_id
    r = write(client, 'post', '/api/chat', body)
    assert r.status_code == 200, r.text
    return r.json()


def test_plain_reply_table_covers_greetings_thanks_and_acknowledgements():
    assert chat_small_talk.reply_for('hi') == chat_small_talk.GREETING
    assert chat_small_talk.reply_for('Good morning!') == chat_small_talk.GREETING
    assert chat_small_talk.reply_for('thanks') == chat_small_talk.THANKS
    assert chat_small_talk.reply_for('ok') == chat_small_talk.ACKNOWLEDGE
    assert chat_small_talk.reply_for('yes') == chat_small_talk.YES


@pytest.mark.parametrize('text', [
    'hi, add task: Fix gate at Villa A',          # carries a detail: never matched
    'Paid ₹ 500 for sand',                        # a record
    'thanks for the Villa A budget',              # names a project
    'what is due today?',                         # a question
    'make it due friday',                         # an edit of a draft
    '',
])
def test_messages_with_detail_are_never_small_talk(text):
    assert chat_small_talk.reply_for(text) is None


def test_greeting_gets_a_plain_reply_and_creates_no_draft(client, admin):
    reply = say(client, 'hi')
    assert reply['reply'] == chat_small_talk.GREETING
    assert 'preview' not in reply and 'ticket_id' not in reply


def test_greeting_is_saved_in_history_so_it_survives_a_reload(client, admin):
    sid = say(client, 'thanks')['session_id']
    with SessionLocal() as db:
        rows = db.query(ChatMessage).filter(ChatMessage.session_id == sid).order_by(ChatMessage.id).all()
        assert [row.speaker for row in rows] == ['user', 'assistant']
        assert rows[1].content == chat_small_talk.THANKS


def test_small_talk_does_not_answer_a_pending_question(client, admin):
    # "yes" is an answer when the chat has asked a question. It must reach the question, not the plain reply.
    sid = say(client, 'Paid ₹ 900 for paint at Villa A')['session_id']
    with SessionLocal() as db:
        session = db.get(ChatSession, sid)
        session.pending = {'kind': 'test-pending'}
        db.commit()
    reply = say(client, 'yes', session_id=sid)
    assert reply['reply'] != chat_small_talk.YES


def test_approve_cancel_and_undo_point_to_the_button_and_never_act():
    # Section A, defect 37: approval stays a button press. Chat says where the button is and changes nothing.
    assert chat_small_talk.reply_for('approve it') == chat_small_talk.APPROVE
    assert chat_small_talk.reply_for('Yes, approve it.') == chat_small_talk.APPROVE
    assert chat_small_talk.reply_for('cancel that') == chat_small_talk.CANCEL
    assert chat_small_talk.reply_for('undo') == chat_small_talk.UNDO
    assert 'Approve and save' in chat_small_talk.APPROVE
    assert 'Discard' in chat_small_talk.CANCEL
    assert 'Undo' in chat_small_talk.UNDO


def test_approve_with_a_detail_is_not_small_talk():
    assert chat_small_talk.reply_for('approve the Villa A expense') is None
