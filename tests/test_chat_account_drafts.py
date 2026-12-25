"""New, changed and merged accounts, drafted in chat with the same rules as the Books screen. Fictional data only."""
import pytest

from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_draft_wiring import _tool
from tests.test_claude_provider import ask, claude, say  # noqa: F401  (fixture)
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v0914_chart_of_accounts import books

TOOL = 'propose_books_journal_or_transfer_draft'


def chart(admin):
    return books(admin)[1]


def draft(client, claude, args, words):
    claude([_tool('open_form', {'forms': ['books_journal_or_transfer_draft']})], [_tool(TOOL, args, 't2')], say('Ready.'))
    return ask(client, words)


def test_a_new_account_is_drafted_and_nothing_changes_until_approved(admin, claude):
    from tests.conftest import write
    entity = chart(admin)
    reply = draft(admin, claude, {'operation': 'open_account', 'entity_id': entity, 'name': 'Fictional Site Tea',
                                  'account_type': 'expense'}, 'Add an expense account called Fictional Site Tea')
    assert reply['preview']['items'][0]['item_type'] == 'finance_open_account', reply['reply']

    def named():
        return 'Fictional Site Tea' in admin.get(f"/api/books/accounts/export.csv?entity_id={entity}").text
    assert not named()
    r = write(admin, 'post', f"/api/tickets/{reply['ticket_id']}/approve-and-save", {'confirmed': []})
    assert r.status_code == 200, r.text
    assert named()


def test_a_bank_account_is_left_to_the_books_screen(admin, claude):
    entity = chart(admin)
    before = _tickets()
    draft(admin, claude, {'operation': 'open_account', 'entity_id': entity, 'name': 'Fictional Bank', 'account_type': 'bank'},
          'Add a bank account called Fictional Bank')
    assert _tickets() == before


@pytest.mark.parametrize('role', ['architect', 'viewer'])
def test_roles_without_books_access_are_not_offered_it(admin, claude, role):
    entity = chart(admin)
    add_user(admin, 'fictional.' + role, role)
    before = _tickets()
    draft(client_for('fictional.' + role), claude,
          {'operation': 'open_account', 'entity_id': entity, 'name': 'Fictional', 'account_type': 'expense'},
          'Add an expense account called Fictional')
    assert _tickets() == before
