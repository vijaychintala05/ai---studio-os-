"""The Books report reader for the AI agent: the same governed reports chat already runs, not a second copy.

Money figures follow accounting rules that raw tables can get wrong (reversals, locked periods, outstanding balances,
tax). So the agent asks ``books_report`` for them. Each call goes through ``chat_actions.run_ai_action``, which
re-checks the person's role and returns the report text. Which reports and fields exist for a person comes from
``chat_capabilities.action_fields``, so nothing is listed by hand here.
"""
from __future__ import annotations

TOOL = 'books_report'
ACTIONS = ('books_reports', 'ledger_reports', 'books_ledger_query')
MAX_TEXT = 6000


def _allowed(user) -> list[str]:
    from .chat_actions import _may
    return [a for a in ACTIONS if _may(user, a)]


def tool_for(user) -> dict | None:
    """The tool definition for this person, or None when their role has no Books reports."""
    from .chat_capabilities import action_fields
    actions = _allowed(user)
    if not actions:
        return None
    reports, parameters = {}, {}
    for action in actions:
        for field in action_fields(action, user.role):
            if field['name'] == 'report':
                reports[action] = list(field.get('enum') or [])
            else:
                parameters[field['name']] = {'type': 'string', 'description': 'Only for the reports that need it.'}
    reports = {a: r for a, r in reports.items() if r}
    if not reports:
        return None
    listing = '; '.join(f"{action}: {', '.join(names)}" for action, names in reports.items())
    return {
        'name': TOOL,
        'description': ('Run one of the app\'s own Books reports. Prefer this for money figures (profit, trial balance, '
                        'payables, bank book, ledger, GST): it follows the accounting rules, including reversals and '
                        'locked periods. If it asks a question, ask the person. Reports by action - ' + listing + '.'),
        'parameters': {'type': 'object', 'properties': {
            'action': {'type': 'string', 'enum': list(reports)},
            'report': {'type': 'string', 'enum': sorted({n for names in reports.values() for n in names})},
            **parameters}, 'required': ['report']},
    }


def _actions_for(user, report: str) -> list[str]:
    """The actions that offer this report. The model may leave `action` out when only one does."""
    from .chat_capabilities import action_fields
    return [a for a in _allowed(user)
            if any(f['name'] == 'report' and report in (f.get('enum') or []) for f in action_fields(a, user.role))]


def run(db, user, args: dict, message_id: int) -> dict:
    """Run one report. Returns data for the model: the text and any question to ask the person."""
    from .chat_actions import run_ai_action
    action = str((args or {}).get('action') or '')
    if not action:
        found = _actions_for(user, str((args or {}).get('report') or ''))
        if len(found) > 1:
            return {'error': 'More than one action offers that report. Ask again and say which action: ' + ', '.join(found) + '.'}
        action = found[0] if found else ''
    if action not in _allowed(user):
        return {'error': 'That report is not available to you.'}
    fields = {k: v for k, v in args.items() if k != 'action' and v not in (None, '')}
    result = run_ai_action(db, user, action, fields, message_id)
    if not isinstance(result, dict):       # a draft tuple: reports never draft
        return {'error': 'That is not a report.'}
    out = {'text': str(result.get('text') or '')[:MAX_TEXT]}
    if result.get('questions'):
        out['questions'] = [str(q) for q in result['questions']][:5]
    return out
