"""One source of truth: each fact the app relies on is defined once, and every screen, API and chat answer reads it."""
import ast
import pathlib
import re

import pytest

from .conftest import approved_form, write
from .test_v090_app import chat, project
from studioos import form_fields, graph_core, money_format, roles
from studioos.db import SessionLocal, Task, User
from studioos.work_rules_core import CLOSED_TASK_STATUSES

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'studioos'
MODULES = sorted(SOURCE.glob('*.py'))


def code_of(path):
    return path.read_text(encoding='utf-8')


# ---------------------------------------------------------------- 1. what an open task is

def test_a_finished_task_has_one_definition():
    from studioos import rhythm_core

    assert CLOSED_TASK_STATUSES == ('done', 'closed', 'cancelled')
    assert rhythm_core.CLOSED is CLOSED_TASK_STATUSES
    for path in MODULES:
        if path.name == 'work_rules_core.py':
            continue
        text = code_of(path)
        assert not re.search(r"Task\.status\s*(?:!=|==)", text), f'{path.name} compares Task.status to a literal'
        assert not re.search(r"""\(\s*\[?\s*['"]done['"]\s*,\s*['"]closed['"]""", text), (
            f'{path.name} lists the finished task statuses again; import CLOSED_TASK_STATUSES')


def test_every_screen_and_the_chat_agree_on_open_tasks(admin):
    project(admin)
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    made, me = {}, admin.get('/api/auth/me').json()['user']['username']         # "my open tasks" are the ones given to me
    for title in ('Open one', 'Done one', 'Cancelled one', 'Closed one'):
        made[title] = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': title, 'assignee': me}).json()['id']
    with SessionLocal() as db:
        for title, status in (('Open one', 'open'), ('Done one', 'done'), ('Cancelled one', 'cancelled'), ('Closed one', 'closed')):
            db.get(Task, made[title]).status = status
        db.commit()
    assert admin.get('/api/summary').json()['open_tasks'] == 1
    listed = chat(admin, 'show my open tasks')['reply']
    assert 'Open one' in listed
    assert not any(name in listed for name in ('Done one', 'Cancelled one', 'Closed one'))
    from studioos.view_templates import TEMPLATES

    overdue = next(t for t in TEMPLATES if t['key'] == 'overdue_tasks')['spec']
    mentioned = {c['value'] for c in conditions(overdue) if c['field'] == 'status'}
    assert mentioned == set(CLOSED_TASK_STATUSES)                  # the template excludes every finished status, not just 'done'


