"""Exercise the governed chat tool with fictional projects and fake model calls."""
import pytest

from studioos import chat_lookups, chat_query
from studioos.db import SessionLocal, User
from studioos.privacy_mask import Masker
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, ask, make_records, tickets  # noqa: F401
from tests.test_chat_lookups import model_rounds, tool  # noqa: F401
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v025_approval_limits import team  # noqa: F401
from tests.test_v098_universal_accounting import propose, save


def test_task_and_project_scope_for_all_staff_roles(admin, ai):
    first, second = make_records(admin)
    admin_id = admin.get('/api/auth/me').json()['user']['id']
    roles = {'admin': admin_id}
    for role in ('manager', 'accounts', 'viewer', 'architect', 'site_engineer'):
        roles[role] = add_user(admin, f'fictional.{role}', role)
    assert write(admin, 'put', f'/api/projects/{first}/members', {
        'user_ids': [roles[role] for role in ('viewer', 'architect', 'site_engineer')],
    }).status_code == 200
    for role, user_id in roles.items():
        privileged = role in ('admin', 'manager', 'accounts')
        with SessionLocal() as db:
            user = db.get(User, user_id)
            result, _ = chat_query.query(db, user, {'type': 'system.project'})
            assert {row['record_id'] for row in result['rows']} == ({first, second} if privileged else {first})
            result, _ = chat_query.query(db, user, {
                'type': 'system.task', 'fields': ['title', 'project'],
                'filters': [{'path': 'status', 'op': 'eq', 'value': 'open'}],
            })
            assert result['matched'] == (2 if privileged else 1)
            assert ('Pretend Hill Office' in str(result)) == privileged
            result, _ = chat_query.query(db, user, {'type': 'system.task', 'aggregate': 'count', 'limit': 1})
            assert result['figures'][0]['number'] == ('2' if privileged else '1')


def test_project_lookup_uses_the_projects_screen_reader(admin, monkeypatch):
    from studioos import main
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(main, 'get_projects', lambda **kwargs: [
        {'id': 987, 'name': 'Fictional Screen Project', 'stage': 'Design', 'client': 'Fictional Client'}])
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, user_id), {
            'type': 'system.project', 'fields': ['name', 'stage']})
    assert result['matched'] == 1
    assert result['rows'][0]['cells'] == ['Fictional Screen Project', 'Design']


def test_document_lookup_uses_screen_reader_without_exposing_paths(admin, monkeypatch):
    from studioos import documents_routes
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr(documents_routes, 'visible_documents', lambda **kwargs: [
        {'id': 987, 'name': 'Fictional Drawing', 'doc_type': 'drawing',
         'project_id': None, 'relative_path': 'fictional/private/path'}])
    with SessionLocal() as db:
        result, _ = chat_query.query(db, db.get(User, user_id), {
            'type': 'system.document', 'fields': ['name', 'doc_type']})
    assert result['matched'] == 1
    assert result['rows'][0]['cells'] == ['Fictional Drawing', 'drawing']
    assert 'fictional/private/path' not in str(result)


def test_document_screen_filters_projects_before_limiting(monkeypatch):
    from types import SimpleNamespace
    from studioos import documents_routes
    statements = []
    monkeypatch.setattr(documents_routes, 'visible_project_ids', lambda db, user: {7})
    class FakeDB:
        def scalars(self, statement):
            statements.append(str(statement.compile(compile_kwargs={'literal_binds': True})))
            return SimpleNamespace(all=lambda: [])
    assert documents_routes.visible_documents(db=FakeDB(), user=SimpleNamespace(role='viewer'), limit=500) == []
    assert 'documents.project_id IN (7)' in statements[0] and 'LIMIT 500' in statements[0]


def test_money_field_cannot_be_selected_filtered_or_summed_by_site_engineer(admin, ai, monkeypatch):
    first, _ = make_records(admin)
    staff_id = add_user(admin, 'fictional.site', 'site_engineer')
    assert write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': [staff_id]}).status_code == 200
    save(admin, propose(admin, 'metadata_type', {
        'key': 'sample_measurement', 'title': 'Sample measurement', 'label_field': 'name',
        'fields': [{'name': 'name', 'type': 'text', 'required': True},
                   {'name': 'amount', 'type': 'money', 'required': True}],
    }))
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    for args in (
        '{"fields":["amount"]}',
        '{"filters":[{"path":"amount","op":"gt","value":0}]}',
        '{"aggregate":"sum","sum_field":"amount"}',
    ):
        query = args.replace('{', '{"type":"sample_measurement",', 1)
        output = {}
        response = chat_lookups.run(staff_id, 'chat_query', query, Masker(), query_reply=output)
        assert 'error' in response and output == {}


