"""Tables and bar charts the chat may show, built on the server from a query result the person may see.

The model never writes these blocks. It names a result from its own query and a few display options; this module
checks every value and every size before anything reaches the browser. Values are plain text or numbers only.
"""
from __future__ import annotations

import re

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


_ISO_DAY = re.compile(r'(\d{4})-(\d{2})-(\d{2})')
_CODE = re.compile(r'[a-z]+(?:_[a-z]+)+')


def _status_labels() -> dict:
    from .task_panel import TASK_STATUSES
    return dict(TASK_STATUSES)


def _heading(name: str) -> str:
    words = re.sub(r'_paise$', '', str(name)).replace('_', ' ').strip()
    return words[:1].upper() + words[1:]


def _readable_cell(column: str, value, statuses: dict):
    """What a person should read: rupees, a normal date, a status in words. Anything else is left alone."""
    if value is None or value == '':
        return '\u2014'
    if column.endswith('_paise') and isinstance(value, (int, float)) and not isinstance(value, bool):
        from .money_format import inr
        return inr(round(value))
    if isinstance(value, str):
        day = _ISO_DAY.fullmatch(value)
        if day:
            from .validators import day_or_none
            found = day_or_none(value)
            return f'{found.day} {found:%b %Y}' if found else value
        if _CODE.fullmatch(value):
            return statuses.get(value) or _heading(value)
        if 'status' in column.casefold():
            return value[:1].upper() + value[1:]
    return value


def readable(result: dict) -> dict:
    """A query result with the column names and values a person reads, instead of the stored ones."""
    columns = [str(c) for c in (result.get('columns') or [])]
    statuses = _status_labels()
    return {**result, 'columns': [_heading(c) for c in columns],
            'rows': [[_readable_cell(columns[i], v, statuses) if i < len(columns) else v for i, v in enumerate(row)]
                     for row in result.get('rows') or []]}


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
    bars, statuses = [], _status_labels()
    for row in (result.get('rows') or [])[:MAX_BARS]:
        value = row[vi]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise BlockError('The chart value column must hold numbers.')
        entry = {'label': str(_readable_cell(label_column, row[li], statuses))[:MAX_TEXT], 'value': value}
        if value_column.endswith('_paise'):
            entry['text'] = _readable_cell(value_column, value, statuses)
        bars.append(entry)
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