def conditions(node):
    """Every {'field', 'op', 'value'} condition inside a view spec."""
    found = []
    if isinstance(node, dict):
        if {'field', 'op', 'value'} <= node.keys():
            found.append(node)
        for value in node.values():
            found += conditions(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            found += conditions(value)
    return found


# ---------------------------------------------------------------- 3. who may do what

ALIASES = {
    'security': {'ROLES': 'ALL_ROLES', 'FINANCE_READ': 'MONEY_READ_ROLES', 'FINANCE_WRITE': 'MONEY_WRITE_ROLES', 'APPROVERS': 'APPROVER_ROLES'},
    'graph_core': {'ROLES': 'ALL_ROLES', 'APPROVER_ROLES': 'RECORD_APPROVER_ROLES'},
    'access': {'ALL_PROJECT_ROLES': 'ALL_PROJECTS_ROLES'},
    'budget_rules': {'READ_ROLES': 'MONEY_READ_ROLES'},
    'project_page': {'MONEY_ROLES': 'MONEY_READ_ROLES'},
    'time_rules': {'RATE_ROLES': 'RATE_ROLES', 'MANAGE_ROLES': 'MANAGE_ROLES'},
    'books_routes': {'BOOKS_ROLES': 'BOOKS_ROLES', 'AMOUNT_ROLES': 'AMOUNT_ROLES', 'CONTACT_ROLES': 'CONTACT_ROLES'},
    'chat_actions': {'AMOUNT_ROLES': 'AMOUNT_ROLES', 'ADMIN_ONLY': 'ADMIN_ONLY'},
    'chat_actions_finance': {'BOOKS_ROLES': 'BOOKS_ROLES', 'APPROVER_ROLES': 'APPROVER_ROLES', 'SITE_EXPENSE_ROLES': 'SITE_EXPENSE_ROLES'},
    'chat_actions_ops': {'STAFF_WRITE_ROLES': 'STAFF_WRITE_ROLES', 'WORK_ROLES': 'WORK_ROLES', 'PORTAL_STAFF_ROLES': 'PORTAL_STAFF_ROLES',
                         'APPROVER_ROLES': 'APPROVER_ROLES', 'ADMIN_ONLY': 'ADMIN_ONLY'},
    'client_conversation': {'PROPOSERS': 'PORTAL_STAFF_ROLES'},
    'client_portal_chat': {'STAFF_ROLES': 'PORTAL_STAFF_ROLES'},
    'period_routes': {'READERS': 'PERIOD_READ_ROLES'},
    'projectchat': {'CHAT_ROLES': 'CHAT_ROLES'},
    'search_routes': {'PARTY_ROLES': 'PARTY_READ_ROLES'},
    'site_expense': {'SITE_ROLES': 'SITE_EXPENSE_ROLES'},
    'snag_photos': {'PHOTO_ROLES': 'PHOTO_ROLES'},
    'taxdata': {'ROLES': 'TAX_ROLES'},
    'viewspec_rules': {'PROPOSERS': 'VIEW_PROPOSER_ROLES', 'BROAD_SCOPE_ROLES': 'BROAD_SCOPE_ROLES'},
    'work_mgmt_routes': {'WORK_WRITE_ROLES': 'WORK_ROLES', 'APPROVER_ROLES': 'APPROVER_ROLES'},
}


def test_every_role_list_is_the_one_in_roles_py(admin):
    import importlib

    for module, names in ALIASES.items():
        loaded = importlib.import_module(f'studioos.{module}')
        for name, concept in names.items():
            assert getattr(loaded, name) is getattr(roles, concept), f'{module}.{name} is a second copy of roles.{concept}'


def test_chat_help_and_fallbacks_use_canonical_page_roles():
    from studioos import chat_app_help, chat_screens

    assert chat_app_help.BOOKS_ROLES is roles.BOOKS_ROLES
    assert chat_screens._SCREENS['books'][1] is roles.BOOKS_ROLES
    assert chat_screens._SCREENS['tasks'][1] is roles.TASK_SCREEN_ROLES
    assert chat_screens._SCREENS['ledger'][1] is roles.MONEY_READ_ROLES


def test_no_module_defines_its_own_copy_of_a_role_list():
    canonical = {frozenset(value) for name, value in vars(roles).items()
                 if name.isupper() and isinstance(value, tuple) and all(isinstance(r, str) for r in value)}
    role_names = set(roles.ALL_ROLES)
    for path in MODULES:
        if path.name == 'roles.py':
            continue
        for node in ast.parse(code_of(path)).body:
            if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
                continue
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                continue
            if (isinstance(value, (tuple, list, set, frozenset)) and value and all(isinstance(r, str) for r in value)
                    and set(value) <= role_names):
                pytest.fail(f'{path.name}:{node.lineno} {node.targets[0].id} is a role list; define it in studioos/roles.py')


def test_the_proposal_permission_matrix_is_unchanged(admin):
    """Which role may propose which change, written out in full so a refactor cannot loosen or tighten it by accident."""
    from fastapi import HTTPException
    from types import SimpleNamespace

    from studioos.main import authorize_intent

    # Changed on purpose: accounts may add a supplier or client, as the Books screen already lets them (FINANCE_WRITE).
    allowed = {
        'create_project': {'admin', 'manager'}, 'update_project': {'admin', 'manager'},
        'create_client': {'admin', 'manager', 'accounts'}, 'update_client': {'admin', 'manager'},
        'create_vendor': {'admin', 'manager', 'accounts'}, 'update_vendor': {'admin', 'manager'},
        'suggest_schema': {'admin', 'manager'},
        'create_task': {'admin', 'manager', 'architect'},
        'update_task': {'admin', 'manager', 'architect', 'site_engineer'},
        'task_comment': {'admin', 'manager', 'architect', 'site_engineer'},
        'site_update': {'admin', 'manager', 'site_engineer'},
        'record_cost': {'admin', 'manager', 'accounts'}, 'query_budget': {'admin', 'manager', 'accounts'},
        'field_rule_change': {'admin'},
    }
    for intent, who in allowed.items():
        for role in roles.ALL_ROLES:
            try:
                authorize_intent(SimpleNamespace(role=role), intent)
                permitted = True
            except HTTPException:
                permitted = False
            assert permitted == (role in who), f'{role} on {intent}: expected {role in who}'


def test_chat_card_buttons_use_the_same_lists_as_the_matching_proposals():
    from studioos import chat_card_actions

    assert chat_card_actions.ACTION_ROLES['complete'] is roles.INTENT_RULES['update_task'][0]
    assert chat_card_actions.ACTION_ROLES['comment'] is roles.INTENT_RULES['task_comment'][0]
    assert chat_card_actions.ACTION_ROLES['due_date'] is roles.INTENT_RULES['create_task'][0]
    assert chat_card_actions.ACTION_ROLES['reassign'] is roles.INTENT_RULES['create_task'][0]


# ---------------------------------------------------------------- 4. providers and money

def test_the_ai_provider_list_is_defined_once(admin):
    from studioos import ai_experience_admin, main, providers

    real = set(providers.PROVIDERS)
    assert real == {'openai', 'claude', 'gemini'}
    assert set(providers.ENV_KEY_NAMES) == set(providers.ENV_MODEL_NAMES) == set(providers.DEFAULT_MODELS) == real
    assert set(providers.SUGGESTED_MODELS) == real and set(main.PROVIDER_KEYS) == real | {'demo'}
    assert set(ai_experience_admin.LIVE_PROVIDERS) == real
    for key, entry in providers.PROVIDERS.items():
        assert entry['default_model'] in entry['suggested_models']
    shown = {row['id']: row for row in admin.get('/api/settings').json()['providers']}
    for key, entry in providers.PROVIDERS.items():
        assert shown[key]['label'] == entry['label'] and shown[key]['key_placeholder'] == entry['key_placeholder']
    assert shown['demo']['label'] == providers.DEMO_LABEL
    script = code_of(SOURCE / 'static' / 'app.js')
    assert 'Anthropic Claude' not in script and "gsk_" not in script      # the screen reads names from the server


def test_rupees_are_formatted_by_one_function():
    from studioos import chart_of_accounts, chat_actions, chat_actions_finance, chat_actions_ops, chat_ux, main

    assert chat_ux.inr is money_format.inr and chart_of_accounts.inr is money_format.inr
    assert main._fmt_inr is money_format.inr_from_rupees
    assert chat_actions._rs is money_format.inr_with_paise
    assert chat_actions_finance._rs is money_format.inr_with_paise
    assert chat_actions_ops._rs is money_format.inr_with_paise
    for path in MODULES:
        if path.name != 'money_format.py':
            assert not re.search(r'^def (?:_?fmt_inr|inr)\(', code_of(path), re.M), f'{path.name} formats rupees on its own'
    assert money_format.inr(123456789) == '₹12,34,567.89' and money_format.inr(5000) == '₹50'
    assert money_format.inr(5000, always_decimals=True) == '₹50.00' and money_format.inr(-250075) == '-₹2,500.75'
    assert money_format.inr(None) == '—' and money_format.inr_from_rupees(2500000) == '₹25,00,000.00'


# ---------------------------------------------------------------- 2. which fields a task and a project have

@pytest.mark.parametrize('form,kind', [('task', 'system.task'), ('project', 'system.project')])
def test_every_form_field_is_in_the_chat_catalog(form, kind):
    saved = form_fields._FORMS[form]
    for name in saved:
        assert name in graph_core.SYSTEM_TYPES[kind]['attrs'], f'{name} is saved by the {form} form but the chat cannot read it'


def test_priority_saved_on_a_task_can_be_read_through_the_chat_catalog(admin):
    from studioos import chat_query

    project(admin)
    pid = next(p['id'] for p in admin.get('/api/projects').json())
    made = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Order tiles', 'priority': 'High',
                                                       'description': 'Italian marble'}).json()
    assert next(r for r in admin.get('/api/tasks').json() if r['id'] == made['id'])['priority'] == 'High'
    with SessionLocal() as db:
        boss = db.query(User).filter_by(username='admin').one()
        result, _ = chat_query.query(db, boss, {'type': 'system.task', 'fields': ['title', 'priority', 'description']})
    assert result['rows'][0]['cells'][:3] == ['Order tiles', 'High', 'Italian marble']


