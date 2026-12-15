"""AI Chat V2 PR6: which records a reply used, and hiding a reply when the person can no longer see them.
Scripted model, fictional data only."""
from __future__ import annotations

import pytest
from sqlalchemy import delete, select

from studioos import chat_sources, providers
from studioos.ai_turn_models import ChatMessageSource
from studioos.context_manager import context_for_model
from studioos.db import ChatMessage, ChatSession, Project, ProjectMember, SessionLocal, User, now
from tests.conftest import write
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)

@pytest.fixture(autouse=True)
def _chat_v2_on(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')     # reply sources exist only with AI Chat V2


NOTICE = 'Part of this answer used records you can no longer see, so it is hidden.'


def _history(db, user, session_id):
    from studioos.main import chat_history
    return {m['id']: m for m in chat_history(session_id, user=user, db=db)['messages']}


def _chat(db, username, sources_for_assistant):
    """A conversation for one person: question, an answer with the given sources, and an old answer with none."""
    user = db.scalar(select(User).where(User.username == username))
    session = ChatSession(id=f'sess-{username}', user_id=user.id, created_at=now(), memory_scope_hash='scope-x')
    db.add(session)
    db.flush()
    rows = {}
    for key, speaker, text in (('q', 'user', 'How is the lake house?'), ('a', 'assistant', 'Fictional answer using sources.'),
                               ('old', 'assistant', 'Fictional old answer, no sources recorded.')):
        message = ChatMessage(session_id=session.id, user_id=user.id, speaker=speaker, content=text)
        db.add(message)
        db.flush()
        rows[key] = message.id
    chat_sources.record_sources(db, rows['a'], sources_for_assistant)
    db.commit()
    return user, session, rows


def test_record_then_read_back_only_what_is_visible(world):  # noqa: F811
    open_id, hidden_id = world
    with SessionLocal() as db:
        user, session, rows = _chat(db, 'site.dw', {('project', open_id, ''), ('project', hidden_id, '')})
        stored = db.scalars(select(ChatMessageSource).where(ChatMessageSource.message_id == rows['a'])).all()
        assert {(s.resource_kind, s.resource_id) for s in stored} == {('project', open_id), ('project', hidden_id)}
        seen = chat_sources.visible_sources(db, user, rows['a'])
        assert [s['id'] for s in seen] == [open_id]
        assert seen[0]['label'] == 'Project: Fictional Lake House'
        admin = db.scalar(select(User).where(User.username == 'admin'))
        assert {s['id'] for s in chat_sources.visible_sources(db, admin, rows['a'])} == {open_id, hidden_id}


def test_unknown_kinds_and_repeats_are_not_stored_twice(world):  # noqa: F811
    open_id, _ = world
    with SessionLocal() as db:
        user, session, rows = _chat(db, 'site.dw', {('project', open_id, ''), ('bogus', 1, '')})
        assert chat_sources.record_sources(db, rows['a'], {('project', open_id, '')}) == 0   # already there: nothing added
        db.commit()
        assert db.scalars(select(ChatMessageSource.resource_kind).where(ChatMessageSource.message_id == rows['a'])).all() == ['project']


def test_losing_a_project_hides_the_reply_in_history_and_in_model_context(world):  # noqa: F811
    open_id, hidden_id = world
    with SessionLocal() as db:
        user, session, rows = _chat(db, 'site.dw', {('project', open_id, '')})
        before = _history(db, user, session.id)
        assert before[rows['a']]['content'] == 'Fictional answer using sources.'
        assert before[rows['a']]['sources'] == ['Project: Fictional Lake House']
        ctx = context_for_model(db, session, user.id, 'scope-x')
        assert {m['id'] for m in ctx['recent_messages']} == {rows['q'], rows['a'], rows['old']}
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))      # access is taken away
        db.commit()
        after = _history(db, user, session.id)
        assert after[rows['a']]['content'] == NOTICE
        assert after[rows['a']]['sources_hidden'] is True and 'sources' not in after[rows['a']]
        assert after[rows['old']]['content'] == 'Fictional old answer, no sources recorded.'      # no sources: as before
        assert after[rows['q']]['content'] == 'How is the lake house?'
        ctx = context_for_model(db, session, user.id, 'scope-x')
        assert {m['id'] for m in ctx['recent_messages']} == {rows['q'], rows['old']}            # not fed back to the model
        # append-only: the stored row is exactly as written
        assert db.get(ChatMessage, rows['a']).content == 'Fictional answer using sources.'


