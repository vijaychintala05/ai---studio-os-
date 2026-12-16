"""AI Chat V2 draft store (PR5): versions, plain-words edits, version-bound approval, receipts, expiry (fictional data only)."""
import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import ai_drafts_store as store
from studioos.ai_turn_models import AiDraft, AiDraftVersion
from studioos.db import ApprovalTicket, ApprovalTicketItem, Project, SessionLocal, User, now
from studioos.main import app
from studioos.security import hash_password

from tests.conftest import write


@pytest.fixture
def v2(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.delenv('STUDIOOS_CHAT_APPROVE', raising=False)
    return admin


def make_user(name, role):
    with SessionLocal() as db:
        db.add(User(username=name, display_name=name, role=role, password_hash=hash_password('fictional-pass-long-1'), active=True))
        db.commit()


def login(name):
    c = TestClient(app)
    r = c.post('/api/auth/login', json={'username': name, 'password': 'fictional-pass-long-1'})
    assert r.status_code == 200, r.text
    return c


def propose(client, name='Fictional Harbour House', amount=1999):
    r = write(client, 'post', '/api/tickets/proposals',
              {'kind': 'create_project', 'data': {'name': name, 'amount_paise': amount}, 'evidence': 'Fictional draft for tests'})
    assert r.status_code == 200, r.text
    return r.json()['item_id']


def register(item_id, username='admin', turn_id=None, op=0):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        draft = store.register_draft(db, user, db.get(ApprovalTicketItem, item_id), turn_id=turn_id, op_index=op)
        db.commit()
        return draft.id


def as_user(username, call, *args, **kw):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        return call(db, user, *args, **kw)


def test_register_makes_version_one_and_is_idempotent(v2):
    item_id = propose(v2)
    first = register(item_id)
    assert register(item_id) == first                       # same ticket item
    with SessionLocal() as db:
        draft = db.get(AiDraft, first)
        assert draft.version == 1 and draft.status == 'open' and draft.expires_at is not None
        versions = db.scalars(select(AiDraftVersion).where(AiDraftVersion.draft_id == first)).all()
        assert len(versions) == 1 and versions[0].payload['amount_paise'] == 1999 and len(versions[0].fingerprint) == 64


def test_register_is_idempotent_on_turn_and_operation(v2):
    a, b = propose(v2, 'Fictional Site A'), propose(v2, 'Fictional Site B')
    first = register(a, turn_id=None)
    from studioos.ai_turn_models import AiTurn
    from studioos import ai_turns
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.username == 'admin'))
        turn, _ = ai_turns.create_turn(db, admin, {'message': 'Fictional ask'}, 'req-fictional-0001')
        db.commit()
        turn_id = turn.id
    one = register(b, turn_id=turn_id, op=0)
    assert register(b, turn_id=turn_id, op=0) == one
    assert one != first
    with SessionLocal() as db:
        assert len(db.scalars(select(AiDraft).where(AiDraft.turn_id == turn_id)).all()) == 1


def test_edit_creates_a_version_and_shows_money_in_rupees(v2):
    draft_id = register(propose(v2, amount=1999))
    r = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'changes': {'amount_paise': 1250000}, 'expected_version': 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['version'] == 2
    assert body['changes'] == [{'field': 'amount_paise', 'label': 'Amount', 'before': '₹19.99', 'after': '₹12,500'}]
    with SessionLocal() as db:
        versions = db.scalars(select(AiDraftVersion).where(AiDraftVersion.draft_id == draft_id).order_by(AiDraftVersion.version)).all()
        assert [v.version for v in versions] == [1, 2]
        assert versions[1].payload['amount_paise'] == 1250000 and versions[0].fingerprint != versions[1].fingerprint
        item = db.get(ApprovalTicketItem, db.get(AiDraft, draft_id).ticket_item_id)
        assert item.after_data['amount_paise'] == 1250000          # kept in sync through the ticket's own edit step
        assert item.status == 'pending' and item.last_edited_by is not None
    shown = v2.get(f'/api/ai/drafts/{draft_id}').json()
    assert shown['version'] == 2 and {'field': 'amount_paise', 'label': 'Amount', 'value': '₹12,500'} in shown['fields']


def test_an_edit_that_changes_nothing_makes_no_version(v2):
    draft_id = register(propose(v2))
    r = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 1999}})
    assert r.status_code == 200 and r.json() == {'draft_id': draft_id, 'version': 1, 'changes': []}


def test_edit_with_an_old_version_number_is_refused(v2):
    draft_id = register(propose(v2))
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 5000}}).status_code == 200
    r = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'changes': {'amount_paise': 6000}, 'expected_version': 1})
    assert r.status_code == 409 and 'version 2' in r.json()['detail']