# ---------------------------------------------------------------- 3. the AI's vocabulary (Dec 2026 audit: AI_ONTOLOGY_AUDIT.md)

def test_the_ai_intents_are_one_list_that_the_prompt_and_the_answer_check_share():
    from studioos import providers

    assert providers.KINDS == frozenset(providers.INTENTS) and len(providers.INTENTS) == len(providers.KINDS)
    allowed = providers.SYSTEM_PROMPT.split('Allowed intent types:\n', 1)[1].split('.\n', 1)[0]
    assert [i.strip() for i in allowed.split(',')] == list(providers.INTENTS)      # 'query_approvals' was missing once


# Leave kinds are defined once, in the pure time core (owner decision D2, 9 Dec 2026); the work-management models import them.
LEAVE_KINDS_HOME = {('time_rules_core.py', 'LEAVE_KINDS')}


def test_leave_kinds_are_one_list_everywhere():
    from studioos import time_rules_core, work_mgmt_models, work_mgmt_routes

    assert work_mgmt_models.LEAVE_KINDS is time_rules_core.LEAVE_KINDS is work_mgmt_routes.LEAVE_KINDS
    assert time_rules_core.LEAVE_KINDS == ('leave', 'sick', 'holiday', 'other')


def test_work_management_lists_are_defined_once_with_their_models():
    from studioos import ontology_context, work_mgmt_models, work_mgmt_routes

    names = ('MILESTONE_STATUSES', 'MILESTONE_PHASES', 'DRAWING_DISCIPLINES', 'DRAWING_STATUSES', 'RFI_KINDS', 'RFI_STATUSES', 'BOQ_UNITS',
             'LEAVE_KINDS', 'LEAVE_STATUSES')
    for name in names:
        assert getattr(work_mgmt_routes, name) is getattr(work_mgmt_models, name)
        for path in MODULES:
            if path.name == 'work_mgmt_models.py' or (path.name, name) in LEAVE_KINDS_HOME:
                continue
            assert not re.search(rf'^{name}\s*=', code_of(path), re.M), f'{path.name} defines {name} again'
    assert 'work_mgmt_routes' not in code_of(SOURCE / 'ontology_context.py'), 'the AI context must not depend on a web route module'
    assert ontology_context  # imported: the module loads without the routes


