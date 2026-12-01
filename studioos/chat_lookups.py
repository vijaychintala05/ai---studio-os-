"""The in-app assistant's allowlist of permission-checked MCP read tools."""
import json

from . import mcp_protocol as protocol
from .db import SessionLocal, User
from .mcp_routes import TOOLS, WRITE_TOOLS
from .security import FINANCE_READ

READ_TOOLS = (
    'list_projects', 'get_project_status', 'get_budget_summary', 'list_open_tasks',
    'search_documents', 'get_records', 'run_report',
)
MAX_ARGUMENT_BYTES = 1200
MAX_RESULT_BYTES = 14_000


def _available(name, user):
    tool = TOOLS.get(name) if isinstance(name, str) and name in READ_TOOLS else None
    if not tool or not tool.read_only or tool.name in WRITE_TOOLS:
        return None
    if tool.name == 'get_budget_summary' and user.role not in FINANCE_READ:
        return None
    return tool


def definitions(user):
    tools = [_available(name, user) for name in READ_TOOLS]
    return [{'type': 'function', 'function': {
        'name': tool.name,
        'description': tool.description,
        'parameters': tool.definition()['inputSchema'],
    }} for tool in tools if tool]


def run(user_id, name, arguments, masker):
    """Resolve the current role and project access on each lookup."""
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user is None or not user.active:
            return '{"error":"This account no longer has access."}'
        tool = _available(name, user)
        if tool is None:
            return '{"error":"That lookup is unavailable for your role."}'
        if not isinstance(arguments, str) or len(arguments.encode()) > MAX_ARGUMENT_BYTES:
            return '{"error":"The lookup arguments are too large."}'
        try:
            parsed = masker.unmask(json.loads(arguments))
            if masker.leftovers(parsed):
                raise ValueError('Unknown privacy placeholder')
            args = protocol.check_arguments(tool, parsed)
            result = tool.handler(db, user, args)
        except (ValueError, protocol.ToolError):
            return '{"error":"No matching records you can see. Check the lookup details."}'
        if db.new or db.dirty or db.deleted:
            db.rollback()
            raise RuntimeError('A read-only lookup tried to change records.')
        data = result.get('structuredContent')
        if not isinstance(data, dict) or result.get('isError'):
            return '{"error":"The lookup did not provide records."}'
        # The model needs indexed file names, without internal storage paths.
        if name == 'search_documents':
            data = {**data, 'files': [{key: value for key, value in row.items() if key != 'path'}
                                     for row in data.get('files', [])]}
        encoded = json.dumps(_masked(data, masker, report=name == 'run_report'), ensure_ascii=False,
                             separators=(',', ':'), default=str)
        if len(encoded.encode()) > MAX_RESULT_BYTES:
            return '{"truncated":true,"note":"Use a more specific project or filter."}'
        return encoded


def _masked(value, masker, *, report=False):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key + '_paise' in value:
                continue  # Don't send an unmasked duplicate of a paise field.
            label = masker.mask(key)
            if key.endswith('_paise') and type(item) is int:
                whole, fraction = divmod(abs(item), 100)
                amount = f'₹{whole}.{fraction:02d}'
                out[label] = ('-' if item < 0 else '') + masker.mask(amount)
            else:
                out[label] = _masked(item, masker, report=report)
        return out
    if isinstance(value, list):
        return [_masked(item, masker, report=report) for item in value]
    if isinstance(value, str):
        return masker.mask(value)
    if report and type(value) in (int, float):
        # Custom reports can use any column name for an amount. Mask all raw numbers.
        return masker.mask_values(value, 'amount')
    return value
