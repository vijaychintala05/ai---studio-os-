"""Keyword retrieval stays in the project and citations are server-generated."""
import base64
import json

from studioos.chat_lookups import run
from studioos.privacy_mask import Masker
from tests.conftest import approved_form, write
from tests.test_chat_conversation_mode import ai, ask, make_records, tickets  # noqa: F401 (fixture)
from tests.test_agent_work_notes import drafts, model  # noqa: F401 (scripted Claude fixtures)
from tests.test_chat_lookups import model_rounds, tool  # noqa: F401 (fixture)
from tests.test_client_portal_conversations import _record, world  # noqa: F401 (fixture)
from tests.test_client_portal_content import pack  # noqa: F401 (fixture)
from tests.test_client_portal_foundation import portal_client, portal_env  # noqa: F401 (fixtures)
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v098_universal_accounting import propose, save


def upload(admin, filename, text):
    response = write(admin, 'post', '/api/intake/upload', {
        'filename': filename, 'base64': base64.b64encode(text.encode()).decode(),
    })
    assert response.status_code == 200, response.text
    return response.json()['id']


def test_approved_extracted_text_and_notes_are_scoped_masked_and_cited(admin, model_rounds, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'fictional-intake'))
    first, second = make_records(admin)
    user_id = add_user(admin, 'fictional.reader', 'architect')
    members = f'/api/projects/{first}/members'
    assert write(admin, 'put', members, {'user_ids': [user_id]}).status_code == 200
    public = upload(admin, 'fictional-meeting.txt', 'Kitchen tiles agreement: matte gray, agreed with Asha Made Up.')
    private = upload(admin, 'fictional-private.txt', 'Kitchen tiles agreement: restricted magenta sample.')
    upload(admin, 'fictional-unfiled.txt', 'Kitchen tiles agreement: unapproved neon blue sample.')
    for source, project, title in ((public, first, 'Fictional kitchen meeting'), (private, second, 'Fictional private meeting')):
        save(admin, propose(admin, 'intake_file_accept', {'intake_id': source, 'project_id': project, 'name': title}))
    response = approved_form(admin, 'post', '/api/site-reports', {
        'project_id': first, 'note': 'Kitchen tiles: confirm the grout sample before ordering.',
    })
    assert response.status_code == 200, response.text

    def choose(number, payload):
        if number == 1:
            return tool('search_records', {'query': 'kitchen tiles'})
        raw = payload['messages'][-1]['content']
        assert 'matte gray' in raw and 'grout sample' in raw
        assert 'Asha Made Up' not in raw and '[CLIENT_' in raw
        assert not any(word in raw for word in ('magenta', 'neon blue', 'Pretend Hill Office', 'intake/'))
        return {'content': json.dumps({'intent': 'answer', 'reply': 'We agreed on matte gray tiles.',
                                       'links': [{'kind': 'external', 'href': 'https://example.test'}]})}

    model_rounds(choose)
    before = tickets()
    with client_for('fictional.reader') as staff:
        result = ask(staff, 'What did we agree about the kitchen tiles?')
        assert 'matte gray' in result['reply']
        assert result['links'] and all(link['project_id'] == first and link['kind'] == 'source' for link in result['links'])
        assert any(link['label'] == 'Fictional kitchen meeting' and link['record_kind'] == 'document'
                   for link in result['links'])
        history = '/api/chat/history/' + result['session_id']
        assert staff.get(history).json()['messages'][-1]['links'] == result['links']
        assert write(admin, 'put', members, {'user_ids': []}).status_code == 200
        latest = staff.get(history).json()['messages'][-1]
        assert not latest['links'] and 'matte gray' not in latest['content']
    assert tickets() == before
    assert json.loads(run(user_id, 'search_records', '{"query":"kitchen tiles"}', Masker())) == {'matches': []}


def test_approved_conversation_record_requires_staff_portal_access(admin, world):
    project, messages = world
    _record(admin, project, list(messages), shared=False)
    allowed_user = add_user(admin, 'fictional.architect', 'architect')
    viewer = add_user(admin, 'fictional.viewer', 'viewer')
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [allowed_user, viewer]}).status_code == 200
    query = '{"query":"sink east"}'
    found = json.loads(run(allowed_user, 'search_records', query, Masker()))['matches']
    assert any(row['title'] == 'Kitchen changes agreed' and 'Sink moves east' in row['excerpt'] for row in found)
    assert not json.loads(run(viewer, 'search_records', query, Masker()))['matches']