def test_admin_sees_everything_even_when_a_project_is_added_later(world):  # noqa: F811
    open_id, hidden_id = world
    with SessionLocal() as db:
        user, session, rows = _chat(db, 'admin', {('project', hidden_id, ''), ('project', 0, 'scope'), ('finance', 0, 'sales_invoices')})
        db.add(Project(name='Fictional New Villa', stage='Design'))
        db.commit()
        history = _history(db, user, session.id)
        assert history[rows['a']]['content'] == 'Fictional answer using sources.'
        assert 'Finance: sales invoices' in history[rows['a']]['sources']


def test_money_source_is_hidden_from_a_role_without_money_access(world):  # noqa: F811
    with SessionLocal() as db:
        user, session, rows = _chat(db, 'site.dw', {('finance', 0, 'sales_invoices')})
        assert _history(db, user, session.id)[rows['a']]['content'] == NOTICE


def test_a_whole_scope_answer_is_hidden_when_the_persons_projects_change(world):  # noqa: F811
    open_id, hidden_id = world
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'site.dw'))
        scope = chat_sources.current_scope(db, user)
        user, session, rows = _chat(db, 'site.dw', set())
        db.add(ChatMessageSource(message_id=rows['a'], resource_kind='project', resource_id=0, resource_key='scope', scope_hash=scope))
        db.commit()
        assert _history(db, user, session.id)[rows['a']]['content'] != NOTICE
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == user.id))
        db.commit()
        assert _history(db, user, session.id)[rows['a']]['content'] == NOTICE


def test_recording_failure_never_raises():
    class Broken:
        def begin_nested(self):
            raise RuntimeError('database trouble')
    assert chat_sources.record_sources(Broken(), 5, {('project', 1, '')}) == 0
    assert chat_sources.record_sources(Broken(), 0, {('project', 1, '')}) == 0


@pytest.fixture
def scripted(monkeypatch):
    replies = []
    monkeypatch.setenv('STUDIOOS_PROVIDER', 'claude')
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider, db=None: ('fictional-key', 'claude-haiku-5-5', ''))
    monkeypatch.setattr(providers, '_post_json', lambda url, headers, body: replies.pop(0))
    monkeypatch.setattr(providers, '_metered_live_request', lambda name, model, body, call: call()[0])
    return replies


def _ask(admin, replies):
    replies.append({'content': [{'type': 'tool_use', 'id': 't1', 'name': 'query', 'input': {
        'sql': 'SELECT id, name FROM projects ORDER BY id'}}]})
    replies.append({'content': [{'type': 'text', 'text': 'Two fictional projects exist.'}]})
    return write(admin, 'post', '/api/chat', {'message': 'List the projects.'})


def test_agent_reply_records_its_own_sources(admin, world, scripted):  # noqa: F811
    open_id, hidden_id = world
    r = _ask(admin, scripted)
    assert r.status_code == 200, r.text
    message_id = r.json()['message_id']
    with SessionLocal() as db:
        got = {(s.resource_kind, s.resource_id) for s in db.scalars(select(ChatMessageSource))}
        assert got == {('project', open_id), ('project', hidden_id)}
        assert {s.message_id for s in db.scalars(select(ChatMessageSource))} == {message_id}      # the reply's own only


def test_a_recording_failure_cannot_leave_unprotected_prose(admin, world, scripted, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise RuntimeError('cannot record')
    monkeypatch.setattr(chat_sources, 'record_sources', boom)
    r = _ask(admin, scripted)
    assert r.status_code == 200, r.text
    assert 'Could not verify the sources' in r.json()['reply']
    assert 'Two fictional projects exist.' not in r.text
    with SessionLocal() as db:
        assert db.scalar(select(ChatMessage.id).where(
            ChatMessage.speaker == 'assistant', ChatMessage.content.contains('Two fictional projects exist.'))) is None


def test_with_v2_off_history_and_model_context_ignore_sources(admin, world, monkeypatch):  # noqa: F811
    """With the switch off nothing is hidden or labelled, exactly as the older chat."""
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        session = ChatSession(id='sess-v2off', user_id=user.id, created_at=now(), memory_scope_hash='scope-x')
        db.add(session)
        db.flush()
        reply = ChatMessage(session_id=session.id, user_id=user.id, speaker='assistant', content='Fictional answer.')
        db.add(reply)
        db.flush()
        chat_sources.record_sources(db, reply.id, {('project', 99999)}, 'scope-x')    # a project that does not exist
        db.commit()
        shown = _history(db, user, session.id)[reply.id]
        assert shown['content'] == 'Fictional answer.' and 'sources' not in shown and 'sources_hidden' not in shown
