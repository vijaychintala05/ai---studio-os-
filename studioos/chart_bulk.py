"""Bulk changes, export and import of the chart of accounts (plan 5.I and 5.J).

* **Bulk:** one ticket with up to 200 ``finance_update_account`` items. Every item is checked first; if any account is refused
  (a locked account, an account with a balance, ...) nothing is drafted and the screen says which and why.
* **Export:** a CSV any spreadsheet can open. Cells go through ``csv_safe`` so typed text cannot run as a formula. Balances only for
  people who may see amounts.
* **Import:** a CSV of at most 500 rows and 1 MB turns into **one ticket** of new accounts (and updates). Import never makes a
  balance or a journal. A parent must already exist: import the parents first, then the children.
"""
from __future__ import annotations

import csv
import io
import re

from sqlalchemy.orm import Session

from .chart_of_accounts import CHART_TYPES, chart_report, chart_rows, validate
from .chart_rules import ACCOUNT_TYPES, name_key
from .csv_safe import spreadsheet_cell

MAX_BULK = 200
MAX_IMPORT_ROWS = 500
MAX_IMPORT_BYTES = 1_000_000
BULK_ACTIONS = ('inactive', 'active', 'parent', 'type', 'set_codes')
EXPORT_VIEWS = ('all', 'current')
EXPORT_COLUMNS = ['System code', 'Code', 'Name', 'Type', 'Nature', 'Parent code', 'Description', 'Other names', 'Active', 'Locked', 'Balance']
IMPORT_FIELDS = {'name': 'Name', 'type': 'Type', 'parent': 'Parent', 'code': 'Code', 'description': 'Description', 'other_names': 'Other names'}


# ------------------------------------------------------------------ bulk

def bulk_payloads(entity_id: int, account_ids: list, action: str, value=None, db: Session | None = None) -> list[dict]:
    if action == 'set_codes':
        from .chart_codes import set_codes_payloads
        out = set_codes_payloads(db, entity_id, value or 'missing', account_ids or None)
        if not out:
            raise ValueError('No account needs a code')
        if len(out) > MAX_BULK:
            raise ValueError(f'That is {len(out)} accounts; set codes for at most {MAX_BULK} at a time')
        return out
    if action not in BULK_ACTIONS:
        raise ValueError('Choose what to change: ' + ', '.join(BULK_ACTIONS))
    if not isinstance(account_ids, list) or not account_ids or len(set(account_ids)) != len(account_ids) or any(type(i) is not int for i in account_ids):
        raise ValueError('Choose the accounts to change')
    if len(account_ids) > MAX_BULK:
        raise ValueError(f'Change at most {MAX_BULK} accounts at a time')
    out = []
    for aid in account_ids:
        p = {'entity_id': entity_id, 'account_id': aid, 'why': f'Bulk change: {action}'}
        if action == 'inactive':
            p['is_active'] = False
        elif action == 'active':
            p['is_active'] = True
        elif action == 'parent':
            p['parent_id'] = value
        elif action == 'type':
            p['account_type'] = value
        out.append(p)
    return out


def bulk_preview(db: Session, entity_id: int, account_ids: list, action: str, value=None, actor=None) -> dict:
    rows = chart_rows(db, entity_id)
    results = []
    for p in bulk_payloads(entity_id, account_ids, action, value, db):
        row = rows.get(p['account_id'])
        try:
            validate(db, 'finance_update_account', p, None, actor=actor)
            results.append({'account_id': p['account_id'], 'name': row['name'] if row else '?', 'ok': True, 'reason': ''})
        except ValueError as ex:
            results.append({'account_id': p['account_id'], 'name': row['name'] if row else '?', 'ok': False, 'reason': str(ex)})
    bad = sum(1 for r in results if not r['ok'])
    return {'action': action, 'accounts': results, 'can_change': len(results) - bad, 'cannot_change': bad}


# ------------------------------------------------------------------ export

