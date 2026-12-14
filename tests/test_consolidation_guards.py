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
