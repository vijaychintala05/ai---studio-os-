"""Suggestions follow the reply and never repeat what was just asked; examples name no particular record."""
from types import SimpleNamespace

from studioos import chat_actions, chat_converse
from studioos.chat_controls import next_questions

ADMIN = SimpleNamespace(role='admin')
STAFF = SimpleNamespace(role='designer')


def reply(text='Here you go.'):
    return {'message_id': 1, 'reply': text}


def test_never_repeats_what_was_just_asked():
    for asked in ('Show my open tasks', 'show my projects?', 'Show pending approvals'):
        got = [q.lower() for q in next_questions(ADMIN, reply(), asked)]
        assert got and asked.lower().rstrip('?') not in got


def test_depends_on_the_topic():
    assert next_questions(ADMIN, reply(), 'what bills are due')[0] == 'Show recent payments'
    assert next_questions(ADMIN, reply(), 'show my projects')[0] == 'Show my open tasks'
    assert 'Show recent payments' not in next_questions(STAFF, reply(), 'what bills are due')


def test_examples_name_no_particular_record():
    text = ' '.join(chat_actions.EXAMPLES.values()) + chat_converse.LOST
    for name in ('Kapoor', 'Lake House', 'Asha', 'Residency', 'Tile House'):
        assert name not in text
