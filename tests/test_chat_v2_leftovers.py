"""AI Chat V2: the older leftover review findings (L1 to L10). Fictional data only."""
import json
import re
import shutil
import subprocess
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from studioos import ai_drafts_store as store
from studioos import ai_turns, turn_worker
from studioos.ai_turn_models import AiDraft, AiDraftVersion, AiTurn
from studioos.db import ApprovalTicketItem, ChatMessage, SessionLocal, User, now
from tests.conftest import write
from tests.test_ai_drafts_store import as_user, propose, register
from tests.test_ai_drafts_store import v2 as v2_drafts  # noqa: F401  (fixture)
from tests.test_agent_work_notes import _lake_house, _login, _text, drafts, model  # noqa: F401  (fixtures)
from tests.test_chat_v2_pilot_flows import _ask, _call, _expense_args, one_company  # noqa: F401  (fixtures and helpers)
from tests.test_data_workspace import world  # noqa: F401  (fixture)
from tests.test_ai_turns import admin_user, events, other_user, rid, send, v2  # noqa: F401  (fixtures and helpers)

ROOT = Path(__file__).resolve().parent.parent


# ---- L1: edit and approve keep the versions consistent -----------------------------------------------------------------

def _versions(draft_id):
    with SessionLocal() as db:
        return [(r.version) for r in db.scalars(select(AiDraftVersion).where(AiDraftVersion.draft_id == draft_id)
                                               .order_by(AiDraftVersion.version))]


def test_two_edits_in_a_row_make_consecutive_versions_and_approval_works(v2_drafts):
    draft_id = register(propose(v2_drafts, 'Fictional Edit House', 1000))
    one = as_user('admin', store.edit_draft, draft_id, {'amount_paise': 2000})
    two = as_user('admin', store.edit_draft, draft_id, {'amount_paise': 3000})
    again = as_user('admin', store.edit_draft, draft_id, {'amount_paise': 3000})      # a double tap changes nothing
    assert (one['version'], two['version'], again['version']) == (2, 3, 3)
    assert _versions(draft_id) == [1, 2, 3]
    assert as_user('admin', store.approve_version, draft_id, 3)['status'] == 'committed'


def test_a_clash_on_the_version_row_is_repaired_not_a_500(v2_drafts):
    from sqlalchemy import event
    from sqlalchemy.orm import Session
    draft_id = register(propose(v2_drafts, 'Fictional Clash House', 1000))
    state = {'raised': 0}

    def inject(session, flush_context, instances):
        # the database reports a clash on the first insert of version 2 (a second request got there first), once
        from sqlalchemy.exc import IntegrityError
        if state['raised'] == 0 and any(isinstance(o, AiDraftVersion) and o.version == 2 for o in session.new):
            state['raised'] += 1
            raise IntegrityError('insert ai_draft_versions', {}, Exception('duplicate key ux_ai_draft_version'))

    event.listen(Session, 'before_flush', inject)
    try:
        result = as_user('admin', store.edit_draft, draft_id, {'amount_paise': 2500})
    finally:
        event.remove(Session, 'before_flush', inject)
    assert state['raised'] == 1
    versions = _versions(draft_id)
    assert versions == list(range(1, len(versions) + 1)) and result['version'] == versions[-1]   # no gap, no duplicate
    with SessionLocal() as db:
        from studioos.tickets import review_fingerprint
        draft = db.get(AiDraft, draft_id)
        item = db.get(ApprovalTicketItem, draft.ticket_item_id)
        assert draft.version == versions[-1]
        assert store._version_row(db, draft, draft.version).fingerprint == review_fingerprint(item)   # shows the real values
    assert as_user('admin', store.approve_version, draft_id, versions[-1])['saved'] is True


