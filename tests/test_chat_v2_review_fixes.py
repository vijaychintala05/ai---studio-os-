"""AI Chat V2: fixes from the adversarial review (turn limits, honest Stop, worker pool). Fictional data, fake runners."""
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from studioos import ai_turns, turn_worker
from studioos.ai_turn_models import AiDraft, AiTurn
from studioos.db import ChatMessage, SessionLocal, now
from tests.conftest import write
from tests.test_ai_turns import events, other_user, rid, send, v2  # noqa: F401  (fixtures and helpers)


def _assistant_messages(session_id):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(ChatMessage).where(ChatMessage.session_id == session_id,
                                                                            ChatMessage.speaker == 'assistant'))


# ---- B1: the turn route takes exactly what the older chat takes -------------------------------------------------------

def test_an_edit_revision_is_accepted_and_the_worker_runs_it(v2):
    r = send(v2, message='Change the amount to 3,000 on the fictional draft', revision='edit', revise_reply_id=1)
    assert r.status_code == 202, r.text
    seen = []

    def runner(db, user, turn):
        seen.append((turn.request['revision'], turn.request['revise_reply_id']))
        return {'reply': 'ok', 'session_id': turn.session_id}

    assert turn_worker.run_pending('w1', runner) == 1
    assert seen == [('edit', 1)]
    with SessionLocal() as db:
        assert db.get(AiTurn, r.json()['turn_id']).status == 'done'


def test_too_long_or_badly_shaped_input_is_refused_when_sent_not_as_a_failed_turn(v2):
    assert send(v2, 1, message='x' * 6000).status_code == 422
    assert send(v2, 2, message='hello', attachment_ids=[1, 2, 3, 4, 5, 6]).status_code == 422
    assert send(v2, 3, message='hello', revision=5).status_code == 422
    assert send(v2, 4, message='hello', card_protocol='something-else').status_code == 422
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AiTurn)) == 0


# ---- B2: Stop is honest and safe --------------------------------------------------------------------------------------

