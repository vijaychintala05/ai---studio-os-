"""Draft tools for the AI, generated from the same operations the manual forms use.

Each entry in chat_structured_drafts.OPERATIONS becomes one tool named ``draft_<key>``. Its fields come from the
Pydantic form models (through chat_actions.action_fields_schema), so nothing is typed out by hand here.

A draft tool only proposes. ``propose`` validates the details with the same ``prepare`` the chat already uses and
returns the proposal to the caller. Nothing is saved here: the person still approves the draft ticket, and the
two-person rule and project access are enforced at approval time.

agent_chat wires these tools in when STUDIOOS_AGENT_DRAFTS=true. The server then creates one pending ticket for the
proposals (up to MAX_PROPOSALS items, all or nothing), and the chat shows it with the existing Approve card.
"""
from __future__ import annotations

import re

from . import chat_structured_drafts as structured

PREFIX = 'propose_'
OPEN_FORM = 'open_form'
ACTION_TOOL = 'draft_action'
# Draft actions the chat has that are not form operations: each runs through chat_actions.run_ai_action, the same
# checks as the older chat. The text tells the agent which fields each one reads.
ACTION_DRAFTS = {
    'site_expense_draft': ('A site expense up to 5,000 rupees: project_id, title (what was bought), amount_paise, '
                           'personal_payment (true when the person paid from their own pocket), and vendor_id, or '
                           'suggested_vendor_name, or no_vendor true with no_vendor_name (who was paid); category_id '
                           'and expense_date are optional.'),
    'record_client_receipt': ('Money received from a client against an invoice: invoice_number, amount_paise, '
                              'deposit_account (the bank or cash account name), reference (UTR or cheque number), '
                              'receipt_date.'),
    'draft_recurring_entry': 'The next entry from an approved recurring template: title, exactly as listed.',
}
MAX_OPEN_AT_ONCE = 3
MAX_PROPOSALS = 5      # related steps of one request, approved together on one card
_JSON_TYPES = {'int': 'integer', 'Optional[int]': 'integer', 'float': 'number', 'Optional[float]': 'number',
               'bool': 'boolean', 'Optional[bool]': 'boolean', 'Optional[list]': 'array'}


def _action_fields_schema(model_cls):
    from .chat_actions import action_fields_schema
    return action_fields_schema(model_cls)


def _json_type(field_type: str) -> str:
    return _JSON_TYPES.get(field_type, 'string')


def tool_name(key: str) -> str:
    return PREFIX + key


def _action_allowed(key: str, user) -> bool:
    """The same role gate the chat action table uses (chat_actions.ACTIONS), so a tool never offers more."""
    from .chat_actions import ACTIONS
    entry = next((a for a in ACTIONS if a['key'] == key), None)
    if entry is None or entry['roles'] is None:
        return entry is not None
    return user is not None and user.role in entry['roles']


def _operations_allowed(key: str, user):
    """None: every operation the role's forms allow. Otherwise the only operations this role may draft here."""
    if _action_allowed(key, user):
        return None
    return frozenset(op for op in structured.SCREEN_ALSO.get(key, ())
                     if structured.kind_allowed(structured.OPERATIONS[key][op][2], user))


def tools_for(user) -> list[dict]:
    """One tool per draft operation this person may use. Empty when the drafts feature is off."""
    out = []
    for key in structured.OPERATIONS:
        only = _operations_allowed(key, user)
        if only is not None and not only:
            continue
        operations = structured.schemas(key, user, _action_fields_schema, agent=True)
        if operations and only is not None:
            operations = {name: fields for name, fields in operations.items() if name in only}
        if not operations:
            continue
        props, required_sets, untyped = {}, [], set()
        for operation, fields in operations.items():
            required_sets.append({f['name'] for f in fields if f['required']})
            for field in fields:
                name = field['name']
                if field['type'] == 'value':      # an older kind's field with no declared type
                    if name not in props:
                        props[name] = {'type': _json_type(field['type'])}
                        untyped.add(name)
                elif name not in props or name in untyped:   # a form model's own type wins over an untyped field
                    props[name] = {'type': _json_type(field['type'])}
                    if name == 'subtasks':
                        props[name]['items'] = {'type': 'string'}
                    untyped.discard(name)
        required = sorted(set.intersection(*required_sets)) if required_sets else []
        if len(operations) > 1:
            props = {'operation': {'type': 'string', 'enum': list(operations),
                                   'description': 'Which action to propose.'}, **props}
            required = ['operation'] + required
        out.append({
            'name': tool_name(key),
            # The system prompt already explains approvals. Keep shared field schemas short;
            # prepare() still validates the fields for the selected operation.
            'description': 'Draft for approval; ask for missing or incorrect details.',
            'parameters': {'type': 'object', 'properties': props, 'required': required},
            '_operations': operations,
        })
    return out


