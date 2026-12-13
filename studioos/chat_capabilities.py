"""Server-owned descriptions of the finance reports chat can read.

Names, input requirements, navigation and authorization live together so the
model prompt, direct routing and coverage can use the same descriptions.
"""
import re

from .roles import BOOKS_ROLES, MONEY_READ_ROLES

# action, report, words used in chat, screen, source route, extra fields
_REPORTS = (
    ('books_ledger_query', 'chart', 'chart of accounts', 'chart', '/api/finance-ledger/chart/{entity_id}', ()),
    ('ledger_reports', 'trial_balance', 'trial balance', 'ledger', '/api/finance-ledger/trial-balance/{entity_id}', ()),
    ('ledger_reports', 'payables', 'payables', 'ledger', '/api/finance-ledger/payables/{entity_id}', ()),
    ('books_ledger_query', 'banks', 'banks', 'ledger', '/api/finance-ledger/banks/{entity_id}', ()),
    ('ledger_reports', 'closed_periods', 'closed periods', 'ledger', '/api/finance-ledger/closed-periods/{entity_id}', ()),
    ('ledger_reports', 'journals', 'journals', 'ledger', '/api/finance-ledger/journals/{entity_id}', ()),
    ('books_ledger_query', 'advances', 'advances', 'ledger', '/api/finance-ledger/advances/{entity_id}', ()),
    ('ledger_reports', 'integrity', 'integrity', 'ledger', '/api/finance-ledger/integrity/{entity_id}', ()),
    ('books_ledger_query', 'bank_book', 'bank book', 'ledger', '/api/finance-ledger/bank-book/{bank_id}', ('bank',)),
    ('ledger_reports', 'general_ledger', 'general ledger', 'ledger', '/api/finance-ledger/general-ledger/{entity_id}/{account_id}', ('account', 'start_date?', 'end_date?')),
    ('ledger_reports', 'project_costs', 'project costs', 'projects', '/api/finance-ledger/project-costs/{project_id}', ('project',)),
    ('books_ledger_query', 'staff_claims', 'staff claims', 'ledger', '/api/finance-ledger/staff-claims/{entity_id}', ()),
    ('books_ledger_query', 'reversals', 'reversals', 'ledger', '/api/finance-ledger/reversals/{entity_id}', ()),
    ('books_ledger_query', 'account_page', 'account page', 'chart', '/api/finance-ledger/account/{entity_id}/{account_id}', ('account',)),
    ('books_ledger_query', 'watchlist', 'watched accounts', 'chart', '/api/finance-ledger/watchlist', ()),
    ('books_ledger_query', 'parties', 'party balance', 'books', '/api/books/parties/{party_id}', ('party',)),
)


def _entry(report, phrase, view, route, extra, *, status='chat', roles=MONEY_READ_ROLES):
    fields = [{'name': 'report', 'required': True}]
    if report not in ('project_costs', 'parties', 'watchlist'):
        fields.append({'name': 'company', 'required': False, 'when': 'more than one company'})
    fields.extend({'name': field.rstrip('?'), 'required': not field.endswith('?')} for field in extra)
    return {'status': status, 'view': view, 'route': route, 'roles': roles,
            'fields': fields, 'examples': (f'show {phrase}', f'list {phrase}'), 'phrase': phrase}


CAPABILITIES = {(action, report): _entry(report, phrase, view, route, fields)
                for action, report, phrase, view, route, fields in _REPORTS}
_BOOK_REPORTS = (
    ('pnl', 'profit and loss', '/api/books/reports/pnl', 'chat'),
    ('trial_balance', 'books trial balance', '/api/books/reports/trial-balance', 'chat'),
    ('balance_sheet', 'balance sheet', '/api/books/reports/balance-sheet', 'page'),
    ('gstr1', 'gstr1', '/api/books/reports/gstr1', 'page'),
    ('gstr3b', 'gstr3b', '/api/books/reports/gstr3b', 'page'),
    ('tds_register', 'tds register', '/api/books/reports/tds-register', 'page'),
    ('gst_summary', 'gst summary', None, 'page'),
)
CAPABILITIES.update({('books_reports', report): _entry(report, phrase, 'reports', route, (), status=status, roles=BOOKS_ROLES)
                     for report, phrase, route, status in _BOOK_REPORTS})
_BOOK_REPORT_ALIASES = {
    'pnl': 'pnl', 'p&l': 'pnl', 'profit and loss': 'pnl',
    'trial balance': 'trial_balance', 'books trial balance': 'trial_balance',
    'balance sheet': 'balance_sheet', 'gstr1': 'gstr1', 'gstr-1': 'gstr1',
    'gstr3b': 'gstr3b', 'gstr-3b': 'gstr3b', 'tds': 'tds_register',
    'tds register': 'tds_register', 'gst': 'gst_summary', 'gst summary': 'gst_summary',
}
_BY_PHRASE = {entry['phrase']: key for key, entry in CAPABILITIES.items()}
_DIRECT = re.compile(r'^\s*(?:please\s+)?(?:show|give|list)\s+(?:me\s+)?(?:the\s+)?(?P<report>'
                     + '|'.join(re.escape(phrase) for phrase in _BY_PHRASE)
                     + r')(?:\s+for\s+(?P<scope>[^?!]{1,150}?))?\s*[?.!]?\s*$', re.I)


def normalize_books_report(value):
    return _BOOK_REPORT_ALIASES.get(str(value or '').strip().casefold().replace('_', ' '))


def action_fields(action, role):
    """Compact model schema derived from the reports this role may use."""
    reports = [(report, data) for (key, report), data in CAPABILITIES.items()
               if key == action and data['status'] in ('chat', 'page') and role in data['roles']]
    fields = [{'name': 'report', 'type': 'str', 'required': True,
               'enum': [report for report, _ in reports]}]
    names = dict.fromkeys(field['name'] for _, data in reports for field in data['fields']
                          if field['name'] != 'report')
    for name in names:
        required_for = [report for report, data in reports
                        if any(field['name'] == name and field['required'] for field in data['fields'])]
        field = {'name': name}
        if required_for:
            field['required_for'] = required_for
        fields.append(field)
    return fields


def ambiguous_report_request(message):
    match = _DIRECT.fullmatch(message or '')
    if not match or not (match.group('scope') or '').strip():
        return None
    action, report = _BY_PHRASE[match.group('report').casefold()]
    return (action, report) if report in ('bank_book', 'general_ledger') else None


def parse_report_request(message):
    match = _DIRECT.fullmatch(message or '')
    if not match:
        return None
    action, report = _BY_PHRASE[match.group('report').casefold()]
    fields = {'report': report}
    scope = (match.group('scope') or '').strip()
    if scope:
        if report in ('bank_book', 'general_ledger'):
            return None  # "for X" could refer to either the company or the account/bank.
        field = 'project' if report == 'project_costs' else 'party' if report == 'parties' else 'company'
        fields[field] = scope
    return action, fields