def test_backend_answers_with_one_metered_request_and_history_rechecks_access(admin, model_rounds, monkeypatch):
    first, _ = make_records(admin)
    user_id = add_user(admin, 'fictional.reader', 'viewer')
    assert write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': [user_id]}).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    monkeypatch.setenv('STUDIOOS_MAX_TOOL_ROUNDS', '1')
    before = tickets()

    def choose(number, payload):
        assert number == 1
        assert 'chat_query' in {entry['function']['name'] for entry in payload['tools']}
        return tool('chat_query', {'type': 'system.task', 'fields': ['title']})

    calls = model_rounds(choose)
    with client_for('fictional.reader') as viewer:
        result = ask(viewer, 'Which records have tile ordering?')
        assert 'Order tiles for Fictional Lake House' in result['reply']
        assert 'Pretend Hill Office' not in result['reply']
        assert len(result['record_cards']) == 1
        assert viewer.get(f"/api/chat/history/{result['session_id']}").json()['messages'][-1]['record_cards'] == result['record_cards']
        assert result['changed'] is False and len(calls) == 1 and tickets() == before
        history_url = f"/api/chat/history/{result['session_id']}"
        assert viewer.get(history_url).json()['messages'][-1]['content'] == result['reply']
        monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
        assert viewer.get(history_url).json()['messages'][-1]['content'] == 'This lookup is no longer available in chat.'
        monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
        assert write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': []}).status_code == 200
        assert viewer.get(history_url).json()['messages'][-1]['content'] == 'This lookup is no longer available in chat.'


@pytest.mark.parametrize('args', [
    {'fields': ['relative_path']},
    {'fields': [{'path': 'name'}]},
    {'filters': [{'path': 'name', 'op': []}]},
    {'filters': [{'path': 'name', 'op': 'eq', 'value': {'sql': 'fictional'}}]},
])
def test_invalid_query_shape_is_rejected(admin, args):
    with SessionLocal() as db:
        user = db.get(User, admin.get('/api/auth/me').json()['user']['id'])
        with pytest.raises(ValueError):
            chat_query.query(db, user, {'type': 'system.document', **args})


def test_card_schema_rejects_untrusted_properties_depth_lengths_and_destinations():
    from studioos.chat_cards import validate_card

    card = {'component': {'type': 'Card', 'children': [{'type': 'Text', 'text': '/v0'}]},
            'dataModel': {'v0': '<img src=x onerror=alert(1)> **text** {"type":"Script"}'}}
    assert validate_card(card) is card
    for invalid in (
        {'type': 'Script', 'text': '/v0'},
        {'type': 'Link', 'text': '/v0', 'view': '//example.invalid'},
        {'type': 'Text', 'text': '/v0', 'onClick': 'fictional'},
        {'type': 'Text', 'text': '/missing'},
        {'type': 'Column', 'children': [card['component']['children'][0]] * 36},
    ):
        with pytest.raises(ValueError):
            validate_card({**card, 'component': {'type': 'Card', 'children': [invalid]}})
    nested = card['component']
    for _ in range(5):
        nested = {'type': 'Card', 'children': [nested]}
    with pytest.raises(ValueError):
        validate_card({**card, 'component': nested})
    with pytest.raises(ValueError):
        validate_card({**card, 'dataModel': {'v0': 'fictional' * 200}})