def open_form_tool(user, forms: dict) -> dict:
    """One small tool that names the forms this person may use. Sending every form's fields with every question made
    an Admin's first request almost as large as the prompt size limit (ai_usage.reserve), so a lookup round went
    over it. The agent opens only the forms the message needs; ``open_forms`` then adds their full propose_ tools."""
    from .chat_actions import ACTIONS
    from .chat_structured_drafts import AGENT_LABELS, SCREEN_ALSO_LABELS
    labels = {a['key']: a['label'] for a in ACTIONS} | AGENT_LABELS
    keys = [name[len(PREFIX):] for name in forms]
    labels |= {key: SCREEN_ALSO_LABELS[key] for key in keys if _operations_allowed(key, user)}
    listing = '; '.join(f'{key} ({labels.get(key, key)})' for key in keys)
    return {
        'name': OPEN_FORM,
        'description': ('Open the form for a change you will propose, together with any lookups you need. Its '
                        f'{PREFIX}<form> tool is available on your next turn. Opening a form saves nothing. '
                        f'Forms: {listing}.'),
        'parameters': {'type': 'object', 'required': ['forms'], 'properties': {
            'forms': {'type': 'array', 'minItems': 1, 'maxItems': MAX_OPEN_AT_ONCE,
                      'items': {'type': 'string', 'enum': keys}}}},
    }


# A message that plainly asks for one of these gets its form in the first request. Opening it is otherwise a whole extra
# round trip to the AI (several seconds, and the full prompt again) before anything can be drafted.
_PLAIN_REQUESTS = (
    (re.compile(r'\b(?:add|create|make|new|assign|set up)\b[^.?!]{0,40}\b(?:task|to-?do|reminder)s?\b|\bremind me\b', re.I),
     'timer_and_work_propose'),
    (re.compile(r'\b(?:add|create|new)\b[^.?!]{0,25}\b(?:client|customer|supplier|vendor|project)\b(?!\s+(?:note|task|report))', re.I),
     'project_and_work_manage'),
)


def forms_asked_for(message: str) -> list[str]:
    """The form a message plainly asks for (the first that matches), so it can be open from the start."""
    return next(([key] for pattern, key in _PLAIN_REQUESTS if pattern.search(message or '')), [])


def open_forms(args: dict, forms: dict, tools: list[dict]) -> dict:
    """Add the named forms' propose_ tools to ``tools`` (the list the agent loop sends with each request).

    Only forms in ``forms`` (this person's own, from tools_for) can be opened, so this never offers more than before."""
    wanted = (args or {}).get('forms')
    if isinstance(wanted, str):
        wanted = [wanted]
    if not isinstance(wanted, list) or not wanted:
        return {'error': 'Name the form to open.'}
    opened, unknown = [], []
    for key in wanted[:MAX_OPEN_AT_ONCE]:
        tool = forms.get(tool_name(key)) if isinstance(key, str) else None
        if tool is None:
            unknown.append(str(key)[:60])
            continue
        if all(t['name'] != tool['name'] for t in tools):
            tools.append({**tool, 'opened': True})
        opened.append(tool['name'])
    if not opened:
        return {'error': 'That form is not available to you.'}
    result = {'status': 'Form ready. Call ' + ', '.join(opened) + ' with the details. Nothing has been saved.'}
    if unknown:
        result['not_available'] = unknown
    return result


def strip_internal(tools: list[dict]) -> list[dict]:
    """The tool definitions the model receives (without the internal operation list)."""
    return [{k: v for k, v in tool.items() if not k.startswith('_')} for tool in tools]


