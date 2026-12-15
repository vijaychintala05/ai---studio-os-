"""AI Chat V2 turn API: store once, read as often as needed, run once, never lose or leak (fictional data only)."""
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from studioos import ai_turns, ai_usage, turn_worker
from studioos.ai_turn_models import AiTurn, AiTurnEvent
from studioos.db import ChatMessage, SessionLocal, User, now
from studioos.security import hash_password

from tests.conftest import write


@pytest.fixture
def v2(admin, monkeypatch, tmp_path):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'off')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    return admin


def rid(n=1):
    return f'req-fictional-{n:04d}'


def send(client, n=1, message='What is open on the fictional Harbour House project?', **extra):
    return write(client, 'post', '/api/ai/turns', {'client_request_id': rid(n), 'message': message, **extra})


def admin_user(db):
    return db.scalar(select(User).where(User.username == 'admin'))


def other_user(db, name='second'):
    user = User(username=name, display_name=name, role='manager', password_hash=hash_password('x' * 20), active=True)
    db.add(user)
    db.commit()
    return user


def events(client, turn_id, after=0):
    return client.get(f'/api/ai/turns/{turn_id}/events?after_seq={after}').json()


def test_everything_is_off_until_chat_v2_is_on(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    assert send(admin).status_code == 404
    assert admin.get('/api/ai/turns/anything').status_code == 404


def test_sending_stores_a_queued_turn_with_its_conversation(v2):
    r = send(v2)
    assert r.status_code == 202
    body = r.json()
    assert body['created'] is True and body['status'] == 'queued' and body['last_seq'] == 1
    assert events(v2, body['turn_id'])['events'] == [{'seq': 1, 'kind': 'status', 'payload': {'state': 'queued'}}]
    with SessionLocal() as db:
        assert db.get(AiTurn, body['turn_id']).session_id == body['session_id']


def test_the_same_request_sent_again_is_the_same_turn(v2):
    first = send(v2).json()
    again = send(v2).json()
    assert again['turn_id'] == first['turn_id'] and again['created'] is False
    with SessionLocal() as db:
        assert len(db.scalars(select(AiTurn)).all()) == 1


def test_one_request_id_cannot_carry_a_different_message(v2):
    send(v2)
    assert send(v2, message='Something else entirely').status_code == 409


def test_a_bad_request_id_or_an_empty_message_is_refused_in_plain_words(v2):
    assert write(v2, 'post', '/api/ai/turns', {'client_request_id': 'short', 'message': 'hi'}).status_code == 422
    assert send(v2, message='   ').status_code == 422


def test_another_persons_turn_looks_like_it_does_not_exist(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        stranger = other_user(db)
        with pytest.raises(ai_turns.TurnError) as caught:
            ai_turns.get_turn(db, stranger, turn_id)
        assert caught.value.status == 404
        with pytest.raises(ai_turns.TurnError):
            ai_turns.cancel(db, stranger, turn_id)


def test_two_workers_cannot_both_claim_one_turn(v2):
    send(v2)
    wins = []

    def claim(name):
        with SessionLocal() as db:
            got = ai_turns.claim_next(db, name)
            if got is not None:
                wins.append(name)

    threads = [threading.Thread(target=claim, args=(f'w{i}',)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(wins) == 1


def test_only_one_turn_runs_at_a_time_in_a_conversation(v2):
    first = send(v2, 1).json()
    second = send(v2, 2, session_id=first['session_id']).json()
    with SessionLocal() as db:
        one = ai_turns.claim_next(db, 'w1')
        assert one.id == first['turn_id']
        assert ai_turns.claim_next(db, 'w2') is None          # the second waits for the first
        ai_turns.finish(db, one.id, 'w1')
        assert ai_turns.claim_next(db, 'w2').id == second['turn_id']


def test_events_are_numbered_in_order_and_can_be_replayed_from_any_point(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        for n in range(5):
            ai_turns.emit(db, turn_id, 'text_delta', {'text': f'part {n}'}, '')
        db.commit()
    everything = events(v2, turn_id)
    assert [e['seq'] for e in everything['events']] == [1, 2, 3, 4, 5, 6]
    later = events(v2, turn_id, after=3)
    assert [e['seq'] for e in later['events']] == [4, 5, 6] and later['last_seq'] == 6
    assert events(v2, turn_id, after=6)['events'] == []


def test_last_event_id_from_the_browser_resumes_after_that_event(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.emit(db, turn_id, 'text_delta', {'text': 'a'}, '')
        db.commit()
    page = v2.get(f'/api/ai/turns/{turn_id}/events', headers={'Last-Event-ID': '1'}).json()
    assert [e['seq'] for e in page['events']] == [2]


def test_replay_withholds_answers_written_under_access_the_person_no_longer_has(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.emit(db, turn_id, 'text_delta', {'text': 'Secret fictional figure 12,345'}, 'old-scope')
        ai_turns.emit(db, turn_id, 'block', {'rows': ['Secret']}, 'old-scope')
        ai_turns.emit(db, turn_id, 'status', {'state': 'running'}, '')
        db.commit()
    shown = events(v2, turn_id)['events']
    text = str(shown)
    assert 'Secret' not in text
    assert [e['kind'] for e in shown] == ['status', 'access_changed', 'status']
    assert shown[1]['seq'] == 3            # the notice stands for events 2 and 3, so the numbering has no gap


def test_a_waiting_turn_can_be_cancelled_and_never_runs(v2):
    turn_id = send(v2).json()['turn_id']
    r = write(v2, 'post', f'/api/ai/turns/{turn_id}/cancel')
    assert r.status_code == 200 and r.json()['status'] == 'cancelled'
    with SessionLocal() as db:
        assert ai_turns.claim_next(db, 'w1') is None
    assert events(v2, turn_id)['events'][-1]['payload']['status'] == 'cancelled'


def test_cancelling_a_running_turn_ends_it_as_cancelled_not_done(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        ai_turns.cancel(db, admin_user(db), turn_id)
        assert db.get(AiTurn, turn_id).status == 'running'
        assert ai_turns.finish(db, turn_id, 'w1') is True
        db.expire_all()
        assert db.get(AiTurn, turn_id).status == 'cancelled'


def test_a_turn_whose_worker_vanished_is_marked_interrupted_and_not_run_again(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(lease_expires_at=now() - timedelta(seconds=5)))
        db.commit()
        assert ai_turns.reap_expired(db) == 1
        assert db.get(AiTurn, turn_id).status == 'interrupted'
        assert ai_turns.claim_next(db, 'w2') is None
        assert ai_turns.finish(db, turn_id, 'w1') is False      # a late result from the vanished worker is dropped
    last = events(v2, turn_id)['events'][-1]
    assert last['kind'] == 'done' and last['payload']['status'] == 'interrupted'


def test_a_healthy_worker_keeps_its_turn_by_heartbeat(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(lease_expires_at=now() - timedelta(seconds=5)))
        db.commit()
        assert ai_turns.heartbeat(db, turn_id, 'w1') is True
        assert ai_turns.reap_expired(db) == 0
        assert ai_turns.heartbeat(db, turn_id, 'someone-else') is False


def test_old_events_are_deleted_but_the_turn_and_conversation_stay(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        ai_turns.finish(db, turn_id, 'w1')
        db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(finished_at=now() - timedelta(days=8)))
        db.commit()
        assert ai_turns.purge_finished_events(db, 7) > 0
        assert db.scalars(select(AiTurnEvent).where(AiTurnEvent.turn_id == turn_id)).all() == []
        assert db.get(AiTurn, turn_id) is not None
        with pytest.raises(ValueError):
            ai_turns.purge_finished_events(db, 0)


def test_the_worker_runs_a_turn_with_the_right_person_and_turn_on_the_bill(v2):
    turn_id = send(v2).json()['turn_id']
    seen = {}

    def runner(db, user, turn):
        ctx = ai_usage.current_context()
        seen.update(user=ctx.user_id, turn=ctx.turn_id, purpose=ctx.purpose)
        return {'reply': 'Two fictional tasks are open.', 'session_id': turn.session_id}

    assert turn_worker.run_pending('w1', runner) == 1
    with SessionLocal() as db:
        turn = db.get(AiTurn, turn_id)
        assert turn.status == 'done'
        assert seen == {'user': admin_user(db).id, 'turn': turn_id, 'purpose': 'chat'}
    kinds = [e['kind'] for e in events(v2, turn_id)['events']]
    assert kinds == ['status', 'status', 'text_final', 'done']


def test_a_failure_gives_plain_words_and_is_not_retried(v2):
    turn_id = send(v2).json()['turn_id']
    calls = []

    def runner(db, user, turn):
        calls.append(1)
        raise RuntimeError('provider exploded: internal detail')

    turn_worker.run_pending('w1', runner)
    turn_worker.run_pending('w1', runner)
    assert len(calls) == 1
    shown = events(v2, turn_id)
    assert shown['status'] == 'failed'
    assert 'internal detail' not in str(shown)           # the cause stays in the owner-only detail
    with SessionLocal() as db:
        assert 'internal detail' in db.get(AiTurn, turn_id).error_detail


def test_a_person_switched_off_before_the_turn_starts_is_refused(v2):
    with SessionLocal() as db:
        user = other_user(db, 'leaver')
        turn, _ = ai_turns.create_turn(db, user, {'message': 'hello fictional'}, rid(9))
        db.commit()
        turn_id = turn.id
        user.active = False
        db.commit()
    turn_worker.run_pending('w1', lambda *a: pytest.fail('must not run'))
    with SessionLocal() as db:
        assert db.get(AiTurn, turn_id).status == 'failed'


def test_access_changing_before_start_stops_the_turn(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(access_scope='an-older-scope'))
        db.commit()
    turn_worker.run_pending('w1', lambda *a: pytest.fail('must not run'))
    shown = events(v2, turn_id)
    assert shown['status'] == 'failed'
    assert 'access changed' in str(shown).lower()


def test_inline_mode_runs_the_real_chat_pipeline_end_to_end(v2, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    r = send(v2, message='hello there')
    assert r.status_code == 202
    body = r.json()
    assert body['status'] == 'done', body
    assert body['reply_message_id']
    shown = events(v2, body['turn_id'])
    assert shown['events'][-1]['kind'] == 'done'
    final = [e for e in shown['events'] if e['kind'] == 'text_final']
    assert final and final[0]['payload']['reply']['session_id'] == body['session_id']
    with SessionLocal() as db:
        assert db.get(ChatMessage, body['reply_message_id']).session_id == body['session_id']
    history = v2.get('/api/chat/history', params={'session_id': body['session_id']})
    assert history.status_code in (200, 404)


def test_the_event_stream_replays_and_ends_when_the_turn_is_over(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        ai_turns.finish(db, turn_id, 'w1')
    r = v2.get(f'/api/ai/turns/{turn_id}/events', headers={'Accept': 'text/event-stream'})
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/event-stream')
    assert 'id: 1\n' in r.text and 'event: done' in r.text


def test_a_slow_answer_keeps_its_turn_alive_while_it_runs(v2, monkeypatch):
    monkeypatch.setattr(turn_worker, 'HEARTBEAT_SECONDS', 0.05)
    turn_id = send(v2).json()['turn_id']
    reaped = []

    def runner(db, user, turn):
        with SessionLocal() as other:
            other.execute(update(AiTurn).where(AiTurn.id == turn_id).values(lease_expires_at=now() - timedelta(seconds=1)))
            other.commit()
        import time
        time.sleep(0.4)                      # the heartbeat renews the lease several times meanwhile
        with SessionLocal() as other:
            reaped.append(ai_turns.reap_expired(other))
        return {'reply': 'ok', 'session_id': turn.session_id}

    turn_worker.run_pending('w1', runner)
    assert reaped == [0]
    with SessionLocal() as db:
        assert db.get(AiTurn, turn_id).status == 'done'
