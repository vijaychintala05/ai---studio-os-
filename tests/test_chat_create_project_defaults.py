"""Creating a project from chat uses the only company, and does not ask for an undecided budget."""
from __future__ import annotations

from .test_v098_universal_accounting import finance_setup
from .test_v0914_chart_of_accounts import chat


def _missing(fields):
    return {f['key'] for f in fields if f.get('marker') == 'missing'}


def test_chat_project_takes_the_only_company_and_does_not_ask_for_budget(admin):
    entity = finance_setup(admin)
    reply = chat(admin, 'Create a project called Fictional Lake House')
    item = next(i for i in reply['preview']['items'] if i['item_type'] == 'create_project')
    ticket = admin.get(f'/api/tickets/{reply["ticket_id"]}').json()
    saved = next(i for i in ticket['items'] if i['item_type'] == 'create_project')
    assert saved['after'].get('company_id') == entity
    assert 'company_id' not in _missing(item['fields'])
    assert 'amount_paise' not in _missing(item['fields'])


def test_project_form_sending_an_empty_company_still_takes_the_only_company(admin):
    from .conftest import write
    entity = finance_setup(admin)
    for empty in (None, ''):
        r = write(admin, 'post', '/api/projects', {'name': f'Fictional Empty Company {empty!r}', 'company_id': empty})
        assert r.status_code == 200, r.text
        ticket = admin.get(f'/api/tickets/{r.json()["ticket_id"]}').json()
        saved = next(i for i in ticket['items'] if i['item_type'] == 'create_project')
        assert saved['after'].get('company_id') == entity, (empty, saved['after'])


def test_chat_project_without_a_budget_shows_no_budget_question(admin):
    finance_setup(admin)
    reply = chat(admin, 'Create a project called Fictional Budget Blank')
    item = next(i for i in reply['preview']['items'] if i['item_type'] == 'create_project')
    assert 'amount_paise' not in {f['key'] for f in item['fields']}
