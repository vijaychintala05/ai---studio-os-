"""'What is the profit of Harbour House?', 'How much has the client paid on it?': one project's money, answered from the
reader the project page uses (financial_statements.project_accounting_summary), never by the AI. Read only.

Only a plain question about one project the person can see is answered. Anything else, and any question about a period
(these figures are for the whole project), returns None so the rest of chat answers it.
"""
from __future__ import annotations

import re

from sqlalchemy import select

from .access import visible_project_ids
from .cost_question import _where_and_when
from .db import Project
from .money_format import inr
from .security import FINANCE_WRITE

_WHAT = r"(?:(?:please\s+)?(?:what(?:'s|\s+is|\s+are)|show(?:\s+me)?|give\s+me|tell\s+me|check)\s+)?(?:the\s+|our\s+|its\s+)?(?:total\s+|current\s+)?"
_HOW = r'(?:how\s+much|what)(?:\s+money)?\s+'
_END = r"(?:\s+(?:of|for|on|at|in|from|to|by))?(?:\s+(?:the|this|that)\s+(?:project|site))?(?:\s+(?:so\s+far|till\s+now|until\s+now|in\s+total|now|yet))?"
_SUPPLIER = r'(?:the\s+|our\s+)?(?:suppliers?|vendors?|contractors?)'
_CLIENT = r'(?:the\s+|our\s+)?(?:client|customer)'
_TOPICS = tuple((topic, re.compile(rf'(?:{"|".join(shapes)}){_END}', re.I)) for topic, shapes in (
    ('profit', (_WHAT + r'(?:net\s+|gross\s+)?(?:profit(?:\s+(?:and|or)\s+loss)?|profitability|margin)',
                _HOW + r'profit\s+(?:have\s+we\s+made|did\s+we\s+make|are\s+we\s+making|is\s+there)',
                r'are\s+we\s+(?:making|losing)\s+(?:a\s+)?(?:profit|loss|money)')),
    ('cash', (_WHAT + r'cash(?:\s+(?:position|flow|balance))',)),
    ('received', (_HOW + rf'(?:has|did|have)\s+{_CLIENT}\s+(?:paid|pay)(?:\s+us)?',
                  _HOW + rf'(?:have\s+we|did\s+we|has\s+been|was|is)\s+(?:received?|collected?)(?:\s+from\s+{_CLIENT})?',
                  _WHAT + rf'(?:amount|money|payments?)\s+(?:received|collected)(?:\s+from\s+{_CLIENT})?')),
    ('receivable', (_HOW + rf'(?:does|do)\s+{_CLIENT}\s+(?:still\s+)?owe(?:\s+us)?',
                    _HOW + rf'is\s+(?:still\s+)?(?:owed|due|pending|outstanding)\s+(?:by|from)\s+{_CLIENT}',
                    _WHAT + r'(?:client|customer)\s+(?:dues?|outstanding|balance)')),
    ('payable', (_HOW + rf'(?:do\s+we\s+(?:still\s+)?owe(?:\s+to)?|is\s+(?:still\s+)?(?:owed|due|pending|outstanding|payable)\s+to)\s+{_SUPPLIER}',
                 _WHAT + r'(?:supplier|vendor)\s+(?:dues?|outstanding|balance)')),
    ('invoiced', (_HOW + rf'(?:have\s+we|did\s+we|has\s+been|was|is)\s+(?:invoiced?|billed?)(?:\s+(?:to\s+)?{_CLIENT})?',)),
    ('paid_out', (_HOW + r'(?:have\s+we|did\s+we|has\s+been|was)\s+(?:paid|pay)\s+out',)),
    ('summary', (_WHAT + r'(?:money|financial|finance|accounting)\s+(?:summary|position|status)',
                 _WHAT + r'project\s+accounting')),
))


_NO_MONEY = "Your role does not include viewing a project's money. Ask the Admin or accounts."
_PROFIT_ASKED = re.compile(r'\b(?:profit\w*|(?:our|net|gross|project|profit)\s+margins?)\b', re.I)
_A_CHANGE = re.compile(r'\s*(?:please\s+)?(?:create|add|make|remind|assign|draft|record|write|note|change|update|set|mark|close|move|open)\b', re.I)