def test_client_deliverable_kinds_agree_everywhere():
    """Three places name the kinds of a file shared with a client; they must stay the same list."""
    import json
    import typing
    from studioos import client_portal_staff, document_categories

    pack = json.loads((SOURCE / 'business_packs' / 'client_portal.json').read_text(encoding='utf-8'))
    deliverable = next(t for t in pack['types'] if t['key'] == 'client_deliverable')
    options = next(f for f in deliverable['fields'] if f['name'] == 'kind')['options']
    assert list(typing.get_args(client_portal_staff.KINDS)) == options
    assert set(document_categories.DELIVERABLE_KIND_MAP.values()) <= set(options)
    assert set(document_categories.DELIVERABLE_KIND_MAP) <= set(document_categories.FILE_CATEGORIES)
    assert {k for k in options if k in document_categories.FILE_CATEGORIES} == set(document_categories.DELIVERABLE_KIND_MAP)


def test_chart_of_accounts_lists_are_defined_once():
    """Plan step 1: chart ticket types and fields live in chart_of_accounts.py; account types, purposes and
    where-used reasons live in chart_rules.py; chart roles live in roles.py. Everyone else imports them."""
    from studioos import chart_of_accounts, chart_rules, tickets
    assert tickets.CHART_TYPES is chart_of_accounts.CHART_TYPES
    assert chart_of_accounts.ZOHO_ACCOUNT_TYPES is chart_rules.ACCOUNT_TYPES
    for typ in chart_of_accounts.CHART_TYPES:
        assert tickets.ALLOWED_FIELDS[typ] == chart_of_accounts.CHART_FIELDS[typ]
        assert typ in tickets.FINANCE_TYPES
    assert set(chart_of_accounts.CHART_FIELDS) == set(chart_of_accounts.CHART_TYPES)
    assert roles.CHART_EDIT_ROLES and set(roles.CHART_EDIT_ROLES) <= set(roles.ALL_ROLES)
    names = ('CHART_TYPES', 'CHART_FIELDS', 'ACCOUNT_TYPES', 'ZOHO_ACCOUNT_TYPES', 'ACCOUNT_PURPOSES', 'WHERE_USED')
    homes = {'chart_of_accounts.py', 'chart_rules.py'}
    for path in MODULES:
        if path.name in homes:
            continue
        for name in names:
            assert not re.search(rf'^{name}\s*=', code_of(path), re.M), f'{path.name} defines {name} again'
    for key, (label, natures, types, locked) in chart_rules.ACCOUNT_PURPOSES.items():
        assert label and natures and types and isinstance(locked, bool)
        for t in types:
            assert t in chart_rules.ACCOUNT_TYPES and chart_rules.ACCOUNT_TYPES[t][0] in natures, key


def test_account_names_compare_the_same_everywhere():
    from studioos.chart_rules import name_key
    assert name_key('  Site   Tea ') == name_key('site tea') == name_key('Site-Tea')
    assert name_key('Rent') != name_key('Rent Paid')
