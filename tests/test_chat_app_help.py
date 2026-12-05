"""App help uses role-filtered, server-defined information."""
from types import SimpleNamespace

from studioos import mcp_routes
from studioos.chat_actions import chat_action_reply, is_action_message


def test_app_help_tool_only_lists_authorized_finance_features():
    tool = mcp_routes.TOOLS['app_help']
    assert tool.read_only
    site = tool.handler(None, SimpleNamespace(role='site_engineer'), {})
    admin = tool.handler(None, SimpleNamespace(role='admin'), {})
    assert 'trial_balance' not in str(site)
    assert 'trial_balance' in str(admin)
    assert 'site_update' in str(site)


def test_vendor_location_is_role_safe():
    question = 'where do I add a vendor'
    assert is_action_message(question)
    admin = chat_action_reply(None, SimpleNamespace(role='admin'), question, 1)
    site = chat_action_reply(None, SimpleNamespace(role='site_engineer'), question, 1)
    assert admin['links'][0]['view'] == 'books'
    assert not site['links']
    assert 'ask' in site['text'].lower()


def test_where_to_find_known_report_uses_registry_and_role():
    question = 'where can I find the chart of accounts?'
    assert is_action_message(question)
    admin = chat_action_reply(None, SimpleNamespace(role='admin'), question, 1)
    site = chat_action_reply(None, SimpleNamespace(role='site_engineer'), question, 1)
    assert admin['links'][0]['view'] == 'chart'
    assert not site['links']
    assert 'ask' in site['text'].lower()


def test_app_help_tool_resolves_report_location():
    answer = mcp_routes.TOOLS['app_help'].handler(None, SimpleNamespace(role='admin'),
                                                   {'topic': 'chart of accounts'})
    assert answer['structuredContent']['links'][0]['view'] == 'chart'


def test_app_help_tool_gives_role_checked_location_for_action():
    tool = mcp_routes.TOOLS['app_help']
    admin = tool.handler(None, SimpleNamespace(role='admin'), {'topic': 'sales_unbilled_expenses'})
    site = tool.handler(None, SimpleNamespace(role='site_engineer'), {'topic': 'sales_unbilled_expenses'})
    assert admin['structuredContent']['links'][0]['view'] == 'sales'
    assert not site['structuredContent']['links']
    assert 'ask' in site['structuredContent']['help'].lower()


def test_where_to_create_task_follows_proposal_roles_and_page_access():
    question = 'where can I create a task?'
    assert is_action_message(question)
    architect = chat_action_reply(None, SimpleNamespace(role='architect'), question, 1)
    viewer = chat_action_reply(None, SimpleNamespace(role='viewer'), question, 1)
    assert architect['links'][0]['view'] == 'tasks'
    assert not viewer['links']


def test_app_help_tool_locates_task_creation_for_eligible_role():
    tool = mcp_routes.TOOLS['app_help']
    architect = tool.handler(None, SimpleNamespace(role='architect'), {'topic': 'create task'})
    viewer = tool.handler(None, SimpleNamespace(role='viewer'), {'topic': 'create task'})
    assert architect['structuredContent']['links'][0]['view'] == 'tasks'
    assert not viewer['structuredContent']['links']


def test_capability_list_does_not_promise_every_change_can_be_drafted(admin, monkeypatch):
    from tests.conftest import write
    monkeypatch.delenv('STUDIOOS_CHAT_CARDS', raising=False)
    result = write(admin, 'post', '/api/chat', {'message': 'what can you do'}).json()['reply']
    assert 'some requests' in result.lower()
    assert 'open a page' in result.lower()
    assert 'Draft for approval (nothing is saved until it is approved)' not in result