def read(message, project_names):
    """(topic, project name), or None when this is not a plain question about one project's money."""
    text, project, period = _where_and_when(message, project_names)
    if not project or period or any(name != project and name.casefold() in text.casefold() for name in project_names):
        return None
    text = re.sub(r"\s*['’]s\b\s*(?=$|\w)", ' ', text.replace(' ’', '’')) if re.search(r"(?:^|\s)['’]s\b", text) else text
    text = ' '.join(text.split()).strip(' ?.!,')
    return next(((topic, project) for topic, pattern in _TOPICS if pattern.fullmatch(text)), None)


def _sentence(topic, name, data):
    cash = data['cash']
    if topic == 'profit':
        net, gross = data['pnl']['net_profit_paise'], data['pnl']['gross_profit_paise']
        return (f"{name}: net {'profit' if net >= 0 else 'loss'} in Books {inr(abs(net))} (invoiced less costs"
                f"{' and staff time' if data['staff_time_paise'] else ''}). Gross {'profit' if gross >= 0 else 'loss'} {inr(abs(gross))}. "
                'This is what is recorded so far, not a forecast.')
    if topic == 'cash':
        return (f"{name}: cash position {inr(cash['cash_position_paise'])} "
                f"({inr(cash['cash_in_paise'])} received, {inr(cash['paid_out_paise'])} paid out).")
    if topic == 'received':
        text = f"{name}: the client has paid {inr(data['received_paise'])} on invoices of {inr(data['invoiced_paise'])}"
        if data['tds_withheld_paise']:
            text += f", and held back {inr(data['tds_withheld_paise'])} as TDS"
        text += f". Still owed: {inr(data['receivable_paise'])}."
        if cash['client_advances_unused_paise']:
            text += f" An advance of {inr(cash['client_advances_unused_paise'])} is also held, not yet used on an invoice."
        return text
    if topic == 'receivable':
        return f"{name}: the client owes {inr(data['receivable_paise'])} on invoices of {inr(data['invoiced_paise'])}."
    if topic == 'payable':
        text = f"{name}: {inr(cash['owed_to_suppliers_paise'])} is owed to suppliers."
        if cash['supplier_advances_open_paise']:
            text += f" Advances of {inr(cash['supplier_advances_open_paise'])} are paid and not yet set against a bill."
        return text
    if topic == 'invoiced':
        return f"{name}: {inr(data['invoiced_paise'])} invoiced to the client. Still owed: {inr(data['receivable_paise'])}."
    return f"{name}: {inr(cash['paid_out_paise'])} paid out from bank and cash."


def answer(db, user, message) -> dict | None:
    """{'text', 'links'} for a question about one project's money, else None."""
    if len(str(message or '')) > 200 or not re.search(
            r'\b(?:profit\w*|margin|cash|paid|pay|receiv\w+|collect\w*|ow\w+|dues?|invoiced?|billed?|outstanding|balance|pending|'
            r'summary|position|status|accounting|making|losing|money|payments?)\b', str(message or ''), re.I):
        return None
    allowed = visible_project_ids(db, user)
    projects = {name: ident for ident, name in db.execute(select(Project.id, Project.name).where(Project.deleted_at.is_(None)))
                if allowed is None or ident in allowed}
    asked = read(message, list(projects))
    if asked is None:
        # Any other way of asking for profit gets the same plain answer in a role that has no money, not a guess at something else.
        if user.role not in FINANCE_WRITE and _PROFIT_ASKED.search(str(message)) and not _A_CHANGE.match(str(message)):
            return {'text': _NO_MONEY, 'links': []}
        return None
    topic, name = asked
    if user.role not in FINANCE_WRITE:
        return {'text': _NO_MONEY, 'links': []}
    if topic == 'summary':
        from .chat_actions_finance import handle_project_accounting
        reply = handle_project_accounting(db, user, str(projects[name]))
        return {'text': reply['text'], 'links': reply['links']}
    from .financial_statements import project_accounting_summary
    return {'text': _sentence(topic, name, project_accounting_summary(db, projects[name])) + ' Approved entries only.',
            'links': [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}]}
