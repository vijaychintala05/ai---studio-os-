"""Role-filtered help from known capabilities and page access rules."""
import re

from .chat_capabilities import CAPABILITIES, parse_report_request
from .roles import BOOKS_ROLES

VENDOR_QUESTION = re.compile(r'^\s*where (?:do|can) i (?:add|create) (?:a |an |the )?(?:vendor|supplier)\s*[?.!]?\s*$', re.I)
REPORT_LOCATION = re.compile(r'^\s*where (?:do|can) i (?:find|see|open)\s+(?:the\s+)?(.+?)\s*[?.!]*\s*$', re.I)
CREATE_LOCATION = re.compile(r'^\s*where (?:do|can) i (?:add|create) (?:a |an |the )?(project|task|client)\s*[?.!]?\s*$', re.I)
_CREATE_PAGES = {'project': ('create_project', 'projects'), 'task': ('create_task', 'tasks'),
                 'client': ('create_client', 'projects')}


def report_location_request(message):
    match = REPORT_LOCATION.fullmatch(message or '')
    return parse_report_request('show ' + match.group(1)) if match else None


def create_location(message, user):
    from .roles import INTENT_RULES
    from .chat_screens import _SCREENS

    match = CREATE_LOCATION.fullmatch(message or '')
    if not match:
        return None
    intent, view = _CREATE_PAGES[match.group(1).casefold()]
    label, roles = _SCREENS[view]
    role = getattr(user, 'role', None)
    if role not in INTENT_RULES[intent][0] or role not in roles:
        return {'text': 'Ask the Admin or manager for help with this task.', 'links': []}
    return {'text': f'Open {label} to start. The change is reviewed before it is saved.',
            'links': [{'label': f'Open {label}', 'view': view, 'kind': 'screen'}]}


def report_location(message, user):
    parsed = report_location_request(message)
    if not parsed:
        return None
    action, fields = parsed
    data = CAPABILITIES[(action, fields['report'])]
    if getattr(user, 'role', None) not in data['roles']:
        return {'text': 'Ask the Admin or accounts for help with this report.', 'links': []}
    labels = {'chart': 'Chart of accounts', 'ledger': 'Accounting and setup',
              'projects': 'Projects', 'books': 'Books and cash', 'reports': 'Reports and tax'}
    view = data['view']
    if view == 'books' and getattr(user, 'role', None) not in BOOKS_ROLES:
        return {'text': 'Ask the Admin or accounts for help with this report.', 'links': []}
    label = labels.get(view)
    if not label:
        return {'text': 'Ask the Admin or accounts where to find this report.', 'links': []}
    return {'text': f'Open {label} to find {fields["report"].replace("_", " ")}.',
            'links': [{'label': f'Open {label}', 'view': view, 'kind': 'screen'}]}


def capabilities(user):
    role = getattr(user, 'role', None)
    return [{'action': action, 'report': report, 'status': data['status'],
             'view': None if data['view'] == 'books' and role not in BOOKS_ROLES else data['view']}
            for (action, report), data in CAPABILITIES.items() if role in data['roles']]


def action_location(topic, user):
    """Locate a known action without revealing a page the role cannot open."""
    from .chat_actions import ACTIONS
    from .chat_screens import ACTION_SCREENS

    name = str(topic or '').strip().casefold()
    matches = [action for action in ACTIONS
               if name and name in (action['key'].casefold(), action['label'].casefold())]
    if len(matches) != 1:
        return None
    action = matches[0]
    if action['roles'] is not None and getattr(user, 'role', None) not in action['roles']:
        return {'text': 'Ask the Admin or accounts for help with this task.', 'links': []}
    target = ACTION_SCREENS.get(action['key'])
    if not target or getattr(user, 'role', None) not in target['roles']:
        return {'text': 'Ask the Admin or accounts for help with this task.', 'links': []}
    return {'text': f"Open {target['label']} to find this task.",
            'links': [{'label': f"Open {target['label']}", 'view': target['view'], 'kind': 'screen'}]}


def vendor_reply(user):
    if getattr(user, 'role', None) not in BOOKS_ROLES:
        return {'text': 'Ask the Admin or accounts to add the supplier in Books.', 'links': []}
    return {'text': 'Open Books and cash and choose New supplier. The change is reviewed before it is saved.',
            'links': [{'label': 'Open Books and cash', 'view': 'books', 'kind': 'screen'}]}