def test_stop_during_a_run_saves_no_reply(v2):
    body = send(v2).json()
    turn_id, session_id = body['turn_id'], body['session_id']

    def runner(db, user, turn):
        with SessionLocal() as other:                   # the person presses Stop while the answer is being made
            ai_turns.cancel(other, user, turn_id)
        db.add(ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional late reply'))
        db.flush()
        return {'reply': 'Fictional late reply', 'session_id': session_id}

    turn_worker.run_pending('w1', runner)
    with SessionLocal() as db:
        assert db.get(AiTurn, turn_id).status == 'cancelled'
        assert db.scalar(select(func.count()).select_from(AiDraft)) == 0
    assert _assistant_messages(session_id) == 0
    assert events(v2, turn_id)['events'][-1]['payload']['status'] == 'cancelled'


def test_a_turn_that_was_interrupted_cannot_save_when_its_stuck_call_finally_returns(v2, monkeypatch):
    monkeypatch.setattr(turn_worker, 'HEARTBEAT_SECONDS', 0.05)
    monkeypatch.setattr(turn_worker, 'max_seconds', lambda: 0.15)       # the time limit
    monkeypatch.setattr(ai_turns, 'LEASE_SECONDS', 0.3)
    body = send(v2).json()
    turn_id, session_id = body['turn_id'], body['session_id']
    reaped = []

    def runner(db, user, turn):
        time.sleep(0.9)                                  # a hung provider: far longer than the limit plus the lease
        with SessionLocal() as other:
            reaped.append(ai_turns.reap_expired(other))
        db.add(ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional too late'))
        db.flush()
        return {'reply': 'x', 'session_id': session_id}

    turn_worker.run_pending('w1', runner)
    assert reaped == [1]
    with SessionLocal() as db:
        assert db.get(AiTurn, turn_id).status == 'interrupted'
    assert _assistant_messages(session_id) == 0


def test_a_failure_after_the_reply_was_saved_is_not_reported_as_nothing_saved(v2):
    body = send(v2).json()
    turn_id, session_id = body['turn_id'], body['session_id']

    def runner(db, user, turn):
        db.add(ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional saved reply'))
        db.commit()                                      # the pipeline's own commit
        raise RuntimeError('something broke afterwards')

    turn_worker.run_pending('w1', runner)
    shown = events(v2, turn_id)
    assert shown['status'] == 'done'
    assert turn_worker.PLAIN_FAILURE not in str(shown) and 'Nothing was saved' not in str(shown)
    with SessionLocal() as db:
        turn = db.get(AiTurn, turn_id)
        assert turn.reply_message_id is not None and turn.status == 'done'
    assert _assistant_messages(session_id) == 1


def test_a_failure_before_anything_was_saved_still_says_so(v2):
    turn_id = send(v2).json()['turn_id']

    def runner(db, user, turn):
        raise RuntimeError('boom')

    turn_worker.run_pending('w1', runner)
    shown = events(v2, turn_id)
    assert shown['status'] == 'failed' and turn_worker.PLAIN_FAILURE in str(shown)


# ---- S3: a small pool of workers, and a time limit -------------------------------------------------------------------

def test_pool_size_and_time_limit_come_from_settings(monkeypatch):
    monkeypatch.delenv('STUDIOOS_TURN_WORKERS', raising=False)
    monkeypatch.delenv('STUDIOOS_TURN_MAX_SECONDS', raising=False)
    assert turn_worker.worker_count() == 3 and turn_worker.max_seconds() == 180
    monkeypatch.setenv('STUDIOOS_TURN_WORKERS', '2')
    monkeypatch.setenv('STUDIOOS_TURN_MAX_SECONDS', '45')
    assert turn_worker.worker_count() == 2 and turn_worker.max_seconds() == 45
    monkeypatch.setenv('STUDIOOS_TURN_WORKERS', 'lots')
    monkeypatch.setenv('STUDIOOS_TURN_MAX_SECONDS', '-4')
    assert turn_worker.worker_count() == 3 and turn_worker.max_seconds() == 180


def test_several_people_are_served_at_once_but_one_person_and_one_conversation_still_run_one_at_a_time(v2, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'thread')
    monkeypatch.setenv('STUDIOOS_TURN_WORKERS', '3')
    monkeypatch.setattr(turn_worker, 'POLL_SECONDS', 0.05)
    with SessionLocal() as db:
        people = [other_user(db, f'pool{n}') for n in range(3)]
        ids = [ai_turns.create_turn(db, p, {'message': 'fictional hello'}, rid(50 + n))[0].id for n, p in enumerate(people)]
        mine = ai_turns.create_turn(db, people[0], {'message': 'a second one from the same person'}, rid(60))[0].id
        db.commit()
    inside, lock = [], threading.Lock()
    barrier = threading.Barrier(3, timeout=15)

    def runner(db, user, turn):
        if turn.id == mine:
            return {'reply': 'ok', 'session_id': turn.session_id}
        with lock:
            inside.append(turn.id)
        barrier.wait()                                   # only passes when all three run at the same moment
        return {'reply': 'ok', 'session_id': turn.session_id}

    monkeypatch.setattr(turn_worker, 'default_runner', runner)
    threads = turn_worker.start()
    try:
        assert threads is not None and len(turn_worker._THREADS) == 3 + 1       # three workers and the reaper
        deadline = time.time() + 20
        while time.time() < deadline:
            with SessionLocal() as db:
                states = {t.id: t.status for t in db.scalars(select(AiTurn))}
            if all(states.get(i) == 'done' for i in ids + [mine]):
                break
            turn_worker.nudge()
            time.sleep(0.1)
        assert all(states.get(i) == 'done' for i in ids + [mine]), states
        assert sorted(inside) == sorted(ids)
        with SessionLocal() as db:                       # the person's second turn waited for the person's first to end
            first, second = db.get(AiTurn, ids[0]), db.get(AiTurn, mine)
            assert second.started_at >= first.finished_at
    finally:
        turn_worker.stop()
        for t in list(turn_worker._THREADS):
            t.join(timeout=5)
        turn_worker._THREAD = None
        turn_worker._THREADS = []