def test_a_field_the_ticket_does_not_allow_is_refused(v2):
    draft_id = register(propose(v2))
    r = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'not_a_real_field': 'x'}})
    assert r.status_code == 422
    assert v2.get(f'/api/ai/drafts/{draft_id}').json()['version'] == 1


def test_only_the_owner_or_admin_can_edit_and_others_get_404(v2):
    make_user('maker', 'manager')
    make_user('stranger', 'architect')
    item_id = None
    maker = login('maker')
    item_id = propose(maker, 'Fictional Maker Site')
    draft_id = register(item_id, 'maker')
    stranger = login('stranger')
    assert stranger.get(f'/api/ai/drafts/{draft_id}').status_code == 404
    assert write(stranger, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 1}}).status_code == 404
    assert stranger.get(f'/api/ai/drafts/{draft_id}/receipt').status_code == 404
    assert stranger.get('/api/ai/drafts/does-not-exist').status_code == 404
    assert write(maker, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 4200}}).status_code == 200
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 2, 'changes': {'amount_paise': 4300}}).status_code == 200   # admin


def test_a_second_manager_can_see_but_not_edit(v2):
    make_user('maker', 'manager')
    make_user('checker', 'manager')
    draft_id = register(propose(login('maker'), 'Fictional Maker Site'), 'maker')
    checker = login('checker')
    assert checker.get(f'/api/ai/drafts/{draft_id}').status_code == 200
    assert write(checker, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 1}}).status_code == 403


def test_everything_is_404_until_chat_v2_is_on(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    assert admin.get('/api/ai/drafts/x').status_code == 404
    assert write(admin, 'post', '/api/ai/drafts/x/edit', {'expected_version': 1, 'changes': {'a': 1}}).status_code == 404
    assert write(admin, 'post', '/api/ai/drafts/x/approve', {'version': 1}).status_code == 404
    assert admin.get('/api/ai/drafts/x/receipt').status_code == 404


def test_the_approve_route_needs_its_own_switch(v2, monkeypatch):
    draft_id = register(propose(v2))
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/approve', {'version': 1}).status_code == 404
    with SessionLocal() as db:
        assert db.get(AiDraft, draft_id).status == 'open'
    monkeypatch.setenv('STUDIOOS_CHAT_APPROVE', 'true')
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/approve', {'version': 1}).status_code == 200


def test_approving_a_stale_version_is_refused_and_nothing_is_saved(v2):
    draft_id = register(propose(v2))
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 7000}}).status_code == 200
    with pytest.raises(store.DraftError) as error:
        as_user('admin', store.approve_version, draft_id, 1)
    assert error.value.status == 409 and 'version 2' in error.value.message
    with SessionLocal() as db:
        draft = db.get(AiDraft, draft_id)
        assert draft.status == 'open' and draft.approved_version is None
        assert db.get(ApprovalTicketItem, draft.ticket_item_id).status == 'pending'


def test_approving_after_the_ticket_item_changed_elsewhere_is_refused(v2):
    item_id = propose(v2)
    draft_id = register(item_id)
    r = write(v2, 'patch', f'/api/tickets/items/{item_id}', {'after': {'name': 'Fictional Harbour House', 'amount_paise': 3000}})
    assert r.status_code == 200, r.text                               # edited on the ticket screen, not through the draft
    with pytest.raises(store.DraftError) as error:
        as_user('admin', store.approve_version, draft_id, 1)
    assert error.value.status == 409 and 'changed somewhere else' in error.value.message


def test_a_role_that_may_not_approve_is_refused(v2):
    make_user('maker', 'manager')
    draft_id = register(propose(login('maker'), 'Fictional Maker Site'), 'maker')
    with pytest.raises(store.DraftError) as error:
        as_user('maker', store.approve_version, draft_id, 1)
    assert error.value.status == 403
    with SessionLocal() as db:
        assert db.get(AiDraft, draft_id).status == 'open'


def test_approve_saves_through_the_ticket_and_the_receipt_says_so(v2):
    draft_id = register(propose(v2, 'Fictional Receipt House', 1999))
    assert 'Nothing has been saved' in as_user('admin', store.draft_receipt, draft_id)['text']
    result = as_user('admin', store.approve_version, draft_id, 1)
    assert result['status'] == 'committed' and result['saved'] is True
    with SessionLocal() as db:
        draft = db.get(AiDraft, draft_id)
        assert draft.status == 'committed' and draft.approved_version == 1 and draft.result['records']
        assert db.scalar(select(Project).where(Project.name == 'Fictional Receipt House')) is not None
    receipt = v2.get(f'/api/ai/drafts/{draft_id}/receipt').json()
    assert receipt['saved'] is True and '₹19.99' in receipt['text'] and 'Version 1' in receipt['text']
    again = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 5}})
    assert again.status_code == 409