def test_a_ticket_edited_with_no_version_row_is_recorded_once_and_then_approves(v2_drafts):
    item_id = propose(v2_drafts, 'Fictional Orphan House', 1000)
    draft_id = register(item_id)
    # what the old code left behind: the ticket item edited, the draft still at version 1 with the old fingerprint
    r = write(v2_drafts, 'patch', f'/api/tickets/items/{item_id}', {'after': {'name': 'Fictional Orphan House', 'amount_paise': 4000}})
    assert r.status_code == 200, r.text
    with pytest.raises(store.DraftError) as error:
        as_user('admin', store.approve_version, draft_id, 1)
    assert error.value.status == 409 and 'new version' in error.value.message
    assert _versions(draft_id) == [1, 2]                              # the missing version was created once
    with pytest.raises(store.DraftError):
        as_user('admin', store.approve_version, draft_id, 1)         # the old version stays refused
    assert _versions(draft_id) == [1, 2]                              # and nothing more is created
    assert as_user('admin', store.approve_version, draft_id, 2)['status'] == 'committed'


def test_a_missing_current_version_row_is_written_from_the_ticket_item(v2_drafts):
    draft_id = register(propose(v2_drafts, 'Fictional Gap House', 1000))
    with SessionLocal() as db:
        db.delete(db.scalar(select(AiDraftVersion).where(AiDraftVersion.draft_id == draft_id)))
        db.commit()
    with pytest.raises(store.DraftError):
        as_user('admin', store.approve_version, draft_id, 1)
    assert _versions(draft_id) == [1]                                 # repaired in place, same number
    assert as_user('admin', store.approve_version, draft_id, 1)['status'] == 'committed'


# ---- L9: approving twice is the same answer ----------------------------------------------------------------------------

def test_approving_the_same_version_twice_returns_the_receipt_not_an_error(v2_drafts):
    draft_id = register(propose(v2_drafts, 'Fictional Twice House', 1999))
    first = as_user('admin', store.approve_version, draft_id, 1)
    assert first['saved'] is True
    second = as_user('admin', store.approve_version, draft_id, 1)
    assert second['status'] == 'committed' and second['saved'] is True and 'Approved, but not saved yet' not in json.dumps(second)
    assert 'Saved' in second['message'] and 'Version 1' in second['message']
    r = write(v2_drafts, 'post', f'/api/ai/drafts/{draft_id}/approve', {'version': 1})   # the route may be off; either way no 500
    assert r.status_code in (200, 404)
    with SessionLocal() as db:
        assert db.get(AiDraft, draft_id).status == 'committed'
    with pytest.raises(store.DraftError):                              # another version is still refused
        as_user('admin', store.approve_version, draft_id, 2)


# ---- L2: the site expense company question can never loop --------------------------------------------------------------

def test_expense_company_problem_is_a_plain_instruction_for_a_site_expense(admin, monkeypatch):
    from studioos import agent_pilot
    from studioos.db import AccountingEntity, ApprovalTicket, Project
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    from tests.test_v098_universal_accounting import finance_setup
    finance_setup(admin)
    with SessionLocal() as db:
        project = Project(name='Fictional Lake House')
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id))
        db.add(AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id))
        db.add(project)
        db.flush()
        project.company_id = None
        db.commit()
        project_id = project.id
        user = db.scalar(select(User).where(User.username == 'admin'))
        for turn in range(2):         # the person's answer on turn two changes nothing: it is not asked again
            sink = {}
            out = agent_pilot.expense_company_problem(db, user, {'project_id': project_id}, sink, can_answer=False)
            assert 'questions' not in sink and 'question' not in out
            assert 'choose its company' in out['error'] and 'Do not ask' in out['error']
        sink = {}
        asked = agent_pilot.expense_company_problem(db, user, {'project_id': project_id}, sink)    # other drafts still ask
        assert asked.get('question') and sink['questions']


