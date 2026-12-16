"""AI Chat V2: second adversarial review. V2-off chat is unchanged, one running turn per person, Stop after the reply was saved,
claim wording, reaper and lease. Fictional data only."""
import hashlib
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from studioos import agent_chat, agent_drafts, ai_turns, turn_worker
from studioos.ai_turn_models import AiTurn
from studioos.db import ChatMessage, SessionLocal, User, now
from tests.test_ai_turns import events, rid, send, v2  # noqa: F401  (fixtures and helpers)
from tests.test_agent_work_notes import _text, drafts, model  # noqa: F401  (fixtures)
from tests.conftest import write

# SHA-256 of the two prompts as they were before AI Chat V2 (origin/claude/adoring-lamport-8aqki0).
BASELINE_SYSTEM = 'c84510bde96913f5a4960e1557ef83f818d1f9e451ee0782afc15e501380e7a8'
# Chat parity round 1 deliberately added one rule to this prompt (propose at once instead of asking to confirm), so
# its fingerprint moved from b0a7403144202ca7ea714aa17fdf4d523f2eaf4b631e54cb08102e988bf0d131 on purpose.
BASELINE_SYSTEM_DRAFTS = 'c6ab2c22fb8c92d0754fdd2e4493d04ffd0e593ed2c6f9f68aa78aa323172232'


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


# ---- 1. V2 off: the old chat is identical -----------------------------------------------------------------------------

def test_the_old_prompts_are_exactly_the_text_from_before_v2():
    assert _sha(agent_chat.SYSTEM) == BASELINE_SYSTEM
    assert _sha(agent_chat.SYSTEM_DRAFTS) == BASELINE_SYSTEM_DRAFTS
    assert agent_chat.system_prompt(drafts=False, v2=False) == agent_chat.SYSTEM
    assert agent_chat.system_prompt(drafts=True, v2=False) == agent_chat.SYSTEM_DRAFTS
    for line in ('explain_delay', 'find_sop', 'client_balance', 'site_expense_draft', 'StudioOS adds the draft number'):
        assert line not in agent_chat.SYSTEM and line not in agent_chat.SYSTEM_DRAFTS
        assert line in agent_chat.system_prompt(drafts=True, v2=True)


def test_the_prompts_match_the_baseline_branch_when_it_is_available():
    import subprocess
    try:
        old = subprocess.check_output(['git', 'show', 'origin/claude/adoring-lamport-8aqki0:studioos/agent_chat.py'],
                                      text=True, stderr=subprocess.DEVNULL)
    except Exception:
        pytest.skip('baseline branch not available here')
    scope = {}
    exec(old[old.index('SYSTEM = """'):old.index('def _switch')], scope)
    assert scope['SYSTEM'] == agent_chat.SYSTEM and scope['SYSTEM_DRAFTS'] == agent_chat.SYSTEM_DRAFTS


def test_v2_off_sends_the_old_prompt_to_the_model(admin, model, drafts, monkeypatch):  # noqa: F811
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    replies, bodies = model
    replies.append(_text('Nothing to report.'))
    r = write(admin, 'post', '/api/chat', {'message': 'What is open on the fictional Harbour House project?'})
    assert r.status_code == 200, r.text
    # The old prompt, then the one-line note of what this person's role may change (added in chat parity round 1).
    system = bodies[0]['system']
    assert bodies and system.startswith(agent_chat.SYSTEM_DRAFTS)
    assert system[len(agent_chat.SYSTEM_DRAFTS):].startswith("\n- This person's role is admin.")


def _told(body):
    return body['messages'][-1]['content'][-1]['content']


@pytest.mark.parametrize('v2_on', [False, True])
def test_tool_answers_keep_json_ascii_escaping_only_when_v2_is_off(admin, model, drafts, monkeypatch, v2_on):  # noqa: F811
    if v2_on:
        monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    else:
        monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    monkeypatch.setattr(agent_drafts, 'propose', lambda *a, **k: {'note': 'Rs ₹ café'})
    replies, bodies = model
    replies.append({'content': [{'type': 'tool_use', 'id': 'c1', 'name': 'propose_fictional_form', 'input': {}}]})
    replies.append(_text('Done.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Add a fictional note about the project'})
    assert r.status_code == 200, r.text
    told = _told(bodies[1])
    if v2_on:
        assert '₹' in told
    else:
        assert '\\u20b9' in told and '₹' not in told      # exactly the old json.dumps call


