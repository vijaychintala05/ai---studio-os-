"""Account codes and the company's code rules (plan 5.E).

Each account keeps a permanent *system code* (what the program finds it by, never shown as editable) and may have a *display
code* people use. The company decides, by an approved ticket, whether a code is required and whether new accounts get the next
number of a series for their type (for example expenses 5000, 5001, ...). Nothing here changes an account by itself.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_rules import ACCOUNT_TYPES
from .db import FinanceChartSettings

SETTINGS_FIELDS = {'entity_id', 'auto_codes', 'require_code', 'code_series', 'why'}
SERIES_KEYS = {'prefix', 'start', 'width'}
PREFIX = re.compile(r'[A-Za-z0-9-]{0,10}')
DISPLAY_CODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,29}')


def current_settings(db: Session, entity_id: int) -> dict:
    row = db.scalar(select(FinanceChartSettings).where(FinanceChartSettings.entity_id == entity_id)
                    .order_by(FinanceChartSettings.id.desc()).limit(1))
    if row is None:
        return {'auto_codes': False, 'require_code': False, 'code_series': {}, 'ticket_id': None}
    return {'auto_codes': bool(row.auto_codes), 'require_code': bool(row.require_code), 'code_series': dict(row.code_series or {}),
            'ticket_id': row.ticket_id}


def validate_settings(d: dict) -> dict:
    if set(d) - SETTINGS_FIELDS or 'entity_id' not in d:
        raise ValueError('Name the company and the code rules only')
    if type(d.get('require_code', False)) is not bool or type(d.get('auto_codes', False)) is not bool:
        raise ValueError('"Code required" and "number new accounts" are yes or no')
    series = d.get('code_series') or {}
    if not isinstance(series, dict) or len(series) > 30:
        raise ValueError('Give a series for up to 30 account types')
    for atype, spec in series.items():
        if atype not in ACCOUNT_TYPES:
            raise ValueError(f'"{atype}" is not an account type')
        if not isinstance(spec, dict) or set(spec) - SERIES_KEYS or not {'start', 'width'} <= set(spec):
            raise ValueError('A series has a prefix (optional), a first number and a width')
        if type(spec['start']) is not int or not 0 <= spec['start'] <= 999_999 or type(spec['width']) is not int or not 1 <= spec['width'] <= 8:
            raise ValueError('A series starts at a whole number up to 999999 and is 1 to 8 digits wide')
        if not PREFIX.fullmatch(str(spec.get('prefix', ''))):
            raise ValueError('A prefix is up to 10 letters, digits or dashes')
    if d.get('auto_codes') and not series:
        raise ValueError('To number new accounts automatically, give at least one series')
    return {'auto_codes': d.get('auto_codes', False), 'require_code': d.get('require_code', False), 'code_series': series}


def code_ok(code) -> bool:
    return isinstance(code, str) and bool(DISPLAY_CODE.fullmatch(code.strip()))


def taken_codes(rows: dict) -> set[str]:
    out = set()
    for r in rows.values():
        out.add(r['code'].casefold())
        if r['display_code']:
            out.add(r['display_code'].casefold())
    return out


def next_code(rows: dict, series: dict | None, taken: set[str] | None = None) -> str | None:
    """The next free number in a series: one more than the highest number already used with that prefix and width."""
    if not series:
        return None
    prefix, width = str(series.get('prefix', '')), int(series['width'])
    taken = set(taken if taken is not None else taken_codes(rows))
    pat = re.compile(re.escape(prefix.casefold()) + r'(\d+)')
    used = [int(m.group(1)) for c in taken if (m := pat.fullmatch(c))]
    n = max([int(series['start']) - 1, *used]) + 1
    while f'{prefix}{n:0{width}d}'.casefold() in taken:
        n += 1
    return f'{prefix}{n:0{width}d}'


def set_codes_payloads(db: Session, entity_id: int, scope: str, only_ids: list | None = None) -> list[dict]:
    """One ``finance_update_account`` payload per account that should get a series code. ``scope`` is "missing" (accounts with no
    display code) or "all" (also replaces existing display codes)."""
    from .chart_of_accounts import chart_rows
    if scope not in ('missing', 'all'):
        raise ValueError('Choose "missing" or "all"')
    rows = chart_rows(db, entity_id)
    series = current_settings(db, entity_id)['code_series']
    if not series:
        raise ValueError('Set up a code series first')
    taken = taken_codes(rows)
    out = []
    for r in sorted(rows.values(), key=lambda x: x['code']):
        if only_ids is not None and r['id'] not in only_ids:
            continue
        spec = series.get(r['account_type'])
        if not spec or r['is_group'] or r['locked'] or (scope == 'missing' and r['display_code']):
            continue
        if r['display_code']:
            taken.discard(r['display_code'].casefold())
        code = next_code(rows, spec, taken)
        taken.add(code.casefold())
        out.append({'entity_id': entity_id, 'account_id': r['id'], 'display_code': code, 'why': 'Number the account from the code series'})
    return out