def test_task_action_token_is_bound_expires_and_only_drafts(admin, model_rounds, monkeypatch):
    from datetime import timedelta
    from sqlalchemy import select
    from studioos.db import ChatCardToken, Task, TaskComment, now

    first, _ = make_records(admin)
    reader = add_user(admin, 'fictional.card.reader', 'viewer')
    assert write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': [reader]}).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    model_rounds(lambda _number, _payload: tool('chat_query', {
        'type': 'system.task', 'filters': [{'path': 'project', 'op': 'eq', 'value': 'Fictional Lake House'}],
    }))
    result = ask(admin, 'Show the record about tile ordering.')
    assert 'record_cards' in result, result
    nodes = result['record_cards'][0]['component']['children']
    actions = {node['action']: node for node in nodes if node['type'] == 'Button'}
    complete = {'token': actions['complete']['token'], 'action': 'complete', 'card_id': result['message_id']}
    endpoint = '/api/chat/card-action'
    with client_for('fictional.card.reader') as viewer:
        assert write(viewer, 'post', endpoint, complete).status_code == 404
    assert write(admin, 'post', endpoint, {**complete, 'action': 'reassign'}).status_code == 404
    assert write(admin, 'post', endpoint, {**complete, 'card_id': result['message_id'] + 1}).status_code == 404
    with SessionLocal() as db:
        token = db.scalar(select(ChatCardToken).where(ChatCardToken.action == 'due_date'))
        token.expires_at = now() - timedelta(seconds=1)
        db.commit()
    expired = {**complete, 'token': actions['due_date']['token'], 'action': 'due_date', 'value': '2099-01-01'}
    assert write(admin, 'post', endpoint, expired).status_code == 404
    before = tickets()
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    ready = Barrier(2)
    def double_click():
        ready.wait(timeout=10)
        return write(admin, 'post', endpoint, complete)
    with ThreadPoolExecutor(max_workers=2) as callers:
        responses = [callers.submit(double_click) for _ in range(2)]
        responses = [call.result(timeout=30) for call in responses]
    assert sorted(response.status_code for response in responses) == [200, 404]
    assert next(response for response in responses if response.status_code == 200).json()['changed'] is False
    assert write(admin, 'post', endpoint, complete).status_code == 404
    assert tickets() == before + 1
    comment = {**complete, 'token': actions['comment']['token'], 'action': 'comment', 'value': 'Check fictional samples'}
    comment_draft = write(admin, 'post', endpoint, comment)
    assert comment_draft.status_code == 200, comment_draft.text
    with SessionLocal() as db:
        assert db.scalars(select(TaskComment)).all() == []
    review = write(admin, 'post', f"/api/tickets/{comment_draft.json()['ticket_id']}/approve-and-save", {})
    assert review.status_code == 200, review.text
    with SessionLocal() as db:
        assert db.scalar(select(TaskComment.note)) == 'Check fictional samples'
    with SessionLocal() as db:
        assert db.scalar(select(Task.status).where(Task.project_id == first)) == 'open'
        assert all(row.token_hash not in {node['token'] for node in actions.values()}
                   for row in db.scalars(select(ChatCardToken)))