def test_the_second_turn_after_the_person_chooses_a_company_does_not_ask_again(admin, one_company, model, drafts, monkeypatch):  # noqa: F811
    from studioos.db import AccountingEntity, ApprovalTicket, Project
    project_id, _ = _lake_house()
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id))
        db.add(AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id))
        db.get(Project, project_id).company_id = None
        db.commit()
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Please open the project and choose its company first, then ask me again.'))
    first = _ask(site, 'add an expense of 2,500 for cement at Fictional Lake House')
    assert not first.get('questions') and not first.get('item_id')
    # the person answers "Fictional Execution Pvt Ltd"; the model tries again: still no question card, no loop
    replies.append(_call('draft_action', _expense_args(project_id), 'a2'))
    replies.append(_text('The project still has no company. Choose it on the project first.'))
    second = _ask(site, 'Fictional Execution Pvt Ltd', session_id=first['session_id'])
    assert not second.get('questions') and not second.get('item_id')
    told = json.dumps(bodies[-1])
    assert 'choose its company' in told and 'Which company is this for' not in told


# ---- L3: Retry after a reload keeps the original body -------------------------------------------------------------------

def _node(code):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    return subprocess.run([node, '-e', code], capture_output=True, text=True, timeout=60, cwd=ROOT)


def test_retry_keeps_the_stored_body_and_revision_or_uses_a_new_request_id():
    source = (ROOT / 'studioos' / 'static' / 'chat.js').read_text(encoding='utf-8')
    fn = re.search(r'function cxRetryPayload\(.*?\n}\n', source, re.S).group(0)
    code = fn + """
const body = {message: 'Fictional', session_id: 's1', revision: 'shorter', revise_reply_id: 42};
const kept = cxRetryPayload('Fictional', [], body, 'req-1');
console.log(JSON.stringify([kept, cxRetryPayload('Fictional', [], null, 'req-1'), cxRetryPayload('x', [], body, '')]));
"""
    out = _node(code)
    assert out.returncode == 0, out.stderr
    kept, no_body, no_id = json.loads(out.stdout)
    assert kept['requestId'] == 'req-1' and kept['body'] == {'message': 'Fictional', 'session_id': 's1', 'revision': 'shorter', 'revise_reply_id': 42}
    assert kept['revision'] == {'mode': 'shorter', 'replyId': 42}
    assert no_body['requestId'] == '' and no_body['body'] is None          # no stored body: a NEW request id is used
    assert no_id['requestId'] == '' and no_id['body'] is None
    assert 'cxRetryPayload(text, [], rec.body,' in source                   # the page-reload path stores the body
    assert 'const reuse = !!(requestId && storedBody);' in source and "m.retryPayload.body || null" in source
    check = subprocess.run([shutil.which('node') or 'node', '--check', str(ROOT / 'studioos' / 'static' / 'chat.js')], capture_output=True)
    assert check.returncode == 0


# ---- L4: worker threads can be stopped and started again --------------------------------------------------------------

@pytest.fixture
def worker_env(admin, monkeypatch, tmp_path):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'thread')
    monkeypatch.setenv('STUDIOOS_TURN_WORKERS', '1')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    monkeypatch.setattr(turn_worker, 'POLL_SECONDS', 0.05)
    turn_worker.stop()
    yield
    turn_worker.stop()


def test_start_stop_start_runs_again_and_stop_waits_for_the_threads(worker_env):
    first = turn_worker.start()
    assert first is not None and first.is_alive()
    assert turn_worker.start() is None                       # already running: no second set
    turn_worker.stop()
    assert not first.is_alive() and turn_worker._THREADS == []
    second = turn_worker.start()
    assert second is not None and second is not first and second.is_alive()
    turn_worker.stop()
    assert not second.is_alive()


def test_a_still_alive_old_thread_does_not_block_a_fresh_start(worker_env):
    release = threading.Event()
    stuck = threading.Thread(target=release.wait, daemon=True)
    stuck.start()
    turn_worker._THREADS = [stuck]
    turn_worker._THREAD = stuck
    turn_worker.stop(timeout=0.05)                           # cannot end it: it is busy
    assert stuck.is_alive() and turn_worker._STOP.is_set()
    fresh = turn_worker.start()
    assert fresh is not None and fresh is not stuck and fresh.is_alive()
    release.set()
    turn_worker.stop()


