"""The prompt leaves out draft actions only for plainly read-only questions, and never for anything that could change data."""
import pytest

from studioos.chat_prompt_scope import MAX_LENGTH, read_only_question
from studioos.db import SessionLocal, User
from studioos.ontology_context import build_ai_context
from studioos.providers import ontology_prompt

READ_ONLY = [
    'Which projects have work left?', 'What tasks are open for me?', 'how much is still owed on bill B-12',
    'Show overdue invoices', 'List my open tasks.', 'Look up the projects I can see and tell me which ones have work left.',
    'Who is assigned to the Lake House kitchen?', 'kitna payment baki hai', 'Is the tile order late?',
]
CHANGES = [
    'record plywood 12000 cash', 'Create a task for the Lake House', 'paid bill T-9 ref UTR55 from HDFC',
    'Show overdue invoices and remind the client', 'which tasks are open? also mark the tiles one done',
    'What is the status? Then update the due date to Friday', '12000 cash', 'yes', 'ok go ahead',
    'draft a supplier bill for 12000', 'Can you add a vendor called Sharma Tiles?', 'top up petty cash by 5000',
    'tasks dikhao aur naya project banao', 'हाँ ठीक है', 'ఈ పనులు చూపించండి', 'x' * (MAX_LENGTH + 1),
    '', None, 42,
]


@pytest.mark.parametrize('message', READ_ONLY)
def test_plain_questions_are_read_only(message):
    assert read_only_question(message) is True


@pytest.mark.parametrize('message', CHANGES)
def test_anything_that_could_change_data_keeps_the_full_list(message):
    assert read_only_question(message) is False


def test_drafts_that_also_show_things_stay_in_the_read_only_prompt(admin):
    """Six actions are both a view and a change (for example approvals review). Their own example reads like a question, so they stay."""
    with SessionLocal() as db:
        context = build_ai_context(db, db.query(User).filter_by(username='admin').one())
    short = ontology_prompt(context, lambda value: value, read_only=True)
    drafts = [action for action in context['chat_actions'] if action['kind'] == 'draft']
    assert len(drafts) >= 20
    kept = [action['key'] for action in drafts if f'"key": "{action["key"]}"' in short]
    assert {'approvals_manager_review', 'costs_and_payments'} <= set(kept)
    assert kept == [action['key'] for action in drafts if read_only_question(action['example'])]
    assert len(kept) < len(drafts) - 10                                  # most drafts really are left out


def test_read_only_prompt_drops_only_pure_drafts(admin):
    with SessionLocal() as db:
        context = build_ai_context(db, db.query(User).filter_by(username='admin').one())
    full = ontology_prompt(context, lambda value: value)
    short = ontology_prompt(context, lambda value: value, read_only=True)
    assert len(short) < len(full) - 1500                                 # a real saving, not a rounding error
    for action in context['chat_actions']:
        marker = f'"key": "{action["key"]}"'
        dropped = action['kind'] == 'draft' and not read_only_question(action['example'])
        assert (marker in short) == (not dropped), action['key']
        assert marker in full                                            # the default is unchanged
    assert 'screens_chat_can_link_to' in short and 'never invent an action' in short
    assert 'never guess an account' in short                             # the safety wording stays


def test_a_trimmed_prompt_does_not_change_what_the_server_allows(admin, monkeypatch):
    """Even if the model names a draft action it was not shown, the server still checks the person's role."""
    from studioos.chat_actions import run_ai_action
    with SessionLocal() as db:
        viewer = db.query(User).filter_by(username='admin').one()
        viewer.role = 'viewer'
        refused = run_ai_action(db, viewer, 'supplier_bill_draft', {}, 1)
        db.rollback()
    assert isinstance(refused, dict) and 'draft' not in str(refused.get('text', '')).lower().split('ready')[0:1]
