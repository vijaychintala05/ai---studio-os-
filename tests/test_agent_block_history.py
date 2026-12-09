"""Tables and charts shown by the AI stay with the conversation, and hide when the person's access changes.
Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import ChatBlockSnapshot, Project, SessionLocal
from tests.conftest import write
from tests.test_agent_chat_wiring import scripted  # noqa: F401  (fixture)
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


def _ask(admin, scripted, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    replies, _ = scripted
    replies.append({'content': [{'type': 'tool_use', 'id': 't1', 'name': 'query',
                                 'input': {'sql': 'SELECT title, progress FROM tasks ORDER BY id'}}]})
    replies.append({'content': [{'type': 'tool_use', 'id': 't2', 'name': 'show',
                                 'input': {'kind': 'table', 'title': 'Open tasks'}}]})
    replies.append({'content': [{'type': 'text', 'text': 'Here are the tasks.'}]})
    r = write(admin, 'post', '/api/chat', {'message': 'What are the tasks?'})
    assert r.status_code == 200, r.text
    return r.json()


def _history(admin, session_id):
    messages = admin.get(f'/api/chat/history/{session_id}').json()['messages']
    return next(m for m in reversed(messages) if m['speaker'] == 'assistant')


def test_blocks_come_back_when_the_conversation_is_reopened(admin, world, scripted, monkeypatch):  # noqa: F811
    reply = _ask(admin, scripted, monkeypatch)
    assert reply['blocks'] and reply['blocks'][0]['title'] == 'Open tasks'
    saved = _history(admin, reply['session_id'])
    assert saved['blocks'] == reply['blocks'] and 'blocks_unavailable' not in saved


def test_blocks_are_hidden_once_the_persons_access_has_changed(admin, world, scripted, monkeypatch):  # noqa: F811
    reply = _ask(admin, scripted, monkeypatch)
    with SessionLocal() as db:
        db.add(Project(name='Fictional New Project', stage='Design'))     # the admin's visible projects change
        db.commit()
    saved = _history(admin, reply['session_id'])
    assert 'blocks' not in saved and saved['blocks_unavailable'] is True


def test_a_tampered_snapshot_is_not_shown(admin, world, scripted, monkeypatch):  # noqa: F811
    reply = _ask(admin, scripted, monkeypatch)
    with SessionLocal() as db:
        row = db.scalar(select(ChatBlockSnapshot))
        row.payload = [{'kind': 'table', 'title': 'x', 'columns': ['a'], 'rows': [[1, 2]], 'script': '<img onerror=1>'}]
        db.commit()
    saved = _history(admin, reply['session_id'])
    assert 'blocks' not in saved and saved['blocks_unavailable'] is True


def test_a_reply_without_blocks_saves_no_snapshot(admin, world, scripted, monkeypatch):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    replies, _ = scripted
    replies.append({'content': [{'type': 'text', 'text': 'There is nothing to show.'}]})
    write(admin, 'post', '/api/chat', {'message': 'What is going on?'})
    with SessionLocal() as db:
        assert db.scalar(select(ChatBlockSnapshot.message_id)) is None
