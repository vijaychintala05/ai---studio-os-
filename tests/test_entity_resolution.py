"""The one rule for choosing the accounting company in chat (fictional companies only)."""
from types import SimpleNamespace

import pytest

from studioos import entity_resolution as er

TWO = [(1, 'Fictional Design LLP'), (2, 'Fictional Execution Pvt Ltd')]
ONE = [(7, 'Fictional Only Co')]


def patch(monkeypatch, entities, project_company=None):
    monkeypatch.setattr(er, 'authorized_entities', lambda db, user: entities)
    monkeypatch.setattr(er, '_project_company', lambda db, user, project_id: project_company)


def run(**kw):
    return er.resolve_entity(None, SimpleNamespace(role='admin'), **kw)


def test_explicit_id_wins_even_over_the_project(monkeypatch):
    patch(monkeypatch, TWO, project_company=1)
    got = run(explicit_id=2, project_id=5)
    assert (got.entity_id, got.reason) == (2, 'explicit')


def test_explicit_id_outside_the_persons_companies_is_refused_not_replaced(monkeypatch):
    patch(monkeypatch, TWO, project_company=1)
    got = run(explicit_id=99, project_id=5)
    assert got.entity_id is None and got.reason == 'not_allowed' and got.candidates == tuple(TWO)


def test_name_hint_matches_exactly_one_company(monkeypatch):
    patch(monkeypatch, TWO)
    got = run(hint='  fictional   EXECUTION pvt ltd ')
    assert (got.entity_id, got.reason) == (2, 'explicit')


def test_a_typed_name_matching_no_company_is_refused_and_ignores_the_project(monkeypatch):
    patch(monkeypatch, TWO, project_company=1)
    got = run(hint='Fictional Exec', project_id=5)
    assert got.entity_id is None and got.reason == 'not_allowed' and got.candidates == tuple(TWO)


def test_a_typed_name_matching_no_company_is_refused_even_with_one_company(monkeypatch):
    patch(monkeypatch, ONE)
    assert run(hint='Fictional Exec').reason == 'not_allowed'


def test_a_name_matching_two_companies_is_ambiguous(monkeypatch):
    patch(monkeypatch, [(1, 'Fictional Co'), (2, 'FICTIONAL  co')])
    assert run(hint='fictional co').reason == er.AMBIGUOUS_ENTITY


def test_project_company_is_used_when_nothing_explicit(monkeypatch):
    patch(monkeypatch, TWO, project_company=2)
    got = run(project_id=5)
    assert (got.entity_id, got.reason) == (2, 'project')


def test_project_company_outside_the_persons_companies_is_refused(monkeypatch):
    patch(monkeypatch, TWO, project_company=42)
    assert run(project_id=5).reason == 'not_allowed'


def test_project_company_outside_the_persons_only_company_is_refused_not_replaced(monkeypatch):
    patch(monkeypatch, ONE, project_company=42)
    got = run(project_id=5)
    assert got.entity_id is None and got.reason == 'not_allowed'


def test_single_company_is_used(monkeypatch):
    patch(monkeypatch, ONE)
    got = run()
    assert (got.entity_id, got.reason) == (7, 'single')


def test_two_companies_and_nothing_chosen_is_ambiguous_with_choices(monkeypatch):
    patch(monkeypatch, TWO)
    got = run()
    assert got.entity_id is None and got.reason == er.AMBIGUOUS_ENTITY and not got.resolved
    assert got.candidates == tuple(TWO)


def test_no_companies_says_none(monkeypatch):
    patch(monkeypatch, [])
    got = run(explicit_id=1)
    assert got.entity_id is None and got.reason == 'none' and got.candidates == ()


@pytest.mark.parametrize('bad', [True, '1', 1.0])
def test_an_id_that_is_not_an_int_is_refused(monkeypatch, bad):
    patch(monkeypatch, TWO)
    assert run(explicit_id=bad).reason == 'not_allowed'


def _seed_two_companies_and_project(admin):
    """Two fictional companies and a project that belongs to the second. Returns (project_id, second_company_id)."""
    from studioos.db import AccountingEntity, ApprovalTicket, ChatSession, Project, SessionLocal, User
    from tests.test_v098_universal_accounting import project
    pid = project(admin)
    with SessionLocal() as db:
        admin_user = db.query(User).filter_by(username='admin').one()
        db.add(ChatSession(id='entity-res-test', user_id=admin_user.id))
        db.flush()
        ticket = ApprovalTicket(session_id='entity-res-test', submitter_id=admin_user.id, status='committed', summary='test')
        db.add(ticket)
        db.flush()
        first = AccountingEntity(name='Fictional Design LLP', created_ticket_id=ticket.id)
        second = AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id)
        db.add_all([first, second])
        db.flush()
        db.get(Project, pid).company_id = second.id
        db.commit()
        return pid, second.id


