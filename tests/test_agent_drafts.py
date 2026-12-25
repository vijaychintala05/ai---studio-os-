"""Draft tools generated from the form models: the tool shape must follow the forms, and they only propose.
Fictional data only."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from studioos import agent_drafts as ad
from studioos import chat_structured_drafts as structured
from studioos.roles import ALL_ROLES


@pytest.fixture
def drafts_on(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')


def _user(role):
    return SimpleNamespace(role=role, username='fictional.user')


def _form_fields(key):
    """Field names straight from the Pydantic models (or the allowed-field list for older kinds), not from schemas()."""
    from studioos.chat_actions import action_fields_schema
    from studioos.tickets import ALLOWED_FIELDS
    names = set()
    for operation, (module, name, kind) in structured._operations_for(key).items():
        if module:
            fields = {f['name'] for f in action_fields_schema(structured._model(module, name))}
        else:
            fields = set(ALLOWED_FIELDS[kind])
        names |= fields - structured._hidden_fields(kind)
    return names


def test_no_draft_tools_when_the_feature_is_off(monkeypatch):
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    assert ad.tools_for(_user('admin')) == []


def test_tools_follow_the_action_role_gate(drafts_on):
    site = {t['name'] for t in ad.tools_for(_user('site_engineer'))}
    admin = {t['name'] for t in ad.tools_for(_user('admin'))}
    assert ad.tool_name('supplier_bill_draft') not in site          # money drafts are for finance roles
    assert ad.tool_name('supplier_bill_draft') in admin
    assert ad.tool_name('project_members_admin') in admin and ad.tool_name('project_members_admin') not in \
        {t['name'] for t in ad.tools_for(_user('manager'))}           # team changes are admin only


def test_one_tool_per_operation_key_the_role_may_use(drafts_on):
    for role in ALL_ROLES:
        names = {t['name'] for t in ad.tools_for(_user(role))}
        expected = {ad.tool_name(k) for k in structured.OPERATIONS
                    if structured.available_for(k, _user(role)) and ad._action_allowed(k, _user(role))}
        # Tools a role also gets for the narrower thing its screen allows (own tasks; accounts: a supplier or client).
        narrow = {'accounts': {'project_and_work_manage', 'timer_and_work_propose'},
                  'site_engineer': {'timer_and_work_propose'}}.get(role, set())
        assert names == expected | {ad.tool_name(k) for k in narrow}, role


def test_tool_properties_match_the_form_models_and_hide_internal_fields(drafts_on):
    for tool in ad.tools_for(_user('admin')):
        key = tool['name'][len(ad.PREFIX):]
        props = set(tool['parameters']['properties']) - {'operation'}
        extra = {'quote_id'} if key == 'draft_sales_quote' else set()    # the accept step's quotation number
        assert props == _form_fields(key) | extra, key
        # Checked per operation: one tool can serve several (the leave tool hides user_id on a leave request but
        # needs it to fix someone's attendance), so the tool's combined properties may hold a field one operation hides.
        offered = structured.schemas(key, _user('admin'), ad._action_fields_schema, agent=True)
        for operation, (module, name, kind) in structured.OPERATIONS[key].items():
            if operation in offered:
                assert not (structured._hidden_fields(kind) & {f['name'] for f in offered[operation]}), (key, operation)


def test_operation_choice_is_offered_when_there_is_more_than_one(drafts_on):
    tools = {t['name']: t for t in ad.tools_for(_user('admin'))}
    bill = tools[ad.tool_name('bill_payment_draft')]
    assert bill['parameters']['properties']['operation']['enum'] == ['supplier_bill', 'purchase_order_bill']
    assert bill['parameters']['required'][0] == 'operation'


def test_tool_definitions_sent_to_the_model_have_no_internal_keys(drafts_on):
    for tool in ad.strip_internal(ad.tools_for(_user('admin'))):
        assert not [k for k in tool if k.startswith('_')]


def test_a_valid_proposal_goes_to_the_sink_and_nothing_is_saved(drafts_on):
    sink = {}
    result = ad.propose('project_members_admin',
                        {'operation': 'assign_member', 'project_id': 1, 'user_id': 2}, _user('admin'), 'src-0', sink)
    assert 'error' not in result and 'Nothing has been posted' in result['status']
    assert sink['proposals'][0]['kind'] and sink['proposals'][0]['payload']['change'] == 'assign'


def test_a_draft_the_role_may_not_use_is_refused(drafts_on):
    sink = {}
    result = ad.propose('supplier_bill_draft', {'invoice_number': 'T-9'}, _user('site_engineer'), 'src-1', sink)
    assert 'error' in result and 'proposals' not in sink


def test_missing_or_wrong_details_come_back_as_a_question_not_a_crash(drafts_on):
    sink = {}
    result = ad.propose('project_members_admin', {'operation': 'assign_member', 'project_id': 'one'},
                        _user('admin'), 'src-2', sink)
    assert result.get('error') and 'proposals' not in sink


def test_unknown_detail_is_refused_without_a_proposal(drafts_on):
    sink = {}
    result = ad.propose('project_members_admin',
                        {'operation': 'assign_member', 'project_id': 1, 'user_id': 2, 'not_a_field': 1},
                        _user('admin'), 'src-3', sink)
    assert 'error' in result and 'proposals' not in sink


def test_the_drafting_prompt_tells_the_agent_to_look_numbers_up_in_the_data_tables():
    from studioos import agent_chat
    from studioos import data_workspace as dw
    prompt = agent_chat.system_prompt(drafts=True)
    for table in ('projects', 'parties', 'companies', 'accounts', 'expense_categories'):
        assert table in prompt and table in dw.BY_NAME, table      # every table the prompt names exists
    assert 'ask the person' in prompt.casefold()
    assert 'Never say something was saved' in prompt
    assert 'Never suggest you changed' not in prompt
    assert 'Never suggest you changed' in agent_chat.system_prompt(drafts=False)     # the read-only line is for questions


def test_the_brief_button_question_is_a_plain_question_the_agent_may_answer():
    import re
    from pathlib import Path
    from studioos.chat_prompt_scope import read_only_question
    source = Path(__file__).resolve().parents[1].joinpath('studioos/static/chat.js').read_text(encoding='utf-8')
    question = re.search(r"const CX_BRIEF_QUESTION = '([^']+)';", source).group(1)
    assert read_only_question(question), 'the brief button must send a question that changes nothing'
    assert 'cx-brief-ask' in source and 'sendChat(CX_BRIEF_QUESTION)' in source


def test_list_fields_are_described_as_lists_with_what_each_line_holds(monkeypatch):
    monkeypatch.setenv('STUDIOOS_AGENT_DRAFTS', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'true')
    """Seen live: invoice lines were described as text, the model sent text, and the draft was refused."""
    from types import SimpleNamespace

    from studioos.agent_drafts import tools_for

    tools = {t['name']: t for t in tools_for(SimpleNamespace(role='admin', id=1))}
    fields = tools['propose_draft_sales_invoice']['parameters']['properties']
    line = fields['lines']['items']
    assert fields['lines']['type'] == 'array' and line['type'] == 'object'
    assert {'income_account_id', 'description', 'quantity', 'rate_paise'} <= set(line['properties'])
    assert line['properties']['rate_paise']['type'] == 'integer'
    assert {'income_account_id', 'description', 'quantity', 'rate_paise'} <= set(line['required'])
    assert fields['expense_ids']['type'] == 'array'