def test_v2_approved_document_links_and_text_are_hidden_after_permission_revocation(
        admin, model, drafts, tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'fictional-intake'))
    first, second = make_records(admin)
    # make_records picks OpenAI for the legacy fixtures; this test speaks the scripted Claude format.
    assert write(admin, 'post', '/api/settings/provider', {'provider': 'claude'}).status_code == 200
    member = add_user(admin, 'fictional.proof.reader', 'architect')
    path = f'/api/projects/{first}/members'
    assert write(admin, 'put', path, {'user_ids': [member]}).status_code == 200
    for filename, content, project in (
        ('fixture-visible.txt', 'Fixture window finish is chalk gray.', first),
        ('fixture-hidden.txt', 'Fixture window finish is private violet.', second),
    ):
        source = upload(admin, filename, content)
        save(admin, propose(admin, 'intake_file_accept', {'intake_id': source, 'project_id': project, 'name': filename}))
    upload(admin, 'fixture-unapproved.txt', 'Fixture window finish is unapproved green.')
    replies, bodies = model
    replies.extend([
        {'content': [{'type': 'tool_use', 'id': 'fixture-doc', 'name': 'find_project_documents',
                      'input': {'query': 'window finish'}}]},
        {'content': [{'type': 'text', 'text': 'The approved document says chalk gray.'}]},
    ])
    with client_for('fictional.proof.reader') as user:
        result = write(user, 'post', '/api/chat', {'message': 'Find the window finish in approved documents.'})
        assert result.status_code == 200, result.text
        data = result.json()
        assert 'chalk gray' in data['reply']
        assert len(data['links']) == 1 and data['links'][0]['project_id'] == first
        assert data['links'][0]['label'] == 'fixture-visible.txt'
        tool_result = json.dumps(bodies[1]['messages'][-1])
        assert 'chalk gray' in tool_result
        assert 'private violet' not in tool_result and 'unapproved green' not in tool_result
        assert write(admin, 'put', path, {'user_ids': []}).status_code == 200
        last = user.get('/api/chat/history/' + data['session_id']).json()['messages'][-1]
        assert last['sources_hidden'] and not last['links']
        assert 'chalk gray' not in last['content']


def test_document_passage_locations_are_extracted_not_invented():
    from studioos.chat_search import document_passage
    terms = ['window', 'finish']
    assert document_passage('Title only', terms) == {'location': 'Document title only', 'excerpt': ''}
    assert document_passage('First line\nWindow finish: gray', terms)['location'] == 'Extracted line 2'
    result = document_passage('Window size\fSchedule\nWindow finish: gray\fUnrelated', terms)
    assert result == {'location': 'Page 2, extracted line 2', 'excerpt': 'Window finish: gray'}


def test_comparison_needs_two_current_approved_passages(monkeypatch):
    from studioos import agent_pilot, chat_search
    rows = [{'id': i, 'project_id': 3, 'project': 'Fictional', 'title': f'Finish {i}', 'location': 'Extracted line 1',
             'excerpt': 'Window finish', 'version': str(i)} for i in (1, 2)]
    monkeypatch.setattr(chat_search, 'search_approved_documents', lambda db, user, query, project, ids: rows)
    sink = {}
    args = {'query': 'window finish', 'document_ids': [1, 2]}
    result = agent_pilot.find_project_documents(None, None, args, sink)
    assert len(result['matches']) == len(sink['sources']) == len(sink['document_links']) == 2
    assert len(agent_pilot.result_blocks(agent_pilot.FIND_PROJECT_DOCUMENTS, result)[0]['rows']) == 2
    rows.pop()
    sink = {}
    assert 'error' in agent_pilot.find_project_documents(None, None, args, sink)
    assert not sink
    assert 'error' in agent_pilot.find_project_documents(None, None, {**args, 'document_ids': [1, 1]}, sink)


def test_approved_document_keyword_benchmark_and_comparison_access(admin, ai, tmp_path, monkeypatch):
    from studioos.agent_pilot import find_project_documents
    from studioos.chat_search import search_approved_documents
    from studioos.db import SessionLocal, User

    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'fictional-benchmark'))
    first, second = make_records(admin)
    member = add_user(admin, 'fictional.benchmark', 'architect')
    path = f'/api/projects/{first}/members'
    assert write(admin, 'put', path, {'user_ids': [member]}).status_code == 200
    for name, line, project in (
        ('Alpha schedule', 'Window finish: alabaster', first),
        ('Beta schedule', 'Window finish: graphite', first),
        ('Gamma schedule', 'Window finish: restricted magenta', second),
    ):
        source = upload(admin, name.split()[0] + '.txt', line)
        save(admin, propose(admin, 'intake_file_accept', {'intake_id': source, 'project_id': project, 'name': name}))
    upload(admin, 'unfiled.txt', 'Window finish: unapproved orange')
    with SessionLocal() as db:
        user = db.get(User, member)
        queries = [('alabaster', 'Alpha schedule'), ('graphite', 'Beta schedule'),
                   ('alpha window', 'Alpha schedule'), ('beta finish', 'Beta schedule')]
        top = [search_approved_documents(db, user, q)[0]['title'] for q, _ in queries]
        assert top == [title for _, title in queries]
        for q in ('magenta', 'orange', 'unmatchedfixture'):
            assert not search_approved_documents(db, user, q)
        visible = search_approved_documents(db, user, 'window finish')
        assert {r['title'] for r in visible} == {'Alpha schedule', 'Beta schedule'}
        args = {'query': 'window finish', 'document_ids': [r['id'] for r in visible]}
        matches = find_project_documents(db, user, args, {})['matches']
        assert {r['excerpt'] for r in matches} == {'Window finish: alabaster', 'Window finish: graphite'}
    assert write(admin, 'put', path, {'user_ids': []}).status_code == 200
    with SessionLocal() as db:
        sink = {}
        response = find_project_documents(db, db.get(User, member), args, sink)
        assert set(response) == {'error'} and not sink