def test_view_ids_keep_the_old_last_six_unless_the_id_is_a_stable_message_id():
    from studioos.chat_structured_drafts import _compile_view_create_payload
    payload = {'name': 'Site tasks', 'record_type': 'task', 'fields': ['title']}

    def view_id(source):
        return _compile_view_create_payload(dict(payload), source)['spec']['id']

    uuid_hex = '0123456789abcdef0123456789abcdef'
    assert view_id(uuid_hex) == f'chat.site_tasks.{uuid_hex[-6:]}'                       # the old chat: unchanged
    assert view_id('abc-' + uuid_hex) == f'chat.site_tasks.{uuid_hex[-6:]}'
    stable = 'm' + '9' * 30
    assert view_id(stable) == f'chat.site_tasks.{stable[-24:]}'                          # V2 stable ids keep 24
    assert view_id('m41') == 'chat.site_tasks.m41'


# ---- 2. one person, one running turn ----------------------------------------------------------------------------------

def _queue_two_turns(n):
    """Two queued turns of one person, in two conversations."""
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        a, _ = ai_turns.create_turn(db, user, {'message': f'First fictional question {n}'}, f'race-a-{n:06d}')
        b, _ = ai_turns.create_turn(db, user, {'message': f'Second fictional question {n}'}, f'race-b-{n:06d}')
        db.commit()
        return a.id, b.id, user.id


def test_two_workers_never_run_two_turns_of_one_person(v2):
    for n in range(40):
        a, b, user_id = _queue_two_turns(n)
        barrier = threading.Barrier(2)
        claimed = []

        def claim(name):
            with SessionLocal() as db:
                barrier.wait()
                got = ai_turns.claim_next(db, name)
                if got is not None:
                    claimed.append(got.id)

        threads = [threading.Thread(target=claim, args=(f'w{i}',)) for i in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        with SessionLocal() as db:
            running = db.scalar(select(func.count()).select_from(AiTurn).where(AiTurn.user_id == user_id, AiTurn.status == 'running'))
            assert running <= 1, f'round {n}: {running} running turns for one person'
            assert len(claimed) <= 1
            db.execute(update(AiTurn).where(AiTurn.id.in_([a, b])).values(status='done', lease_owner=None, lease_expires_at=None))
            db.commit()


def test_a_second_claim_that_slipped_through_is_given_back(v2):
    a, b, user_id = _queue_two_turns(900)
    with SessionLocal() as db:
        first = ai_turns.claim_next(db, 'w1')
        assert first.id == a
        # the other worker's claim committed at the same moment (what PostgreSQL read committed can allow)
        db.execute(update(AiTurn).where(AiTurn.id == b).values(status='running', lease_owner='w2', started_at=now(),
                                                               lease_expires_at=now() + timedelta(seconds=90), attempt=1))
        db.commit()
        second = db.get(AiTurn, b)
        assert ai_turns._give_back_if_crowded(db, second, 'w2') is True
        db.refresh(second)
        assert second.status == 'queued' and second.lease_owner is None and second.attempt == 0
        assert db.get(AiTurn, a).status == 'running'


# ---- 3. a Stop that lands after the reply was saved --------------------------------------------------------------------

def test_a_stop_that_lands_after_the_reply_was_saved_keeps_the_reply(v2):
    body = send(v2).json()
    turn_id, session_id = body['turn_id'], body['session_id']

    def runner(db, user, turn):
        msg = ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional saved answer')
        db.add(msg)
        db.commit()                                      # the pipeline saved its reply...
        with SessionLocal() as other:                    # ...and only then does the person press Stop
            ai_turns.cancel(other, user, turn_id)
        return {'reply': 'Fictional saved answer', 'session_id': session_id, 'message_id': msg.id}

    turn_worker.run_pending('w1', runner)
    shown = events(v2, turn_id)
    assert shown['status'] == 'done'
    kinds = [e['kind'] for e in shown['events']]
    assert 'text_final' in kinds and 'cancelled' not in str(shown['events'][-2:])
    with SessionLocal() as db:
        turn = db.get(AiTurn, turn_id)
        assert turn.status == 'done' and turn.reply_message_id is not None
        assert db.get(ChatMessage, turn.reply_message_id).content == 'Fictional saved answer'
    summary = v2.get(f'/api/ai/turns/{turn_id}').json()
    assert summary['status'] == 'done' and summary['reply_message_id'] == turn.reply_message_id


def test_the_reply_id_is_the_turns_own_reply_not_a_later_one(v2):
    body = send(v2).json()
    session_id = body['session_id']
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        first = ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional first')
        second = ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional second')
        db.add_all([first, second])
        db.commit()
        # named by the pipeline: trusted
        assert turn_worker._reply_message_id(db, session_id, 0, {'message_id': second.id}) == second.id
        # an id from another place is not trusted; the earliest assistant message after the turn started is used
        assert turn_worker._reply_message_id(db, session_id, 0, {'message_id': 10 ** 9}) == first.id
        assert turn_worker._reply_message_id(db, session_id, 0) == first.id
        assert turn_worker._reply_message_id(db, session_id, first.id) == second.id


def test_the_stop_button_reads_the_turn_back_and_shows_a_saved_reply():
    from pathlib import Path
    js = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'chat.js').read_text()
    start = js.index('async function cxTurnCancel')
    block = js[start:js.index('// Page load: a turn that was still going')]
    assert '/cancel' in block and 'rec.stopping = true' in block
    follow = js[js.index('async function cxFollowTurn'):js.index('function cxTurnResult')]
    assert 'if (rec.stopping) over = await cxRecoverTurn' in follow
    recovery = js[js.index('async function cxRecoverTurn'):js.index('async function cxFollowTurn')]
    assert "m.id === turn.reply_message_id" in recovery
    assert "'/api/chat/history/'" in recovery
    assert "rec.status = 'done'" in recovery
    assert "a === 'cx-stop') { cxStop()" in js


