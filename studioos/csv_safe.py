"""One guard for every spreadsheet cell StudioOS writes.

A spreadsheet runs a cell that starts with = + - @ (or a tab or return) as a formula. Text in a spreadsheet is often typed
by people (names, titles, notes), so such text gets a leading apostrophe and shows as typed. A plain number such as
-500 or -12.50 is left as it is, so a column of amounts still adds up."""
from __future__ import annotations

import json
import re

_PLAIN_NUMBER = re.compile(r'-?\d+(\.\d+)?')
_FORMULA_START = ('=', '+', '-', '@')


def spreadsheet_cell(value):
    """The value to write in one cell: numbers as they are, empty for None, objects as JSON, risky text with an apostrophe."""
    if value is None:
        return ''
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return value
    if isinstance(value, (dict, list)):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    text = str(value)
    stripped = text.lstrip(' ')
    if text[:1] in ('\t', '\r', '\n') or (stripped[:1] in _FORMULA_START and not _PLAIN_NUMBER.fullmatch(stripped)):
        return "'" + text
    return text