def test_an_old_generation_thread_leaves_when_a_new_start_happens(worker_env):
    first = turn_worker.start()
    turn_worker._STOP.set()                                  # a stop whose join gave up early
    turn_worker._THREADS = []                                # (the first threads are still running)
    second = turn_worker.start()
    first.join(2)
    assert not first.is_alive() and second.is_alive()        # the older generation noticed and ended
    turn_worker.stop()


# ---- L5: the live stream re-reads the person every time -----------------------------------------------------------------

def test_a_person_deactivated_mid_stream_gets_a_plain_error_event(v2):
    from studioos import ai_turn_routes
    turn_id = send(v2).json()['turn_id']
    admin = None
    with SessionLocal() as db:
        admin = admin_user(db)
        user_id = admin.id

    calls = {'n': 0}
    real = ai_turns.events_after

    def deactivating(db, user, turn, after=0, limit=500):
        calls['n'] += 1
        assert isinstance(user, User)                         # re-read from the database, not the request's cached object
        if calls['n'] == 2:                                   # after the stream started: the person is switched off
            with SessionLocal() as other:
                other.execute(update(User).where(User.id == user_id).values(active=False))
                other.commit()
        return real(db, user, turn, after, limit)

    import asyncio
    from types import SimpleNamespace
    ai_turn_routes.ai_turns.events_after = deactivating
    try:
        async def run():
            request = SimpleNamespace(headers={'accept': 'text/event-stream'}, is_disconnected=lambda: _false())

            async def _false():
                return False
            response = await ai_turn_routes.read_events(turn_id, request, 0, None, SimpleNamespace(id=user_id, role='admin', active=True))
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append(chunk)
            return ''.join(chunks)
        old = ai_turn_routes.SSE_POLL_SECONDS
        ai_turn_routes.SSE_POLL_SECONDS = 0.05
        try:
            text = asyncio.run(run())
        finally:
            ai_turn_routes.SSE_POLL_SECONDS = old
    finally:
        ai_turn_routes.ai_turns.events_after = real
    assert 'event: error' in text and 'You can no longer use this.' in text
    assert text.rstrip().endswith('}')                        # ended with that event, nothing raised


def test_the_stream_looks_often_but_rechecks_access_every_second():
    """It looked once a second, which showed a streamed answer in jerks. The frequent look is one row; the person and
    their access are still read again every second."""
    from studioos import ai_turn_routes
    assert ai_turn_routes.SSE_POLL_SECONDS == 0.2 and ai_turn_routes.SSE_RECHECK_SECONDS == 1.0


# ---- L6: Stop against a claim --------------------------------------------------------------------------------------------

def test_stop_that_loses_the_race_to_a_claim_is_recorded_on_the_running_turn(v2):
    turn_id = send(v2).json()['turn_id']
    with SessionLocal() as other:                            # the worker's claim is committed ...
        assert ai_turns.claim_next(other, 'w1').id == turn_id
    with SessionLocal() as db:
        user = admin_user(db)
        real_scalar = db.scalar
        state = {'stale': 0}

        def scalar_stale(*args, **kw):
            found = real_scalar(*args, **kw)
            if isinstance(found, AiTurn):                    # ... but cancel() was holding the picture from just before it
                state['stale'] += 1
                from sqlalchemy.orm.attributes import set_committed_value
                set_committed_value(found, 'status', 'queued')   # stale, and not a pending change
            return found
        db.scalar = scalar_stale
        turn = ai_turns.cancel(db, user, turn_id)
    assert state['stale'] == 1
    assert turn.status == 'running' and turn.cancel_requested is True
    kinds = [(e['kind'], e['payload'].get('state') or e['payload'].get('status')) for e in events(v2, turn_id)['events']]
    assert ('status', 'cancelled') not in kinds and not any(k == 'done' for k, _ in kinds)


# ---- L7: inline mode runs only the turn it stored ------------------------------------------------------------------------

