"""Tables and bar charts the chat may show, built on the server from a query result the person may see.

The model never writes these blocks. It names a result from its own query and a few display options; this module
checks every value and every size before anything reaches the browser. Values are plain text or numbers only.
"""
from __future__ import annotations

MAX_COLUMNS = 12
MAX_ROWS = 50
MAX_BARS = 30
MAX_TEXT = 200
MAX_TITLE = 120
KINDS = ('table', 'bar')


class BlockError(ValueError):
    pass


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    return text[:MAX_TEXT]


def _title(title) -> str:
    text = str(title or '').strip()
    if not text:
        raise BlockError('A table or chart needs a title.')
    return text[:MAX_TITLE]


def table(result: dict, title: str) -> dict:
    """A table block from a query result: ``{'columns': [...], 'rows': [[...], ...]}``."""
    columns = [str(c)[:60] for c in (result.get('columns') or [])][:MAX_COLUMNS]
    if not columns:
        raise BlockError('There is nothing to show in a table.')
    rows = [[_cell(v) for v in row[:MAX_COLUMNS]] for row in (result.get('rows') or [])[:MAX_ROWS]]
    return {'kind': 'table', 'title': _title(title), 'columns': columns, 'rows': rows,
            'truncated': bool(result.get('truncated')) or len(result.get('rows') or []) > MAX_ROWS}


def bar(result: dict, title: str, label_column: str, value_column: str) -> dict:
    """A bar block: one bar per row, labelled by one column and sized by a whole-number or decimal column."""
    columns = [str(c) for c in (result.get('columns') or [])]
    if label_column not in columns or value_column not in columns:
        raise BlockError('The chart needs a label column and a value column from the query.')
    li, vi = columns.index(label_column), columns.index(value_column)
    bars = []
    for row in (result.get('rows') or [])[:MAX_BARS]:
        value = row[vi]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BlockError('The chart value column must hold numbers.')
        bars.append({'label': str(row[li])[:MAX_TEXT], 'value': value})
    if not bars:
        raise BlockError('There is nothing to chart.')
    return {'kind': 'bar', 'title': _title(title), 'bars': bars,
            'max': max(abs(b['value']) for b in bars) or 1}


def check(block: dict) -> dict:
    """Re-check a block before it is saved or sent. Raises BlockError for anything unexpected."""
    if not isinstance(block, dict) or block.get('kind') not in KINDS:
        raise BlockError('Unknown block.')
    if block['kind'] == 'table':
        if set(block) - {'kind', 'title', 'columns', 'rows', 'truncated'}:
            raise BlockError('Unexpected table field.')
        if any(len(r) != len(block['columns']) for r in block['rows']):
            raise BlockError('A table row does not match its columns.')
    else:
        if set(block) - {'kind', 'title', 'bars', 'max'}:
            raise BlockError('Unexpected chart field.')
        if not all(isinstance(b.get('value'), (int, float)) and isinstance(b.get('label'), str) for b in block['bars']):
            raise BlockError('Invalid chart value.')
    return block
