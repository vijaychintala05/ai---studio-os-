"""Ratchets from REFACTOR_PLAN.md: the duplicated rule may be used less over time, never more.

Each table holds today's count per file. Lowering a number is welcome (edit it here); raising one, or a new file, fails.
Fix a failure by calling the shared helper instead (see studioos/validators.py), not by editing the table upward.
"""
import pathlib
import re

SOURCE = pathlib.Path(__file__).resolve().parents[1] / 'studioos'


def counts(pattern, skip=()):
    found = {}
    for path in sorted(SOURCE.glob('*.py')):
        if path.name in skip:
            continue
        n = len(re.findall(pattern, path.read_text(encoding='utf-8')))
        if n:
            found[path.name] = n
    return found


def assert_ratchet(found, allowed, advice):
    worse = {name: (n, allowed.get(name, 0)) for name, n in found.items() if n > allowed.get(name, 0)}
    assert not worse, f'{advice} (file: now, allowed) {worse}'


# Parsing a typed date. Remaining uses read stored values or build dates from known-good parts.
FROMISOFORMAT = {
    'accounting_kernel.py': 2,
    'ageing.py': 1,
    'ai_usage.py': 1,
    'ai_wiring.py': 2,
    'bank_feed.py': 3,
    'bank_matching.py': 1,
    'bank_periods.py': 1,
    'bill_photo.py': 6,
    'bookkeeping_share.py': 2,
    'books_chat.py': 2,
    'books_details.py': 1,
    'books_extras.py': 1,
    'books_routes.py': 14,
    'budget_tools.py': 2,
    'chain.py': 1,
    'chart_of_accounts.py': 2,
    'chat_actions.py': 2,
    'chat_actions_finance.py': 1,
    'chat_card_actions.py': 1,
    'chat_cards.py': 2,
    'chat_figures.py': 1,
    'client_conversation.py': 1,
    'data_safety.py': 1,
    'demo_extractor.py': 1,
    'expense_entry.py': 1,
    'expense_tools.py': 1,
    'finance_assurance.py': 1,
    'financial_statements.py': 2,
    'fixed_assets.py': 2,
    'graph_core.py': 4,
    'home_routes.py': 1,
    'improve_routes.py': 1,
    'journal_tools.py': 3,
    'main.py': 7,
    'mcp_routes.py': 1,
    'mywork_core.py': 2,
    'notice_details.py': 1,
    'pdf_designs.py': 2,
    'pdf_templates.py': 2,
    'people_leave.py': 11,
    'people_routes.py': 2,
    'people_rules.py': 1,
    'period_core.py': 2,
    'period_rules.py': 2,
    'record_logic.py': 1,
    'recurring_budgets.py': 1,
    'report_engine.py': 2,
    'report_more.py': 2,
    'report_saved.py': 1,
    'rhythm_core.py': 1,
    'runtime_clock.py': 1,
    'safekeeping.py': 1,
    'sales_receipts.py': 1,
    'sales_routes.py': 1,
    'supplier_account.py': 2,
    'task_controls.py': 4,
    'task_panel.py': 2,
    'taxdata_core.py': 2,
    'tickets.py': 1,
    'universal_engine.py': 2,
    'universal_logic_docs.py': 1
}


def test_no_new_date_parsing_outside_validators():
    assert_ratchet(counts(r'\bfromisoformat\(', skip=('validators.py',)), FROMISOFORMAT,
                   'Use validators.iso_day / validators.day_or_none for a date a person typed')


# Parsing a rupee amount typed or pasted as digits. Use amount_text.paise_from_digits (or finance_helpers.parse_amount for
# words such as "1.5 lakh").
def test_no_new_hand_rolled_amount_parsers():
    names = [m.group(0) for path in SOURCE.glob('*.py') if path.name not in ('amount_text.py',)
             for m in re.finditer(r'^def (?:_parse_rupees_to_paise|_paise|parse_rupees\w*|_to_paise|rupees_to_paise)\b',
                                  path.read_text(encoding='utf-8'), re.M)]
    assert sorted(names) == sorted(['def _parse_rupees_to_paise', 'def _paise', 'def _paise']), (
        'Read an amount with amount_text.paise_from_digits, not a new parser: ' + repr(names))


# ---------------------------------------------------------------- phase 3: the browser reads shared lists

STATIC = SOURCE / 'static'
ROLE_NAME = r"'(?:admin|manager|accounts|architect|site_engineer|viewer)'"


def js_counts(pattern):
    found = {}
    for path in sorted(STATIC.glob('*.js')):
        n = len(re.findall(pattern, path.read_text(encoding='utf-8')))
        if n:
            found[path.name] = n
    return found


def test_no_new_role_list_checks_in_the_browser():
    """A permission check in a page script is `roleIn('APPROVER_ROLES')`, a name from roles.py, not a retyped array."""
    found = js_counts(r"\[(?:\s*%s\s*,?)+\]\.includes\(" % ROLE_NAME)
    assert_ratchet(found, {'home.js': 2}, 'Use roleIn(NAME) with a list from studioos/roles.py')   # home.js: which people get the brief


def test_every_role_list_the_browser_asks_for_exists_on_the_server():
    from studioos.roles import role_lists

    served = role_lists()
    asked = {name for path in STATIC.glob('*.js')
             for name in re.findall(r"roleIn\('([A-Z_]+)'", path.read_text(encoding='utf-8'))}
    assert asked and asked <= set(served), f'unknown role lists asked for: {sorted(asked - set(served))}'


def test_served_role_lists_are_the_roles_module_lists():
    from studioos import roles

    served = roles.role_lists()
    assert served['APPROVER_ROLES'] == list(roles.APPROVER_ROLES)
    assert served['WORK_ROLES'] == list(roles.WORK_ROLES)
    assert 'INTENT_RULES' not in served and 'CARD_ACTION_ROLES' not in served


def test_no_new_rupee_or_date_formatting_in_page_scripts():
    """Rupees come from paiseText() and days from dayText(); Intl en-IN is called in format.js and the few date-time spots below."""
    found = js_counts(r"toLocaleString\('en-IN'|toLocaleDateString\('en-IN'|Intl\.NumberFormat\('en-IN'")
    allowed = {'app.js': 5, 'format.js': 1, 'home.js': 1, 'mywork.js': 2, 'portal.js': 2, 'portal_admin.js': 1,
               'projectlist.js': 1, 'views.js': 1}
    assert_ratchet(found, allowed, 'Use paiseText() / dayText() from format.js and app.js')


def test_page_has_one_money_alias_per_screen_and_all_point_at_the_shared_formatter():
    for name, text in (('books.js', 'const bkRs = paiseText'), ('chart.js', 'const coaMoney = paiseText'),
                       ('sales.js', 'const salesMoney = paise => paiseText')):
        assert text in (STATIC / name).read_text(encoding='utf-8')
    index = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert index.index('/static/format.js') < index.index('/static/app.js')


def test_sign_in_and_studio_facts_serve_the_shared_lists(admin):
    me = admin.get('/api/auth/me').json()
    assert me['roles']['APPROVER_ROLES'] == ['admin', 'manager']
    facts = admin.get('/api/studio-facts').json()
    from studioos.form_fields import PROJECT_TYPES

    assert facts['project_types'] == list(PROJECT_TYPES) and len(facts['project_types']) == 7
