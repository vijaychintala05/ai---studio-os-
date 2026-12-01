"""Provider lookups run as the current person and send only masked records."""
import json

from studioos import chat_lookups
from studioos.db import SessionLocal, User
from studioos.privacy_mask import Masker
from tests.conftest import write
from tests.test_chat_conversation_mode import ai, make_records, tickets  # noqa: F401 (fixture)
from tests.test_v0100_one_graph import add_user


def test_lookup_definitions_and_dispatch_are_read_only_and_role_scoped(admin, ai):
    first, _ = make_records(admin)
    staff = add_user(admin, 'made_up_viewer', 'viewer')
    response = write(admin, 'put', f'/api/projects/{first}/members', {'user_ids': [staff]})
    assert response.status_code == 200
    with SessionLocal() as db:
        user = db.get(User, staff)
        names = {tool['function']['name'] for tool in chat_lookups.definitions(user)}
    assert names == set(chat_lookups.READ_TOOLS) - {'get_budget_summary'}
    masker = Masker(('Asha Made Up', 'Ravi Not Real'))
    result = chat_lookups.run(staff, 'list_projects', '{}', masker)
    assert 'Fictional Lake House' in result
    assert 'Pretend Hill Office' not in result
    assert 'Asha Made Up' not in result and '[CLIENT_1]' in result
    assert 'budget' not in result
    before = tickets()
    for name in ('create_draft', 'propose_record', 'get_budget_summary'):
        assert 'error' in json.loads(chat_lookups.run(staff, name, '{}', masker))
    assert tickets() == before


def test_budget_lookup_masks_both_the_rupee_and_paise_representations(admin, ai):
    make_records(admin)
    user_id = admin.get('/api/auth/me').json()['user']['id']
    masker = Masker(('Asha Made Up', 'Ravi Not Real'))
    result = chat_lookups.run(user_id, 'list_projects', '{}', masker)
    assert '750000' not in result and '75000000' not in result
    assert 'Asha Made Up' not in result and 'Ravi Not Real' not in result
    assert '[AMOUNT_1]' in result