def export_csv(db: Session, entity_id: int, view: str = 'all', amounts: bool = True) -> str:
    if view not in EXPORT_VIEWS:
        raise ValueError('The view is "all" or "current"')
    rows = chart_rows(db, entity_id)
    report = {a['id']: a for a in chart_report(db, entity_id)['accounts']} if amounts else {}
    from .money_format import inr
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(EXPORT_COLUMNS if amounts else EXPORT_COLUMNS[:-1])
    for r in sorted(rows.values(), key=lambda x: (x['code'])):
        if view == 'current' and not r['active']:
            continue
        parent = rows.get(r['parent'])
        cells = [r['code'], r['display_code'], r['name'], ACCOUNT_TYPES.get(r['account_type'], ('', '', r['account_type']))[2], r['nature'],
                 (parent['display_code'] or parent['code']) if parent else '', r['description'], '; '.join(r['aliases']),
                 'Yes' if r['active'] else 'No', 'Yes' if r['locked'] else 'No']
        if amounts:
            rep = report.get(r['id'])
            cells.append(f'{inr(rep["balance_paise"], always_decimals=True)} {rep["side"]}'.strip() if rep and rep['balance_paise'] else '')
        w.writerow([spreadsheet_cell(c) for c in cells])
    return out.getvalue()


# ------------------------------------------------------------------ import

def _read(csv_text: str) -> tuple[list[str], list[list[str]]]:
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ValueError('The file is empty')
    if len(csv_text.encode('utf-8')) > MAX_IMPORT_BYTES:
        raise ValueError('The file is larger than 1 MB')
    sample = csv_text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(csv_text), dialect) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise ValueError('The file needs a header row and at least one account')
    if len(rows) - 1 > MAX_IMPORT_ROWS:
        raise ValueError(f'The file has {len(rows) - 1} accounts; import at most {MAX_IMPORT_ROWS} at a time')
    return [h.strip() for h in rows[0]], rows[1:]


def suggest_columns(headers: list[str]) -> dict:
    guess = {}
    keys = {name_key(h): h for h in headers}
    for field, label in IMPORT_FIELDS.items():
        for cand in (label, field, {'name': 'Account name', 'type': 'Account type', 'parent': 'Parent code', 'code': 'System code'}.get(field, '')):
            if cand and name_key(cand) in keys:
                guess[field] = keys[name_key(cand)]
                break
    return guess


def import_preview(db: Session, entity_id: int, csv_text: str, columns: dict | None = None, actor=None) -> dict:
    headers, data = _read(csv_text)
    mapping = columns if columns is not None else suggest_columns(headers)
    if 'name' not in mapping or mapping['name'] not in headers or set(mapping) - IMPORT_FIELDS.keys() \
            or not all(v in headers for v in mapping.values()) or len(set(mapping.values())) != len(mapping):
        raise ValueError('Choose which column holds the account name, and a different column for each other field')
    idx = {f: headers.index(c) for f, c in mapping.items()}
    rows = chart_rows(db, entity_id)
    by_code = {}
    for r in rows.values():
        for c in (r['code'], r['display_code']):
            if c:
                by_code[c.casefold()] = r
    by_name = {name_key(r['name']): r for r in rows.values()}
    type_keys = {name_key(v[2]): k for k, v in ACCOUNT_TYPES.items()} | {k: k for k in ACCOUNT_TYPES}
    out, seen = [], set()
    for n, row in enumerate(data, start=2):
        def cell(f):
            i = idx.get(f)
            return row[i].strip() if i is not None and i < len(row) else ''
        name = ' '.join(cell('name').split())
        entry = {'row': n, 'name': name, 'status': 'new', 'reason': '', 'payload': None}
        out.append(entry)
        if not name:
            entry.update(status='error', reason='The name is empty')
            continue
        if name_key(name) in seen:
            entry.update(status='error', reason='The same name appears twice in the file')
            continue
        seen.add(name_key(name))
        existing = by_code.get(cell('code').casefold()) if cell('code') else by_name.get(name_key(name))
        if existing is not None:
            entry.update(status='same name', reason=f'"{existing["name"]}" already exists; it is left as it is')
            continue
        atype = type_keys.get(name_key(cell('type'))) if cell('type') else None
        if cell('type') and not atype:
            entry.update(status='error', reason=f'Unknown account type "{cell("type")}"')
            continue
        parent = by_code.get(cell('parent').casefold()) or by_name.get(name_key(cell('parent'))) if cell('parent') else None
        if cell('parent') and parent is None:
            entry.update(status='error', reason=f'The parent "{cell("parent")}" is not in the chart yet. Import the parents first.')
            continue
        payload = {'entity_id': entity_id, 'name': name, 'why': 'Imported from a file'}
        if atype:
            payload['account_type'] = atype
        if parent:
            payload['parent_id'] = parent['id']
        if cell('code'):
            payload['code'] = cell('code')
        if cell('description'):
            payload['description'] = cell('description')[:300]
        if cell('other_names'):
            payload['aliases'] = [x.strip() for x in re.split(r'[;|]', cell('other_names')) if x.strip()][:30]
        try:
            validate(db, 'finance_open_account', payload, None, actor=actor)
            entry['payload'] = payload
        except ValueError as ex:
            entry.update(status='error', reason=str(ex))
    counts = {k: sum(1 for e in out if e['status'] == k) for k in ('new', 'same name', 'error')}
    return {'columns': mapping, 'headers': headers, 'rows': [{k: v for k, v in e.items() if k != 'payload'} for e in out],
            'counts': counts, 'payloads': [e['payload'] for e in out if e['payload']]}


