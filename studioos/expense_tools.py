"""Plan step 22: split one bill across projects, copy an earlier expense, and draft many expenses in one go.
Each result is an ordinary expense for the ticket: the same checks and posting as a single expense. Nothing posts until approved."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import FinanceExpense
from .expense_entry import EXPENSE_FIELDS

MAX_BULK = 50
MAX_SPLIT = 20
SPLIT_REFUSED = {'lines', 'tax_mode', 'place_of_supply', 'receipt_id', 'receipt_ids', 'receipt_intake_id', 'project_id', 'amount_paise', 'request_key', 'site_expense'}


def _key(base: str, i: int) -> str:
    base = re.sub(r'[^A-Za-z0-9_.:-]', '', str(base or ''))[:80]
    if len(base) < 8:
        raise ValueError('Give a batch reference of at least 8 letters or numbers, so a repeat of this request is recognised.')
    return f'{base}-{i + 1}'


def split_payloads(common: dict, shares: list[dict], batch_key: str) -> list[dict]:
    """One expense per project, the amounts adding up to the bill to the paisa. GST is not split here: record a GST bill whole."""
    if not isinstance(shares, list) or not 2 <= len(shares) <= MAX_SPLIT:
        raise ValueError(f'Split across 2 to {MAX_SPLIT} projects.')
    bad = SPLIT_REFUSED & set(common)
    if bad:
        raise ValueError('A split takes the bill details only (no ' + ', '.join(sorted(bad)) + '). Each share names its own project and amount.')
    total = common.get('total_paise')
    if type(total) is not int or total <= 0:
        raise ValueError('Give the bill total in paise.')
    body = {k: v for k, v in common.items() if k != 'total_paise'}
    seen, out, running = set(), [], 0
    for i, s in enumerate(shares):
        pid, amt = s.get('project_id'), s.get('amount_paise')
        if type(pid) is not int or type(amt) is not int or amt <= 0:
            raise ValueError('Each share needs a project and a positive amount in paise.')
        if pid in seen:
            raise ValueError('A project appears twice in the split. Combine its shares.')
        seen.add(pid); running += amt
        out.append({**body, 'project_id': pid, 'amount_paise': amt, 'request_key': _key(batch_key, i)})
    if running != total:
        raise ValueError(f'The shares add up to {running} paise but the bill is {total} paise.')
    return out


def clone_payload(db: Session, expense_id: int, *, date: str, request_key: str) -> dict:
    """The details of an earlier expense, for a new one on another date. Itemised GST expenses are not copied."""
    e = db.get(FinanceExpense, expense_id)
    if e is None:
        raise ValueError('Expense not found.')
    if (e.tax_mode or 'none') != 'none':
        raise ValueError('An expense with GST lines cannot be copied yet. Record it again from the form.')
    data = {'date': date, 'paid_through_id': e.paid_through_id, 'expense_account_id': e.expense_account_id, 'amount_paise': e.amount_paise,
            'project_id': e.project_id, 'note': e.note or '', 'category_id': e.category_id, 'customer_id': e.customer_id,
            'billable': bool(e.billable), 'markup_bps': e.markup_bps or 0, 'reference_number': '', 'request_key': request_key}
    if e.vendor_id:
        data['vendor_id'] = e.vendor_id
    else:
        data['no_vendor'] = True
        if e.no_vendor_name:
            data['no_vendor_name'] = e.no_vendor_name
    return {k: v for k, v in data.items() if v is not None and k in EXPENSE_FIELDS}


def bulk_payloads(expenses: list[dict], batch_key: str) -> list[dict]:
    """Up to 50 expenses to draft on one ticket. Each is checked as if entered alone; one refusal cancels the batch."""
    if not isinstance(expenses, list) or not 1 <= len(expenses) <= MAX_BULK:
        raise ValueError(f'Add 1 to {MAX_BULK} expenses at a time.')
    out = []
    for i, d in enumerate(expenses):
        if not isinstance(d, dict) or 'request_key' in d:
            raise ValueError(f'Row {i + 1}: leave out the request reference; it is made from the batch reference.')
        out.append({**d, 'request_key': _key(batch_key, i)})
    return out