# ---- 4. the "no draft was made" note only for a real claim --------------------------------------------------------------

@pytest.mark.parametrize('claim', [
    'I have drafted the expense for 2,500 for your approval.',
    'I prepared a draft for you.',
    'Done! I created the expense draft.',
    'Your expense has been added and sent for approval.',
])
def test_a_claim_of_a_draft_that_does_not_exist_is_noted(claim):
    from studioos import agent_pilot
    out = agent_pilot.without_false_claim(claim, False, True)
    assert out == claim + '\n\n' + agent_pilot.NO_DRAFT_NOTE
    assert 'from this reply' in agent_pilot.NO_DRAFT_NOTE


@pytest.mark.parametrize('innocent', [
    'How many bills are waiting for approval?',
    'Which tasks were added this week?',
    'Was INV-12 approved?',
    'Which company should this expense draft go to?',
    'Three bills are waiting for approval: INV-1, INV-2 and INV-3.',
])
def test_questions_and_facts_that_only_use_the_words_are_left_alone(innocent):
    from studioos import agent_pilot
    assert agent_pilot.without_false_claim(innocent, False, True) == innocent


def test_the_note_is_only_for_the_drafts_path():
    from studioos import agent_pilot
    assert agent_pilot.without_false_claim('I prepared a draft for you.', False, False) == 'I prepared a draft for you.'


# ---- 5. reaper and lease ---------------------------------------------------------------------------------------------

def test_two_reapers_end_a_turn_once_and_say_so_once(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        assert ai_turns.claim_next(db, 'w1').id == turn_id
        db.execute(update(AiTurn).where(AiTurn.id == turn_id).values(lease_expires_at=now() - timedelta(seconds=5)))
        db.commit()
    counts = []

    def reap():
        with SessionLocal() as db:
            counts.append(ai_turns.reap_expired(db))

    threads = [threading.Thread(target=reap) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(counts) == [0, 1]
    shown = events(v2, turn_id)['events']
    assert [e['kind'] for e in shown].count('done') == 1 and [e['kind'] for e in shown].count('error') == 1


def test_a_reaper_does_not_touch_a_turn_that_finished_or_renewed(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as db:
        ai_turns.claim_next(db, 'w1')
        assert ai_turns.reap_expired(db) == 0
        assert ai_turns.finish(db, turn_id, 'w1')
        assert ai_turns.reap_expired(db) == 0
        assert db.get(AiTurn, turn_id).status == 'done'


def test_a_turn_cannot_save_after_its_lease_has_run_out(v2):
    body = send(v2).json()
    turn_id, session_id = body['turn_id'], body['session_id']

    def runner(db, user, turn):
        with SessionLocal() as other:                    # the lease passes (the worker was too slow), nobody reaped it yet
            other.execute(update(AiTurn).where(AiTurn.id == turn_id).values(lease_expires_at=now() - timedelta(seconds=1)))
            other.commit()
        db.add(ChatMessage(session_id=session_id, user_id=user.id, speaker='assistant', content='Fictional too late'))
        db.flush()
        return {'reply': 'x', 'session_id': session_id}

    turn_worker.run_pending('w1', runner)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ChatMessage).where(
            ChatMessage.session_id == session_id, ChatMessage.speaker == 'assistant')) == 0


def test_the_time_limit_note_says_the_real_limit_includes_the_lease():
    assert 'LEASE_SECONDS' in turn_worker.max_seconds.__doc__ and '90' in turn_worker.max_seconds.__doc__


def test_a_failing_source_check_does_not_break_the_history(admin, monkeypatch, tmp_path):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    from studioos import chat_sources
    from sqlalchemy import text

    def broken(db, user, session_id, *a, **k):
        db.execute(text('SELECT * FROM table_that_does_not_exist'))

    monkeypatch.setattr(chat_sources, 'session_sources', broken)
    r = write(admin, 'post', '/api/chat', {'message': 'hello fictional'})
    assert r.status_code == 200, r.text
    assert admin.get(f"/api/chat/history/{r.json()['session_id']}").status_code == 200