def propose(key: str, args: dict, user, source_id: str, sink: dict | None = None, *, db=None) -> dict:
    """Validate a proposed draft. Returns data for the model; the validated proposal goes to ``sink``.

    With ``db`` (the chat always passes it) an expense is first checked for its company (agent_pilot)."""
    only = _operations_allowed(key, user) if key in structured.OPERATIONS else None
    if (not structured.enabled() or key not in structured.OPERATIONS or not structured.available_for(key, user)
            or (only is not None and not only)):
        return {'error': 'That action is not available to you.'}
    details = {k: v for k, v in (args or {}).items() if v is not None and v != ''}
    kind = structured.operation_kind(key, details)
    operation = details.get('operation', next(iter(structured.OPERATIONS[key]), None))
    if only is not None and operation not in only:
        return {'error': 'That action is not available to you. Tell the person who can do it instead.'}
    if kind is not None and not structured.kind_allowed(kind, user):
        return {'error': 'That action is not available to you. Tell the person who can do it instead.'}
    try:
        kind, payload, _, _ = structured.prepare(key, details, source_id, agent=True)
    except ValueError as error:
        return {'error': str(error)}
    from .people_rules import LEAVE_REQUEST_TYPE
    if key == 'request_own_leave':
        payload['user_id'] = user.id
    elif kind in (LEAVE_REQUEST_TYPE, 'people_attendance_fix'):
        payload.setdefault('user_id', user.id)
    elif kind == 'create_task':
        from .task_panel import settle_personal_task
        payload = settle_personal_task(payload, user)
        if not structured.kind_allowed(kind, user, payload):
            return {'error': 'Their role can only add tasks of their own (personal true). A manager or architect adds project tasks.'}
    if db is not None and kind == 'sales_receipt':
        from .access import can_access_project
        from .db import SalesInvoice
        from .party_access import visible_party_ids
        from .sales_receipts import validate

        invoice = db.get(SalesInvoice, payload['invoice_id'])
        parties = visible_party_ids(db, user)
        if not invoice or (invoice.project_id is not None and not can_access_project(db, user, invoice.project_id)):
            return {'error': 'Posted sales invoice not found.'}
        if parties is not None and invoice.client_id not in parties:
            return {'error': 'Posted sales invoice not found.'}
        try:
            validate(db, kind, payload, actor=user)
        except ValueError as error:
            return {'error': str(error)}
    if db is not None and kind == 'finance_expense':
        from . import agent_pilot
        problem = agent_pilot.expense_company_problem(db, user, payload, sink)
        if problem:
            return problem
    if sink is not None:
        if kind == 'update_task' and payload.get('id') in sink.get('bulk_task_ids', ()):
            return {'error': 'This task already has a reassignment proposal in this turn.'}
        proposals = sink.setdefault('proposals', [])
        if any(p['kind'] == kind and p['payload'] == payload for p in proposals):
            return {'error': 'That change is already proposed.'}
        if len(proposals) >= MAX_PROPOSALS:
            return {'error': f'At most {MAX_PROPOSALS} changes can be proposed in one message.'}
        proposals.append({'key': key, 'kind': kind, 'payload': payload})
    return {'status': 'Draft ready for review. Nothing has been posted or saved.', 'action': key}


def action_tool(user) -> dict | None:
    """One tool for the draft actions in ACTION_DRAFTS that this person may use, or None."""
    from .chat_actions import _may
    keys = [key for key in ACTION_DRAFTS if structured.enabled() and _may(user, key)]
    if not keys:
        return None
    return {
        'name': ACTION_TOOL,
        'description': ('Draft one of these for approval. Nothing is saved. ' +
                        ' '.join(f'{key}: {ACTION_DRAFTS[key]}' for key in keys)),
        'parameters': {'type': 'object', 'required': ['action', 'fields'], 'properties': {
            'action': {'type': 'string', 'enum': keys},
            'fields': {'type': 'object'}}},
    }


def run_action(db, user, args: dict, source_id, sink: dict | None = None) -> dict:
    """Run a draft action with the older chat's own dispatcher. A draft goes to ``sink`` as a proposal; a question or
    a refusal goes back to the agent as text to pass on."""
    from .chat_actions import _may, run_ai_action
    key = (args or {}).get('action')
    fields = (args or {}).get('fields')
    if key not in ACTION_DRAFTS or not _may(user, key):
        return {'error': 'That action is not available to you.'}
    if not isinstance(fields, dict):
        return {'error': 'Give the details as fields.'}
    if key == 'site_expense_draft':
        from . import agent_pilot       # the company is chosen (or asked for) before anything is drafted
        problem = agent_pilot.expense_company_problem(db, user, {'project_id': fields.get('project_id')}, sink, can_answer=False)
        if problem:
            return problem
    result = run_ai_action(db, user, key, fields, source_id)   # unique per message: drafts key on it
    if isinstance(result, dict):
        return {'reply': result.get('text') or 'That could not be drafted. Nothing was saved.'}
    kind, payload, _questions, said = result
    if sink is not None:
        proposals = sink.setdefault('proposals', [])
        if len(proposals) >= MAX_PROPOSALS:
            return {'error': f'At most {MAX_PROPOSALS} changes can be proposed in one message.'}
        proposals.append({'key': key, 'kind': kind, 'payload': payload,
                          'site_expense': key == 'site_expense_draft' and payload.get('site_expense') is True})
    return {'status': said or 'Draft ready for review. Nothing has been posted or saved.', 'action': key}

