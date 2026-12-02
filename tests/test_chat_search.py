"""Keyword retrieval stays in the project and citations are server-generated."""
import base64
import json

from studioos.chat_lookups import run
from studioos.privacy_mask import Masker
from tests.conftest import approved_form, write
from tests.test_chat_conversation_mode import ai, ask, make_records, tickets  # noqa: F401 (fixture)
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