def test_inline_mode_runs_only_the_turn_just_stored(v2, monkeypatch):
    with SessionLocal() as db:
        other = other_user(db, 'inline.other')
        stranger, _ = ai_turns.create_turn(db, other, {'message': 'Fictional other question'}, 'req-fictional-7001')
        db.commit()
        stranger_id = stranger.id
    ran = []
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setattr(turn_worker, 'default_runner', lambda db, user, turn: ran.append(turn.id) or {'reply': 'ok', 'session_id': turn.session_id})
    body = send(v2).json()
    assert body['status'] == 'done' and ran == [body['turn_id']]
    with SessionLocal() as db:
        assert db.get(AiTurn, stranger_id).status == 'queued'


def test_claim_next_can_be_limited_to_one_turn(v2):
    first = send(v2, 1).json()['turn_id']
    second = send(v2, 2, session_id=None).json()['turn_id']
    with SessionLocal() as db:
        got = ai_turns.claim_next(db, 'w1', only_turn_id=second)
        assert got is not None and got.id == second
    with SessionLocal() as db:
        assert db.get(AiTurn, first).status == 'queued'
        assert ai_turns.claim_next(db, 'w2', only_turn_id='no-such-turn') is None


# ---- L8: old drafts expire from the worker loop ---------------------------------------------------------------------------

def test_expiry_runs_about_once_a_minute(v2_drafts, monkeypatch):
    draft_id = register(propose(v2_drafts, 'Fictional Expiry House', 1000))
    with SessionLocal() as db:
        db.execute(update(AiDraft).where(AiDraft.id == draft_id).values(expires_at=now() - timedelta(days=1)))
        db.commit()
    monkeypatch.setattr(turn_worker, '_LAST_EXPIRE', 0.0)
    assert turn_worker.expire_if_due(clock=lambda: 1000.0) == 1
    with SessionLocal() as db:
        assert db.get(AiDraft, draft_id).status == 'expired'
    assert turn_worker.expire_if_due(clock=lambda: 1030.0) is None            # not due yet
    assert turn_worker.expire_if_due(clock=lambda: 1061.0) == 0               # due again, nothing left
    with pytest.raises(store.DraftError):                                      # an expired draft refuses edits and approval
        as_user('admin', store.edit_draft, draft_id, {'amount_paise': 5})
    with pytest.raises(store.DraftError):
        as_user('admin', store.approve_version, draft_id, 1)


def test_the_worker_loop_calls_the_expiry(worker_env, monkeypatch):
    called = threading.Event()
    monkeypatch.setattr(turn_worker, 'expire_if_due', lambda *a, **k: called.set())
    turn_worker.start()
    assert called.wait(3)
    turn_worker.stop()


# ---- L10: the turn knows the person's message ---------------------------------------------------------------------------

def test_the_turn_keeps_the_id_of_the_users_message(v2, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')

    def runner(db, user, turn):
        mine = ChatMessage(session_id=turn.session_id, user_id=user.id, speaker='user', content='Fictional question')
        db.add(mine)
        db.flush()
        answer = ChatMessage(session_id=turn.session_id, user_id=user.id, speaker='assistant', content='Fictional answer')
        db.add(answer)
        db.flush()
        return {'reply': 'Fictional answer', 'session_id': turn.session_id, 'message_id': answer.id, 'user_message_id': mine.id}

    monkeypatch.setattr(turn_worker, 'default_runner', runner)
    body = send(v2).json()
    assert body['status'] == 'done'
    with SessionLocal() as db:
        turn = db.get(AiTurn, body['turn_id'])
        assert turn.user_message_id is not None and turn.reply_message_id is not None
        assert db.get(ChatMessage, turn.user_message_id).speaker == 'user'


def test_the_user_message_is_left_empty_when_it_cannot_be_told(v2, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setattr(turn_worker, 'default_runner', lambda db, user, turn: {'reply': 'ok', 'session_id': turn.session_id})
    body = send(v2).json()
    with SessionLocal() as db:
        assert db.get(AiTurn, body['turn_id']).user_message_id is None
