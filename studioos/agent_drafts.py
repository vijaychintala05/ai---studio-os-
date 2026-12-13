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

from . import chat_structured_drafts as structured

PREFIX = 'propose_'
OPEN_FORM = 'open_form'
MAX_OPEN_AT_ONCE = 3
MAX_PROPOSALS = 5      # related steps of one request, approved together on one card
_JSON_TYPES = {'int': 'integer', 'Optional[int]': 'integer', 'float': 'number', 'Optional[float]': 'number',
               'bool': 'boolean', 'Optional[bool]': 'boolean'}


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


def tools_for(user) -> list[dict]:
    """One tool per draft operation this person may use. Empty when the drafts feature is off."""
    out = []
    for key in structured.OPERATIONS:
        if not _action_allowed(key, user):
            continue
        operations = structured.schemas(key, user, _action_fields_schema, agent=True)
        if not operations:
            continue
        props, required_sets = {}, []
        for operation, fields in operations.items():
            required_sets.append({f['name'] for f in fields if f['required']})
            for field in fields:
                props.setdefault(field['name'], {'type': _json_type(field['type']),
                                                 'description': f"Used by '{operation}'."})
        required = sorted(set.intersection(*required_sets)) if required_sets else []
        if len(operations) > 1:
            props = {'operation': {'type': 'string', 'enum': list(operations),
                                   'description': 'Which action to propose.'}, **props}
            required = ['operation'] + required
        out.append({
            'name': tool_name(key),
            'description': ('Propose a draft for the person to approve. Nothing is saved until they approve it. '
                            'If the result says a detail is missing or wrong, ask the person for it.'),
            'parameters': {'type': 'object', 'properties': props, 'required': required},
            '_operations': operations,
        })
    return out


def open_form_tool(user, forms: dict) -> dict:
    """One small tool that names the forms this person may use. Sending every form's fields with every question made
    an Admin's first request almost as large as the prompt size limit (ai_usage.reserve), so a lookup round went
    over it. The agent opens only the forms the message needs; ``open_forms`` then adds their full propose_ tools."""
    from .chat_actions import ACTIONS
    labels = {a['key']: a['label'] for a in ACTIONS}
    keys = [name[len(PREFIX):] for name in forms]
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
            tools.append(tool)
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


def propose(key: str, args: dict, user, source_id: str, sink: dict | None = None) -> dict:
    """Validate a proposed draft. Returns data for the model; the validated proposal goes to ``sink``."""
    if (not structured.enabled() or key not in structured.OPERATIONS or not structured.available_for(key, user)
            or not _action_allowed(key, user)):
        return {'error': 'That action is not available to you.'}
    details = {k: v for k, v in (args or {}).items() if v is not None and v != ''}
    kind = structured.operation_kind(key, details)
    if kind is not None and not structured.kind_allowed(kind, user):
        return {'error': 'That action is not available to you. Tell the person who can do it instead.'}
    try:
        kind, payload, _, _ = structured.prepare(key, details, source_id, agent=True)
    except ValueError as error:
        return {'error': str(error)}
    if sink is not None:
        proposals = sink.setdefault('proposals', [])
        if any(p['kind'] == kind and p['payload'] == payload for p in proposals):
            return {'error': 'That change is already proposed.'}
        if len(proposals) >= MAX_PROPOSALS:
            return {'error': f'At most {MAX_PROPOSALS} changes can be proposed in one message.'}
        proposals.append({'key': key, 'kind': kind, 'payload': payload})
    return {'status': 'Draft ready for review. Nothing has been posted or saved.', 'action': key}