# ------------------------------------------------------------------ opening balances from a file

def opening_csv(db: Session, entity_id: int, csv_text: str) -> dict:
    """Fill the opening-balance grid from a CSV with an account (name or code) and either Debit and Credit columns or one signed
    Balance column, in rupees. Nothing is drafted: the grid is filled and a person reviews it."""
    from decimal import Decimal, InvalidOperation
    headers, data = _read(csv_text)
    keys = {name_key(h): i for i, h in enumerate(headers)}
    acc_i = next((keys[k] for k in ('account', 'account name', 'name', 'code', 'system code') if k in keys), None)
    dr_i, cr_i, bal_i = keys.get('debit'), keys.get('credit'), keys.get('balance') if 'balance' in keys else keys.get('amount')
    if acc_i is None or (dr_i is None and cr_i is None and bal_i is None):
        raise ValueError('The file needs an Account column and either Debit and Credit columns or one Balance column')
    rows = chart_rows(db, entity_id)
    by = {}
    for r in rows.values():
        for k in (r['code'], r['display_code'], r['name']):
            if k:
                by.setdefault(name_key(k), r)

    def paise(text):
        text = (text or '').replace(',', '').replace('₹', '').strip()
        if not text:
            return 0
        neg = text.startswith('(') and text.endswith(')')
        try:
            val = Decimal(text.strip('()'))
        except InvalidOperation:
            raise ValueError(f'"{text}" is not an amount')
        if val != val.quantize(Decimal('0.01')):
            raise ValueError(f'"{text}" has more than two decimals')
        return -int(val * 100) if neg else int(val * 100)

    balances, problems = [], []
    for n, row in enumerate(data, start=2):
        cell = lambda i: row[i].strip() if i is not None and i < len(row) else ''
        acc = by.get(name_key(cell(acc_i)))
        try:
            signed = paise(cell(bal_i)) if bal_i is not None else paise(cell(dr_i)) - paise(cell(cr_i))
        except ValueError as ex:
            problems.append(f'Row {n}: {ex}')
            continue
        if signed == 0:
            continue
        if acc is None:
            problems.append(f'Row {n}: no account called "{cell(acc_i)}"')
            continue
        balances.append({'account_id': acc['id'], 'signed_paise': signed})
    ids = [b['account_id'] for b in balances]
    if len(ids) != len(set(ids)):
        problems.append('An account appears more than once')
    return {'balances': balances, 'problems': problems, 'count': len(balances)}
