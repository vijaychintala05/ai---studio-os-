"""Chat fix round (Dec 2026): hidden values, forms the agent was not offered, and short, loose asks.

From the owner's test copy: a phone number typed in chat reached the model as [PHONE_1] and the model twice asked
for "the actual digits"; "open vendor form" and "new supplier" were answered with "I can't create a supplier record"
although StudioOS drafts suppliers. Scripted model, no live AI. Fictional data only."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from studioos import agent_chat, agent_drafts, chat_converse
from studioos import chat_structured_drafts as structured
from studioos.chat_actions import ACTIONS
from studioos.db import ApprovalTicketItem, Party, SessionLocal
from studioos.privacy_mask import Masker
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_work_notes import _approve, _lake_house, _login, _newest_item, _text, drafts, model  # noqa: F401
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)

PHONE = '7678962564'


def _open(form, call_id='o1'):
    return {'type': 'tool_use', 'id': call_id, 'name': 'open_form', 'input': {'forms': [form]}}


def _propose(form, args, call_id='p1'):
    return {'type': 'tool_use', 'id': call_id, 'name': agent_drafts.tool_name(form), 'input': args}


def _sent(body) -> str:
    return json.dumps(body['messages'], ensure_ascii=False)


# ---- 1. Hidden values are explained to the model, and come back as the real values ------------------------------

def test_the_model_is_told_that_placeholders_are_real_values_never_to_ask_for_again():
    for system in (agent_chat.system_prompt(drafts=False), agent_chat.system_prompt(drafts=True)):
        assert '[PHONE_1]' in system and 'Never ask the person to type them again' in system
        assert '_paise' in system


def test_a_phone_in_the_message_drafts_a_new_supplier_with_the_real_digits(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append({'content': [_open('project_and_work_manage')]})
    replies.append({'content': [_propose('project_and_work_manage', {
        'operation': 'create_vendor', 'name': 'Fictional Asahad Interiors', 'trade': 'False ceiling',
        'phone': '[PHONE_1]'})]})
    replies.append(_text('The new supplier is ready for you to check and approve on the card below.'))
    tickets = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': f'add vendor Fictional Asahad Interiors, false ceiling, phone {PHONE}'})
    assert r.status_code == 200, r.text
    assert PHONE not in _sent(bodies[0]) and '[PHONE_1]' in _sent(bodies[0])    # the model never saw the digits
    assert r.json().get('item_id') and _tickets() == tickets + 1
    kind, data, ticket_id = _newest_item()
    assert kind == 'create_vendor'
    assert data == {'name': 'Fictional Asahad Interiors', 'trade': 'False ceiling', 'phone': PHONE}
    assert PHONE in json.dumps(r.json().get('preview'), ensure_ascii=False)       # the card shows the real number
    with SessionLocal() as db:
        assert db.scalar(select(Party).where(Party.name == 'Fictional Asahad Interiors')) is None   # not saved yet
    _approve(admin, ticket_id)
    with SessionLocal() as db:
        party = db.scalar(select(Party).where(Party.name == 'Fictional Asahad Interiors'))
        assert party is not None and party.kind == 'vendor' and party.phone == PHONE


def test_a_bare_phone_number_answering_the_models_question_reaches_the_draft(admin, world, model, drafts):  # noqa: F811
    """The screenshot case: the model asked for the number, the person sent only the number."""
    replies, bodies = model
    replies.append(_text("What is Fictional Asahad Interiors' phone number?"))
    first = write(admin, 'post', '/api/chat', {'message': 'add vendor Fictional Asahad Interiors, false ceiling'})
    assert first.status_code == 200, first.text
    replies.append({'content': [_open('project_and_work_manage')]})
    replies.append({'content': [_propose('project_and_work_manage', {
        'operation': 'create_vendor', 'name': 'Fictional Asahad Interiors', 'trade': 'False ceiling',
        'phone': '[PHONE_1]'})]})
    replies.append(_text('Ready to approve.'))
    second = write(admin, 'post', '/api/chat', {'message': PHONE, 'session_id': first.json()['session_id']})
    assert second.status_code == 200, second.text
    question = _sent(bodies[1])
    assert 'phone number?' in question and '[PHONE_1]' in question and PHONE not in question
    kind, data, _ = _newest_item()
    assert kind == 'create_vendor' and data['phone'] == PHONE


def test_arguments_are_restored_at_any_depth_and_hidden_amounts_become_paise():
    masker = Masker(['Fictional Client Rao'])
    masker.mask(f'bill from Fictional Client Rao for ₹12,500 call {PHONE} or rao@example.test')
    args = {'note': 'for [CLIENT_1]', 'amount_paise': '[AMOUNT_1]',
            'lines': [{'description': 'ceiling for [CLIENT_1]', 'amount_paise': '[AMOUNT_1]'}],
            'contact': {'phone': '[PHONE_1]', 'email': '[EMAIL_1]'}}
    restored, problem = agent_chat.restore_args(masker, args)
    assert problem == ''
    assert restored == {'note': 'for Fictional Client Rao', 'amount_paise': 1_250_000,
                        'lines': [{'description': 'ceiling for Fictional Client Rao', 'amount_paise': 1_250_000}],
                        'contact': {'phone': PHONE, 'email': 'rao@example.test'}}


def test_a_lakh_amount_behind_a_placeholder_is_read_in_paise():
    masker = Masker()
    masker.mask('budget 5 lakh')
    assert agent_chat.restore_args(masker, {'amount_paise': '[AMOUNT_1]'}) == ({'amount_paise': 50_000_000}, '')


def test_a_made_up_placeholder_is_refused_with_a_plain_sentence_for_the_model():
    masker = Masker()
    masker.mask(f'call {PHONE}')
    restored, problem = agent_chat.restore_args(masker, {'phone': '[PHONE_7]'})
    assert restored is None and problem == agent_chat.MADE_UP_PLACEHOLDER


def test_a_hidden_supplier_bill_amount_reaches_the_bill_check_as_paise(admin, world, model, drafts):  # noqa: F811
    """Live-test plan question 14: the amount the person typed is hidden from the model and must not be lost."""
    replies, bodies = model
    replies.append({'content': [_open('supplier_bill_draft')]})
    replies.append({'content': [_propose('supplier_bill_draft', {
        'entity_id': 1, 'supplier_id': 1, 'invoice_number': 'FIC-9', 'bill_date': '2026-12-10',
        'due_date': '2026-12-20', 'payment_terms_days': 10, 'amount_paise': '[AMOUNT_1]',
        'lines': [{'description': 'Fictional gypsum', 'amount_paise': '[AMOUNT_1]'}]})]})
    replies.append(_text('Done.'))
    r = write(admin, 'post', '/api/chat', {'message': 'draft a bill from Fictional Tile House for Rs 12,000'})
    assert r.status_code == 200, r.text
    told = json.dumps(bodies[2]['messages'][-1], ensure_ascii=False)
    # Whatever the bill check says about the fictional supplier, it is never about the amount's type.
    assert 'amount paise' not in told and 'placeholder' not in told.casefold()


# ---- 2. Every draft the chat supports is offered to the agent ---------------------------------------------------

def test_every_draft_action_of_the_chat_is_reachable_from_the_agent():
    """approvals_manager_review is a review screen: approving is card-only, so the agent is not given it."""
    reachable = set(structured.OPERATIONS) | set(agent_drafts.ACTION_DRAFTS) | {'approvals_manager_review'}
    drafts = {a['key'] for a in ACTIONS if a['kind'] == 'draft'}
    assert drafts <= reachable, sorted(drafts - reachable)


def test_the_older_chats_contact_project_and_task_intents_are_agent_forms():
    from studioos.providers import INTENTS
    from studioos.tickets import ITEM_TYPES, RETIRED_TRACKER_KINDS
    kinds = {entry[2] for variants in structured.OPERATIONS.values() for entry in variants.values()}
    older = {i for i in INTENTS if i in ITEM_TYPES and i not in RETIRED_TRACKER_KINDS
             and i not in ('generic_record', 'suggest_schema', 'record_cost', 'update_cost', 'record_payment')}
    assert older <= kinds, sorted(older - kinds)


@pytest.fixture
def cards_on(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')


def _user(role):
    from types import SimpleNamespace
    return SimpleNamespace(role=role, username='fictional.user')


def test_open_form_names_suppliers_vendors_and_clients_for_a_manager(cards_on):
    forms = {t['name']: t for t in agent_drafts.strip_internal(agent_drafts.tools_for(_user('manager')))}
    listing = agent_drafts.open_form_tool(_user('manager'), forms)['description']
    assert 'project_and_work_manage (New or changed suppliers (vendors), clients and projects' in listing
    operations = forms['propose_project_and_work_manage']['parameters']['properties']['operation']['enum']
    assert {'create_vendor', 'update_vendor', 'create_client', 'update_client', 'create_project',
            'update_project'} <= set(operations)


def test_a_site_engineer_is_not_offered_supplier_or_client_forms(cards_on):
    names = {t['name'] for t in agent_drafts.tools_for(_user('site_engineer'))}
    assert agent_drafts.tool_name('project_and_work_manage') not in names


def test_number_fields_of_the_new_forms_are_numbers_for_the_model(cards_on):
    tools = {t['name']: t for t in agent_drafts.tools_for(_user('admin'))}
    props = tools['propose_project_and_work_manage']['parameters']['properties']
    assert props['id'] == {'type': 'integer'} and props['payment_terms_days'] == {'type': 'integer'}
    assert props['phone'] == {'type': 'string'}


def test_the_contact_forms_stay_out_of_the_older_chat(cards_on):
    older = structured.schemas('project_and_work_manage', _user('admin'), lambda model: [])
    assert 'create_vendor' not in older and 'update_project' not in older


def test_a_change_with_nothing_to_change_asks_what_should_change(cards_on):
    with pytest.raises(ValueError, match='What should change'):
        structured.prepare('project_and_work_manage', {'operation': 'update_vendor', 'id': 3}, 'src', agent=True)


def test_a_wrong_phone_asks_for_the_number_again_in_plain_words(cards_on):
    with pytest.raises(ValueError, match='10 digits'):
        structured.prepare('project_and_work_manage', {'operation': 'create_vendor', 'name': 'Fictional Supplier',
                                                       'phone': '12345'}, 'src', agent=True)


def test_an_update_changes_only_what_was_said(cards_on):
    kind, payload, _, _ = structured.prepare('project_and_work_manage', {
        'operation': 'update_vendor', 'id': 3, 'phone': f' {PHONE} '}, 'src', agent=True)
    assert kind == 'update_vendor' and payload == {'id': 3, 'phone': PHONE}


def test_a_task_change_is_a_task_update_draft(cards_on):
    kind, payload, _, _ = structured.prepare('timer_and_work_propose', {
        'operation': 'update_task', 'id': 5, 'progress': 100, 'status': 'done'}, 'src', agent=True)
    assert kind == 'update_task' and payload == {'id': 5, 'progress': 100, 'status': 'done'}


def test_a_contact_update_through_the_agent_keeps_the_card_and_saves_on_approval(admin, world, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        client = db.scalar(select(Party).where(Party.name == 'Fictional Client Mehta'))
        client_id = client.id
    replies, _ = model
    replies.append({'content': [_propose('project_and_work_manage', {
        'operation': 'update_client', 'id': client_id, 'phone': '[PHONE_1]'})]})
    replies.append(_text('The change is ready to approve.'))
    r = write(admin, 'post', '/api/chat', {'message': f'Mehta has a new number {PHONE}'})
    assert r.status_code == 200, r.text
    kind, data, ticket_id = _newest_item()
    assert kind == 'update_client' and data["id"] == client_id and data["phone"] == PHONE and data["name"] == "Fictional Client Mehta"
    _approve(admin, ticket_id)
    with SessionLocal() as db:
        assert db.get(Party, client_id).phone == PHONE


# ---- 3. Short and loose asks -------------------------------------------------------------------------------------

@pytest.mark.parametrize('text, intent', [
    ('new supplier', 'create_vendor'), ('New supplier.', 'create_vendor'), ('add vendor', 'create_vendor'),
    ('open vendor form', 'create_vendor'), ('ok open vendor form ill fill it up', 'create_vendor'),
    ("ok open vendor form, i'll fill it up", 'create_vendor'), ('pls create new suplier', 'create_vendor'),
    ('add a supplier for me', 'create_vendor'), ('I want a new supplier', 'create_vendor'),
    ('naya vendor add karo', 'create_vendor'), ('new vender', 'create_vendor'), ('new contractor', 'create_vendor'),
    ('new client', 'create_client'), ('add customer', 'create_client'), ('ek naya client banao', 'create_client'),
    ('new cleint', 'create_client'), ('create a project', 'create_project'), ('new project', 'create_project'),
    ('new task please', 'create_task'), ('add task', 'create_task'),
])
def test_short_loose_asks_start_that_draft(text, intent):
    assert chat_converse.bare_create_intent(text) == intent


@pytest.mark.parametrize('text', [
    'add vendor Fictional Asahad, false ceiling', 'new supplier Fictional Asahad 9876543210', 'what is new',
    'open project Fictional Lake House', 'show suppliers', 'new', 'how many vendors do we have',
])
def test_asks_with_details_or_questions_are_left_to_the_ai(text):
    assert chat_converse.bare_create_intent(text) == ''


@pytest.mark.parametrize('text', ['new', 'New.', 'add', 'create', 'add new'])
def test_new_on_its_own_asks_what_to_add(text):
    assert chat_converse.which_new_reply(text) == chat_converse.WHICH_NEW


def test_new_supplier_starts_the_supplier_draft_and_asks_for_the_name_without_an_ai_call(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    r = write(admin, 'post', '/api/chat', {'message': 'new supplier'})
    assert r.status_code == 200, r.text
    assert bodies == []                                   # no model call: the draft starts at once
    assert r.json()['questions'] == ['name'] and r.json()['ask'][0]['field'] == 'name'
    kind, data, _ = _newest_item()
    assert kind == 'create_vendor' and data == {}
    answer = write(admin, 'post', '/api/chat', {'message': 'Fictional Asahad Interiors',
                                               'session_id': r.json()['session_id']})
    assert answer.status_code == 200, answer.text
    with SessionLocal() as db:
        item = db.scalar(select(ApprovalTicketItem).where(ApprovalTicketItem.item_type == 'create_vendor')
                         .order_by(ApprovalTicketItem.id.desc()))
        assert item.after_data.get('name') == 'Fictional Asahad Interiors'


def test_open_vendor_form_starts_the_supplier_draft(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    r = write(admin, 'post', '/api/chat', {'message': 'ok open vendor form ill fill it up'})
    assert r.status_code == 200, r.text
    assert bodies == [] and _newest_item()[0] == 'create_vendor'
    assert "can't" not in r.json()['reply'].casefold()


def test_new_alone_asks_what_to_add_without_an_ai_call(admin, world, model, drafts):  # noqa: F811
    replies, bodies = model
    tickets = _tickets()
    r = write(admin, 'post', '/api/chat', {'message': 'new'})
    assert r.status_code == 200, r.text
    assert bodies == [] and _tickets() == tickets
    assert r.json()['reply'] == chat_converse.WHICH_NEW


# ---- 4. Chat drafts that are not forms (site expense, client receipt, recurring entry) -------------------------

def test_a_site_engineer_can_draft_a_site_expense_through_the_agent(admin, world, model, drafts):  # noqa: F811
    from tests.test_v098_universal_accounting import finance_setup
    finance_setup(admin)
    replies, bodies = model
    project_id, _ = _lake_house()
    site = _login('site.dw')
    replies.append({'content': [{'type': 'tool_use', 'id': 'a1', 'name': agent_drafts.ACTION_TOOL, 'input': {
        'action': 'site_expense_draft', 'fields': {
            'project_id': project_id, 'title': 'Fictional cement bags', 'amount_paise': '[AMOUNT_1]',
            'personal_payment': True, 'no_vendor': True,
            'no_vendor_name': 'Fictional Hardware Shop'}}}]})
    replies.append(_text('Your site expense is ready to approve.'))
    r = write(site, 'post', '/api/chat', {'message': 'spent Rs 1200 on cement for Fictional Lake House from my pocket'})
    assert r.status_code == 200, r.text
    assert agent_drafts.ACTION_TOOL in [t['name'] for t in bodies[0]['tools']]
    told = json.dumps(bodies[1]['messages'][-1], ensure_ascii=False)
    assert r.json().get('item_id'), told
    kind, data, _ = _newest_item()
    assert kind == 'finance_expense', told
    assert data.get('site_expense') is True


def test_the_action_tool_lists_only_what_the_role_may_draft(cards_on):
    site = agent_drafts.action_tool(_user('site_engineer'))
    assert site['parameters']['properties']['action']['enum'] == ['site_expense_draft']
    accounts = agent_drafts.action_tool(_user('accounts'))
    assert 'record_client_receipt' in accounts['parameters']['properties']['action']['enum']
    assert agent_drafts.action_tool(_user('viewer')) is None


def test_the_action_tool_refuses_an_action_the_role_may_not_use(cards_on):
    result = agent_drafts.run_action(None, _user('site_engineer'), {'action': 'record_client_receipt', 'fields': {}}, 1)
    assert result == {'error': 'That action is not available to you.'}