def test_upgrade_creates_same_action_token_schema_as_fresh_database(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from studioos.db import Base
    from studioos.migrations import LATEST_VERSION, apply_migrations

    fresh = create_engine(f'sqlite:///{tmp_path / "fresh.db"}')
    upgraded = create_engine(f'sqlite:///{tmp_path / "upgraded.db"}')
    apply_migrations(fresh)
    Base.metadata.create_all(upgraded, tables=[
        table for table in Base.metadata.sorted_tables if table.name not in ('chat_card_tokens', 'task_comments')
    ])
    with upgraded.begin() as connection:
        connection.execute(text(
            "INSERT INTO schema_migrations (version, description, applied_at) VALUES (78, 'Fictional v78', CURRENT_TIMESTAMP)"
        ))
    apply_migrations(upgraded)
    for table in ('chat_card_tokens', 'task_comments'):
        for getter in ('get_indexes', 'get_foreign_keys', 'get_pk_constraint'):
            assert getattr(inspect(upgraded), getter)(table) == getattr(inspect(fresh), getter)(table)
        def columns(engine):
            return [{**column, 'type': str(column['type'])} for column in inspect(engine).get_columns(table)]
        assert columns(upgraded) == columns(fresh)
    with upgraded.connect() as connection:
        assert connection.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION


@pytest.mark.parametrize(('prompt', 'open_label'), [
    ('What tasks are open for me?', 'Open'),
    ('मेरे कौन से काम बाकी हैं?', 'खोलें'),
    ('నా పెండింగ్ పనులు', 'తెరవండి'),
    ('Mere open tasks', 'Kholein'),
])
def test_personal_task_cards_use_localized_labels(admin, monkeypatch, prompt, open_label):
    from tests.conftest import approved_form

    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Language Site'}).json()
    assert approved_form(admin, 'post', '/api/tasks', {
        'project_id': project['id'], 'title': 'Paint fictional wall', 'assignee': 'admin',
    }).status_code == 200
    assert approved_form(admin, 'post', '/api/tasks', {
        'project_id': project['id'], 'title': 'Unassigned fictional work',
    }).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    result = ask(admin, prompt)
    assert len(result['record_cards']) == 1, result
    data = list(result['record_cards'][0]['dataModel'].values())
    assert 'Paint fictional wall' in data and open_label in data
    assert 'Unassigned fictional work' not in result['reply']


def test_inline_approval_uses_existing_review_and_single_use_token(admin, monkeypatch):
    from tests.conftest import approved_form

    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional approval site'}).json()
    draft = write(admin, 'post', '/api/tasks', {'project_id': project['id'], 'title': 'Review fictional plans'}).json()
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    reply = ask(admin, f"Review ticket #{draft['ticket_id']}")
    review = reply['approval_review']
    assert review['preview']['id'] == draft['ticket_id']
    assert review['preview']['can_approve'] is True
    assert admin.get('/api/tasks').json() == []
    body = {'token': review['token'], 'card_id': review['card_id'], 'action': 'approve'}
    save_response = write(admin, 'post', '/api/chat/card-action', body)
    assert save_response.status_code == 200, save_response.text
    assert admin.get('/api/tasks').json()[0]['title'] == 'Review fictional plans'
    assert write(admin, 'post', '/api/chat/card-action', body).status_code == 404


def test_manager_cannot_get_an_approval_token_for_their_own_money_draft(admin, team, monkeypatch):
    from tests.test_v025_approval_limits import draft_cost

    project, manager, _ = team
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    assert write(admin, 'put', '/api/approval-limits', {'manager_per_transaction_paise': 500_000}).status_code == 200
    ticket = draft_cost(manager, project, 1200)
    manager_reply = ask(manager, f'Review ticket #{ticket}')
    assert manager_reply.get('record_cards')
    assert 'approval_review' not in manager_reply
    owner_reply = ask(admin, f'Review ticket #{ticket}')
    assert owner_reply['approval_review']['preview']['id'] == ticket


def test_invoice_sum_is_backend_verified_to_the_paise(admin, monkeypatch):
    from tests.test_m3_ui_reports import post_example_invoice

    post_example_invoice(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    with SessionLocal() as db:
        owner = db.get(User, admin.get('/api/auth/me').json()['user']['id'])
        result, _ = chat_query.query(db, owner, {
            'type': 'system.invoice', 'aggregate': 'sum', 'sum_field': 'total',
        })
    assert result['figures'][0]['value'] == '₹118.00'


@pytest.mark.parametrize(('prompt', 'open_label'), [
    ('मेरे प्रोजेक्ट दिखाओ।', 'खोलें'),
    ('నా ప్రాజెక్టులు చూపించండి', 'తెరవండి'),
    ('Mere projects dikhao!', 'Kholein'),
])
def test_localized_project_lookup_preserves_record_values(admin, monkeypatch, prompt, open_label):
    from tests.conftest import approved_form

    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hill Annex'}).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    reply = ask(admin, prompt)
    values = list(reply['record_cards'][0]['dataModel'].values())
    assert 'Fictional Hill Annex' in values and open_label in values


def test_localized_invoice_request_does_not_expose_finance_to_site_staff(admin, monkeypatch):
    add_user(admin, 'fictional.locale.site', 'site_engineer')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    with client_for('fictional.locale.site') as site:
        reply = ask(site, 'ఇన్వాయిస్‌లు చూపించండి')
    assert reply['reply'] == chat_query.denied('te')
    assert 'record_cards' not in reply


def test_opt_in_a2ui_serializes_only_validated_record_components(admin, monkeypatch):
    from tests.conftest import approved_form

    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional A2UI Annex'}).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    reply = write(admin, 'post', '/api/chat', {
        'message': 'Show projects', 'card_protocol': 'a2ui-v0.9.1',
    }).json()
    assert 'record_cards' not in reply
    create, model, components = reply['a2ui']
    assert create['version'] == 'v0.9.1'
    assert create['createSurface']['catalogId'].endswith('/chat-cards/v1')
    assert components['updateComponents']['components'][0]['id'] == 'root'
    title = components['updateComponents']['components'][1]['text']['path'][1:]
    assert model['updateDataModel']['value'][title] == 'Fictional A2UI Annex'
