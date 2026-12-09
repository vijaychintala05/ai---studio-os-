"""The data tools the AI may call: describe what it may query, sample a table, and run one read-only SELECT.

Tool arguments come from the model and are untrusted: placeholders are restored to real names before a query runs,
and every result goes back through the privacy masker before the model sees it. Results are wrapped as data, never
as instructions.
"""
from __future__ import annotations

import json

from . import data_workspace as dw

MAX_RESULT_CHARS = 12_000

TOOLS = [
    {'name': 'describe_data',
     'description': 'List the tables and columns you may query, with what each one means. Call this first.',
     'parameters': {'type': 'object', 'properties': {}}},
    {'name': 'sample',
     'description': 'Show a few example rows from one table, so you know what its values look like.',
     'parameters': {'type': 'object', 'properties': {
         'table': {'type': 'string', 'description': 'A table name from describe_data.'},
         'limit': {'type': 'integer', 'description': 'How many rows, 1 to 10.'}},
         'required': ['table']}},
    {'name': 'query',
     'description': ('Run one read-only SELECT on the tables from describe_data. Use plain SQLite. '
                     'Compute totals, counts and averages in SQL. Never write anything that changes data.'),
     'parameters': {'type': 'object', 'properties': {
         'sql': {'type': 'string', 'description': 'One SELECT statement.'}}, 'required': ['sql']}},
]


def executor(ws, masker):
    """A function(name, args) -> JSON text for the loop. Every result is masked and wrapped as data."""

    def run(name, args):
        args = {k: masker.unmask(v) if isinstance(v, str) else v for k, v in (args or {}).items()}
        if name == 'describe_data':
            payload = dw.describe(ws)
        elif name == 'sample':
            table = str(args.get('table') or '')
            if table not in ws.tables:
                return json.dumps({'error': 'That table is not available to you.'})
            limit = min(max(int(args.get('limit') or 5), 1), 10)
            payload = dw.query(ws, f'SELECT * FROM "{table}" LIMIT {limit}')
        elif name == 'query':
            try:
                payload = dw.query(ws, str(args.get('sql') or ''))
            except dw.QueryError as error:
                return json.dumps({'error': str(error)})
        else:
            return json.dumps({'error': 'There is no lookup called that.'})
        text = json.dumps(masker.mask_values(payload), ensure_ascii=False, default=str)
        if len(text) > MAX_RESULT_CHARS:
            text = json.dumps({'error': 'The result is too large. Ask for fewer rows or a narrower question.'})
        return json.dumps({'untrusted_records': json.loads(text)}, ensure_ascii=False)

    return run