def test_nothing_is_saved_to_a_business_table_before_approval(v2):
    with SessionLocal() as db:
        before = len(db.scalars(select(Project)).all())
    draft_id = register(propose(v2, 'Fictional Not Yet House'))
    write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 8800}})
    with SessionLocal() as db:
        assert len(db.scalars(select(Project)).all()) == before


def test_the_store_never_writes_a_business_table_itself(v2):
    """Even with the AI-write guard switched on, registering, reading and expiring touch only the draft tables."""
    item_id = propose(v2)
    with SessionLocal() as db:
        db.info.update(write_source='ai:fictional-draft-store', ai_origin=True)
        user = db.scalar(select(User).where(User.username == 'admin'))
        draft = store.register_draft(db, user, db.get(ApprovalTicketItem, item_id))
        db.flush()
        store.describe(db, user, draft)
        store.draft_receipt(db, user, draft.id)
        draft.expires_at = now() - timedelta(days=1)
        assert store.expire_old_drafts(db) == 1             # a PermissionError here would mean a guarded table was written


def test_expiry_marks_old_open_drafts_and_never_deletes(v2):
    old, fresh = register(propose(v2, 'Fictional Old Site')), register(propose(v2, 'Fictional Fresh Site'))
    with SessionLocal() as db:
        db.get(AiDraft, old).expires_at = now() - timedelta(minutes=1)
        db.commit()
        assert store.expire_old_drafts(db) == 1
        assert db.get(AiDraft, old).status == 'expired' and db.get(AiDraft, fresh).status == 'open'
        assert db.get(ApprovalTicketItem, db.get(AiDraft, old).ticket_item_id) is not None
    assert 'expired' in v2.get(f'/api/ai/drafts/{old}/receipt').json()['text']
    assert write(v2, 'post', f'/api/ai/drafts/{old}/edit', {'expected_version': 1, 'changes': {'amount_paise': 9}}).status_code == 409
    with pytest.raises(store.DraftError) as error:
        as_user('admin', store.approve_version, old, 1)
    assert error.value.status == 409


def test_a_draft_past_its_time_cannot_be_edited_even_before_the_sweep_runs(v2):
    draft_id = register(propose(v2))
    with SessionLocal() as db:
        db.get(AiDraft, draft_id).expires_at = now() - timedelta(minutes=1)
        db.commit()
    assert write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit', {'expected_version': 1, 'changes': {'amount_paise': 9}}).status_code == 409


def test_rejected_on_the_ticket_screen_shows_as_rejected(v2):
    item_id = propose(v2)
    draft_id = register(item_id)
    assert write(v2, 'post', f'/api/tickets/items/{item_id}/reject', {'note': 'Fictional no'}).status_code == 200
    assert v2.get(f'/api/ai/drafts/{draft_id}').json()['status'] == 'rejected'
    assert 'rejected' in v2.get(f'/api/ai/drafts/{draft_id}/receipt').json()['text']


def test_v2_edit_requires_the_version_the_person_reviewed(v2):
    draft_id = register(propose(v2))
    before = v2.get(f'/api/ai/drafts/{draft_id}').json()
    for extra in ({}, {'expected_version': None}, {'expected_version': 0}, {'expected_version': True}):
        result = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit',
                       {'changes': {'amount_paise': 9000}, **extra})
        assert result.status_code == 422
    after = v2.get(f'/api/ai/drafts/{draft_id}').json()
    assert after['version'] == before['version']
    assert after['fields'] == before['fields']


def test_edit_rechecks_ticket_before_replacing_fields(v2):
    item_id = propose(v2)
    draft_id = register(item_id)
    updated = {'name': 'Fictional Harbour House', 'amount_paise': 3000}
    assert write(v2, 'patch', f'/api/tickets/items/{item_id}', {'after': updated}).status_code == 200
    response = write(v2, 'post', f'/api/ai/drafts/{draft_id}/edit',
                     {'expected_version': 1, 'changes': {'amount_paise': 4000}})
    assert response.status_code == 409
    with SessionLocal() as db:
        assert db.get(ApprovalTicketItem, item_id).after_data['amount_paise'] == 3000
        assert db.get(AiDraft, draft_id).version == 1


def test_discovery_uses_the_signed_in_roles_actions_and_screens(v2, monkeypatch):
    from studioos.chat_actions import actions_for, legacy_for, screens_for
    for name, role in [('fixture_viewer', 'viewer'), ('fixture_manager', 'manager')]:
        make_user(name, role)
        client = login(name)
        result = client.get('/api/ai/config?discover=true').json()
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == name))
            assert result['screens'] == screens_for(user)
            assert result['legacy'] == legacy_for(user)
            assert {a['key'] for a in result['actions'] if 'key' in a} == {a['key'] for a in actions_for(user)}
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'false')
    assert v2.get('/api/ai/config?discover=true').json() == {'v2': False}