def test_real_readers_admin_gets_the_projects_company_and_a_restricted_person_does_not(admin):
    from types import SimpleNamespace
    from studioos.db import SessionLocal, User
    pid, second_id = _seed_two_companies_and_project(admin)
    outsider = SimpleNamespace(id=987654, role='site_engineer')     # not a member of the project
    with SessionLocal() as db:
        owner = db.query(User).filter_by(username='admin').one()
        got = er.resolve_entity(db, owner, project_id=pid)
        assert (got.entity_id, got.reason) == (second_id, 'project')
        seen = er.resolve_entity(db, outsider, project_id=pid)       # the project is hidden: same as no project
        assert seen.entity_id is None and seen.reason == er.AMBIGUOUS_ENTITY and len(seen.candidates) == 2
        assert er._project_company(db, outsider, pid) is None
        assert er._project_company(db, owner, 987654) is None
        assert er._project_company(db, owner, None) is None


def test_real_readers_a_deleted_project_selects_nothing(admin):
    from datetime import datetime, timezone
    from studioos.db import Project, SessionLocal, User
    pid, _ = _seed_two_companies_and_project(admin)
    with SessionLocal() as db:
        db.get(Project, pid).deleted_at = datetime.now(timezone.utc)
        db.commit()
        owner = db.query(User).filter_by(username='admin').one()
        assert er._project_company(db, owner, pid) is None


def _answer_recorder(monkeypatch):
    from studioos import agent_chat, main
    from studioos.agent_loop import AgentError
    seen = []

    def fake_answer(db, user, msg, provider, **kw):
        seen.append(kw['source_id'])
        raise AgentError('stop here')      # the caller treats this as "no agent answer"; nothing is written

    monkeypatch.setattr(agent_chat, 'answer', fake_answer)
    monkeypatch.setattr('studioos.providers.resolve_credentials', lambda provider: ('fictional-key', 'fictional-model', None))
    return seen, main


def test_agent_source_id_is_stable_for_a_message_and_differs_between_messages(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    seen, main = _answer_recorder(monkeypatch)
    user = SimpleNamespace(id=1, role='admin')
    outcome = main._agent_reply(None, user, 'hello', 'claude', None, 41)
    assert 'could not complete' in outcome[0]
    assert outcome[1:] == ([], None, {})
    outcome = main._agent_reply(None, user, 'hello', 'claude', None, 41)
    assert 'could not complete' in outcome[0]
    assert outcome[1:] == ([], None, {})
    outcome = main._agent_reply(None, user, 'hello', 'claude', None, 42)
    assert 'could not complete' in outcome[0]
    assert outcome[1:] == ([], None, {})
    assert seen == ['m41', 'm41', 'm42']


def test_with_v2_off_the_agent_source_id_is_new_each_time_as_before(monkeypatch):
    monkeypatch.delenv('STUDIOOS_CHAT_V2', raising=False)
    seen, main = _answer_recorder(monkeypatch)
    user = SimpleNamespace(id=1, role='admin')
    assert main._agent_reply(None, user, 'hello', 'claude', None, 41) is None
    assert main._agent_reply(None, user, 'hello', 'claude', None, 41) is None
    assert len(seen) == 2 and seen[0] != seen[1] and not seen[0].startswith('m')


def _view_id(source_id):
    from studioos.chat_structured_drafts import _compile_view_create_payload
    payload = {'name': 'Site tasks', 'record_type': 'task', 'fields': ['title']}
    return _compile_view_create_payload(payload, source_id)['spec']['id']


def test_view_id_keeps_the_whole_message_id_so_two_messages_never_share_one():
    # Before: only the last 6 characters were used, so m1234567 and m2234567 (and a bare 234567) all became ...234567.
    ids = {_view_id(s) for s in ('m1234567', 'm2234567', '234567')}
    assert len(ids) == 3
    assert _view_id('m41').endswith('.m41')


def test_view_id_still_fits_the_spec_id_limit_for_long_ids():
    from studioos.viewspec_core import ID_RE
    long_name = {'name': 'x' * 80, 'record_type': 'task', 'fields': ['title']}
    from studioos.chat_structured_drafts import _compile_view_create_payload
    for source in ('a' * 32, 'm' + '9' * 40):
        assert ID_RE.match(_compile_view_create_payload(long_name, source)['spec']['id'])
