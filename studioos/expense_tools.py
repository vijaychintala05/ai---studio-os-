"""Plan step 22: split one bill across projects, copy an earlier expense, and draft many expenses in one go.
Each result is an ordinary expense for the ticket: the same checks and posting as a single expense. Nothing posts until approved."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_of_accounts import local_date
from .db import FinanceExpense
from .expense_entry import EXPENSE_FIELDS
from .validators import typed_day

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


def parse_csv(text: str) -> list[dict]:
    """Rows of {date, amount_paise, note} from a CSV with the columns date, amount and (optionally) note. Amounts are in rupees."""
    import csv
    import io
    from decimal import Decimal, InvalidOperation
    text = (text or '').strip()
    if not text or len(text) > 1_000_000:
        raise ValueError('Paste or upload a CSV of up to 1 MB.')
    reader = csv.DictReader(io.StringIO(text))
    heads = {(h or '').strip().lower() for h in (reader.fieldnames or [])}
    if not {'date', 'amount'} <= heads:
        raise ValueError('The CSV needs the columns date and amount (and optionally note).')
    out = []
    for n, r in enumerate(reader, start=2):
        if r.pop(None, None):
            raise ValueError(f'Line {n} has more columns than the headings. Put an amount or a note that has a comma inside quotes, like "1,250".')
        r = {(k or '').strip().lower(): (v or '').strip() for k, v in r.items()}
        if not any(r.values()):
            continue
        try:
            d = typed_day(r.get('date', ''))
            if d is None:
                raise ValueError
            amt = Decimal(r.get('amount', '').replace(',', '').replace('₹', ''))
        except (ValueError, InvalidOperation):
            raise ValueError(f'Line {n}: write the date like 02/01/2027 (day first) or 2027-01-02, and the amount as a number.')
        if amt <= 0 or amt * 100 != (amt * 100).to_integral_value():
            raise ValueError(f'Line {n}: the amount must be above zero with at most two decimals.')
        out.append({'date': d.isoformat(), 'amount_paise': int(amt * 100), 'note': r.get('note', '')[:400]})
        if len(out) > MAX_BULK:
            raise ValueError(f'Import up to {MAX_BULK} expenses at a time.')
    if not out:
        raise ValueError('The CSV has no expense rows.')
    return out


def inbox_matches(db: Session, entity_id: int, allowed_projects=None, limit: int = 40) -> list[dict]:
    """Expenses with no receipt, each with inbox items (emailed, messaged or uploaded) whose text shows the same amount.
    Only suggestions: nothing is attached until a person does it."""
    from .db import IntakeItem
    rows = list(db.scalars(select(FinanceExpense).where(FinanceExpense.entity_id == entity_id, FinanceExpense.receipt_id.is_(None))
                           .order_by(FinanceExpense.date.desc(), FinanceExpense.id.desc()).limit(200)))
    if allowed_projects is not None:
        rows = [e for e in rows if e.project_id in allowed_projects]
    items = list(db.scalars(select(IntakeItem).where(IntakeItem.status.in_(('new', 'read', 'ticketed')), IntakeItem.text != '')
                            .order_by(IntakeItem.id.desc()).limit(500)))

    def forms(p):
        whole, minor = divmod(p, 100)
        out = {f'{whole}.{minor:02d}', f'{whole:,}.{minor:02d}'}
        if not minor:
            out |= {str(whole), f'{whole:,}'}
        return out
    out = []
    for e in rows:
        want = forms(e.amount_paise)
        hits = [{'intake_id': i.id, 'filename': i.filename, 'source': i.source, 'sender': i.sender, 'received': local_date(i.created_at).isoformat()}
                for i in items if any(re.search(r'(?<![\d.,])' + re.escape(w) + r'(?![\d])', i.text) for w in want)][:3]
        if hits:
            out.append({'expense_id': e.id, 'date': e.date, 'amount_paise': e.amount_paise, 'note': e.note, 'candidates': hits})
        if len(out) >= limit:
            break
    return out
