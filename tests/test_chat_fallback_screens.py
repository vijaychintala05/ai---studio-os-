"""Each action has a real, role-appropriate fallback screen."""
from pathlib import Path
from types import SimpleNamespace
import ast
import re

from studioos.chat_actions import ACTIONS, run_ai_action
from studioos.chat_screens import ACTION_SCREENS


def test_every_action_has_existing_screen():
    assert set(ACTION_SCREENS) == {item['key'] for item in ACTIONS}
    nav = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'nav.js').read_text(encoding='utf-8')
    for screen in ACTION_SCREENS.values():
        assert f"view: '{screen['view']}'" in nav


def test_fallback_offers_allowed_page_and_denial_has_no_finance_button():
    manager = run_ai_action(None, SimpleNamespace(role='manager'), 'books_ledger_draft', {}, 1)
    assert manager['links'] and manager['links'][0]['view'] == 'ledger'
    site = run_ai_action(None, SimpleNamespace(role='site_engineer'), 'ledger_reports', {'report': 'trial_balance'}, 1)
    assert not site['links']
    leave = run_ai_action(None, SimpleNamespace(role='site_engineer'), 'request_own_leave', {}, 1)
    assert leave['links'] == [{'kind': 'screen', 'view': 'leave', 'label': 'Open Leave'}]
    viewer = run_ai_action(None, SimpleNamespace(role='viewer'), 'request_own_leave', {}, 1)
    assert not viewer['links']


def test_fallback_roles_follow_frontend_navigation():
    root = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
    nav = (root / 'nav.js').read_text(encoding='utf-8')
    interaction = (root / 'interaction.js').read_text(encoding='utf-8')
    menu_block = interaction.split('const ROLE_MENU = {', 1)[1].split('};', 1)[0]
    menus = {role: ast.literal_eval(items) for role, items in re.findall(r'(\w+):\s*(\[[^\]]*\])', menu_block)}
    needs = {'books': {'admin', 'accounts'}, 'finance': {'admin', 'accounts', 'manager'},
             'approver': {'admin', 'manager'}, 'admin': {'admin'}}
    for action, target in ACTION_SCREENS.items():
        match = re.search(r"\{view: '" + re.escape(target['view']) + r"'[^}]*\}", nav)
        assert match, action
        needed = re.search(r"need: '(\w+)'", match.group())
        for role in target['roles']:
            assert role not in menus or target['view'] in menus[role], (action, role, target['view'])
            assert not needed or role in needs[needed[1]], (action, role, target['view'])
