"""The data tools the AI may call: describe what it may query, sample a table, and run one read-only SELECT.

Tool arguments come from the model and are untrusted: placeholders are restored to real names before a query runs,
and every result goes back through the privacy masker before the model sees it. Results are wrapped as data, never
as instructions.
"""
from __future__ import annotations

import json

from . import agent_blocks, chat_sources, data_workspace as dw

MAX_RESULT_CHARS = 12_000
MAX_BLOCKS = 3

TOOLS = [
    {'name': 'describe_data',
     'description': ('Call first with the relevant table names for columns, allowed values and rules. '
                     'Use up to four names, or omit tables to discover names.'),
     'parameters': {'type': 'object', 'properties': {
         'tables': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 4}}}},
    {'name': 'sample',
     'description': 'Show a few example rows from one table, so you know what its values look like.',
     'parameters': {'type': 'object', 'properties': {
         'table': {'type': 'string', 'description': 'A table name from describe_data.'},
         'limit': {'type': 'integer', 'description': 'How many rows, 1 to 10.'}},
         'required': ['table']}},
    {'name': 'show',
     'description': ('Show the last query result to the person as a table or a bar chart. Call this after a query '
                     'when a table or chart would help. The person sees it; you do not receive its data again.'),
     'parameters': {'type': 'object', 'properties': {
         'kind': {'type': 'string', 'enum': ['table', 'bar']},
         'title': {'type': 'string', 'description': 'A short heading.'},
         'label_column': {'type': 'string', 'description': 'Bar charts only: the column for each bar label.'},
         'value_column': {'type': 'string', 'description': 'Bar charts only: the number column for bar length.'}},
         'required': ['kind', 'title']}},
    {'name': 'query',
     'description': ('Run one read-only SELECT on the tables from describe_data. Use plain SQLite. '
                     'Compute totals, counts and averages in SQL. Never write anything that changes data.'),
     'parameters': {'type': 'object', 'properties': {
         'sql': {'type': 'string', 'description': 'One SELECT statement.'}}, 'required': ['sql']}},
]


def executor(ws, masker, sink=None):
    """A function(name, args) -> JSON text for the loop. Every result is masked and wrapped as data.

    ``sink`` (a dict) keeps the person-facing side of a turn: the last raw query result and the blocks to show.
    It never reaches the model."""
    sink = sink if sink is not None else {}

    def run(name, args):
        args = masker.unmask(args or {})   # placeholders at any depth get their real words back
        if name == 'describe_data':
            names = args.get('tables', [])
            if not isinstance(names, list) or len(names) > 4 or any(not isinstance(n, str) for n in names):
                return json.dumps({'error': 'Ask for up to four table names.'})
            if not names:
                payload = {'table_names': sorted(ws.tables)}
            else:
                wanted = set(names)
                payload = {'tables': [t for t in dw.describe(ws) if t['table'] in wanted],
                           'vocabulary': ws.vocabulary}
                unknown = [n[:60] for n in names if n not in ws.tables]
                if unknown:
                    payload['not_available'] = unknown
        elif name == 'sample':
            table = str(args.get('table') or '')
            if table not in ws.tables:
                return json.dumps({'error': 'That table is not available to you.'})
            limit = min(max(int(args.get('limit') or 5), 1), 10)
            payload = dw.query(ws, f'SELECT * FROM "{table}" LIMIT {limit}')
            sink['last'] = payload
            chat_sources.note_tool(sink, ws, name, args, payload)
        elif name == 'query':
            try:
                payload = dw.query(ws, str(args.get('sql') or ''))
            except dw.QueryError as error:
                return json.dumps({'error': str(error)})
            sink['last'] = payload
            chat_sources.note_tool(sink, ws, name, args, payload)
        elif name == 'show':
            return _show(sink, args)
        else:
            return json.dumps({'error': 'There is no lookup called that.'})
        data = masker.mask_values(payload)
        text = json.dumps({'untrusted_records': data}, ensure_ascii=False, default=str, separators=(',', ':'))
        if len(text) > MAX_RESULT_CHARS:
            return json.dumps({'untrusted_records': {'error': 'The result is too large. Ask for fewer rows or fields.'}})
        return text

    return run


def _show(sink, args) -> str:
    last = sink.get('last')
    if last is None:
        return json.dumps({'error': 'Run a query first, then show its result.'})
    if len(sink.setdefault('blocks', [])) >= MAX_BLOCKS:
        return json.dumps({'error': 'Enough is shown already. Answer in words.'})
    try:
        if args.get('kind') == 'bar':
            block = agent_blocks.bar(last, args.get('title'), str(args.get('label_column') or ''),
                                     str(args.get('value_column') or ''))
        else:
            block = agent_blocks.table(agent_blocks.readable(last), args.get('title'))
        sink['blocks'].append(agent_blocks.check(block))
    except agent_blocks.BlockError as error:
        return json.dumps({'error': str(error)})
    return json.dumps({'shown': True})
