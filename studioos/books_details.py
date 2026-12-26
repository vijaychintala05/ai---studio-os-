"""The facts behind a Books notice, record by record, so a person or an AI assistant reading the email can tell which
invoice, bill, payment, reversal or draft it is about, for whom, due when, and how much is still owed.

Used by notice_details (and through it email_notices). Every Books notice goes only to roles that may see amounts
(roles.AMOUNT_ROLES), and this module checks that again: anyone else gets no records at all, so an amount can never
reach a site engineer or a viewer by email.

The records are looked up when the email is written, so a bill paid since the notice was raised drops out of the list.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_of_accounts import local_date as _firm_date   # stored UTC times read as the firm's day
from .db import (AccountingEntity, ApprovalTicket, ApprovalTicketItem, FinanceReversal, GLJournal, Party, Project,
                 SalesInvoice, SalesReceipt, User)
from .money_format import inr
from .pdf_templates import pretty_date
from .roles import AMOUNT_ROLES

DUE_SOON_DAYS = 3
DEFAULT_PAYMENT_TERMS_DAYS = 30   # a new client or supplier with no terms given: Net 30, on every form and in chat


def _date(text) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(text or '').strip()[:10])
    except ValueError:
        return None


def due_note(due: dt.date | None, today: dt.date) -> str:
    if due is None:
        return ''
    days = (today - due).days
    if days > 0:
        return f'{days} day{"s" if days != 1 else ""} late'
    if days == 0:
        return 'due today'
    return f'due in {-days} day{"s" if days != -1 else ""}'


def _names(db: Session, model, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {row.id: row.name for row in db.scalars(select(model).where(model.id.in_(ids)))}


def _record(kind: str, ref: str, rid: int, title: str, *, party: str = '', party_role: str = '', project: str = '',
            project_id=None, due: dt.date | None = None, today: dt.date | None = None, amount_paise: int | None = None,
            amount_label: str = '', status: str = '', note: str = '') -> dict:
    return {'type': kind, 'ref': ref, 'id': rid, 'title': title, 'party': party, 'party_role': party_role,
            'project': project, 'project_id': project_id, 'due': due.isoformat() if due else '',
            'due_note': due_note(due, today) if (due and today) else '',
            'amount_paise': amount_paise, 'amount': inr(amount_paise) if isinstance(amount_paise, int) else '',
            'amount_label': amount_label, 'status': status, 'note': note}


# ---------------------------------------------------------------- client invoices

def invoices(db: Session, day: dt.date, today: dt.date, *, late: bool) -> list[dict]:
    """Posted client invoices still owed: past due on `day` (late) or due from `day` to DUE_SOON_DAYS later."""
    from .retention import held, terms
    from .sales_receipts import open_invoice_balances
    horizon = (day + dt.timedelta(days=DUE_SOON_DAYS)).isoformat()
    rows = []
    open_rows = list(open_invoice_balances(db))
    retention = terms(db, 'sales_invoice', [inv for inv, _ in open_rows])
    for inv, owed in open_rows:
        owed -= held(int(owed), retention.get(inv.id), today.isoformat())
        due = (inv.due_date or '').strip()
        if owed <= 0 or not due:
            continue
        if (late and due < day.isoformat()) or (not late and day.isoformat() <= due <= horizon):
            rows.append((inv, int(owed)))
    rows.sort(key=lambda r: (r[0].due_date, r[0].id))
    clients = _names(db, Party, [i.client_id for i, _ in rows])
    projects = _names(db, Project, [i.project_id for i, _ in rows])
    return [_record('invoice', f'Invoice {inv.invoice_number or inv.id}', inv.id,
                    f'Invoice {inv.invoice_number or inv.id} to {clients.get(inv.client_id, "a client")}',
                    party=clients.get(inv.client_id, ''), party_role='client',
                    project=projects.get(inv.project_id, ''), project_id=inv.project_id, due=_date(inv.due_date),
                    today=today, amount_paise=owed, amount_label='still to collect', status='unpaid')
            for inv, owed in rows]


# ---------------------------------------------------------------- supplier bills

def bills(db: Session, day: dt.date, today: dt.date, *, late: bool) -> list[dict]:
    """Posted supplier bills still owed: past due on `day` (late) or due from `day` to DUE_SOON_DAYS later."""
    from .books_routes import bill_rows
    horizon = (day + dt.timedelta(days=DUE_SOON_DAYS)).isoformat()
    rows = []
    for entity in db.scalars(select(AccountingEntity).order_by(AccountingEntity.id)):
        for row in bill_rows(db, day, entity_id=entity.id):
            due = (row.get('due_date') or '').strip()
            owed = row['owed_paise'] - row.get('retention_held_paise', 0)   # retention is not due yet
            if owed <= 0 or not due:
                continue
            if (late and due < day.isoformat()) or (not late and day.isoformat() <= due <= horizon):
                rows.append({**row, 'owed_paise': owed})
    rows.sort(key=lambda r: (r['due_date'], r['id']))
    suppliers = _names(db, Party, [r['supplier_id'] for r in rows])
    projects = _names(db, Project, [r.get('project_id') for r in rows])
    out = []
    for r in rows:
        number = r.get('invoice_number') or r['id']
        out.append(_record('bill', f'Bill {number}', r['id'],
                           f'Bill {number} from {suppliers.get(r["supplier_id"], "a supplier")}',
                           party=suppliers.get(r['supplier_id'], ''), party_role='supplier',
                           project=projects.get(r.get('project_id'), ''), project_id=r.get('project_id'),
                           due=_date(r['due_date']), today=today, amount_paise=int(r['owed_paise']),
                           amount_label='still to pay', status='unpaid'))
    return out


# ---------------------------------------------------------------- payments received

def receipt(db: Session, receipt_id: int, today: dt.date) -> list[dict]:
    rec = db.get(SalesReceipt, receipt_id)
    if rec is None or rec.journal_id is None:
        return []
    inv = db.get(SalesInvoice, rec.invoice_id)
    if inv is None:
        return []
    from .sales_receipts import invoice_outstanding
    client = _names(db, Party, [inv.client_id]).get(inv.client_id, '')
    project = _names(db, Project, [inv.project_id]).get(inv.project_id, '')
    left = invoice_outstanding(db, inv.id)
    number = inv.invoice_number or inv.id
    return [_record('receipt', f'Receipt #{rec.id}', rec.id,
                    f'Payment from {client or "a client"} for invoice {number}', party=client, party_role='client',
                    project=project, project_id=inv.project_id, amount_paise=int(rec.amount_paise),
                    amount_label='received', status='paid in full' if left <= 0 else 'part paid',
                    note=(f'Received on {rec.receipt_date}. ' if rec.receipt_date else '')
                    + ('Invoice fully paid.' if left <= 0 else f'{inr(left)} still owed on invoice {number}.'))]


# ---------------------------------------------------------------- reversals

_STOCK_WORDS = {'GOODS_RECEIPT_GRNI': 'Goods received', 'MATERIAL_CONSUMED': 'Material issued to site',
                'SUPPLIER_INVENTORY_BILL': 'Supplier bill for goods received'}


def _plain(event: str) -> str:
    if event in _STOCK_WORDS:
        return _STOCK_WORDS[event]
    text = (event or '').replace('.', ' ').replace('_', ' ').strip()
    text = text.lower() if text.isupper() else text
    return text[:1].upper() + text[1:] if text else 'Books entry'


def reversal(db: Session, reversal_id: int, today: dt.date) -> list[dict]:
    rev = db.get(FinanceReversal, reversal_id)
    if rev is None:
        return []
    journal = db.get(GLJournal, rev.original_journal_id)
    what = _plain(journal.source_event if journal else '')
    reason = (rev.reason or '').strip()
    return [_record('reversal', f'Entry #{rev.original_journal_id}', rev.id,
                    f'{what} (entry #{rev.original_journal_id}) was reversed', status='reversed',
                    note=f'Reason given: {reason[:300]}' if reason else 'No reason was given.')]


# ---------------------------------------------------------------- drafts waiting for approval

def drafts_waiting(db: Session, today: dt.date) -> list[dict]:
    pending = db.execute(select(ApprovalTicketItem.ticket_id, ApprovalTicketItem.item_type)
                         .where(ApprovalTicketItem.status == 'pending')).all()
    by_ticket: dict[int, list[str]] = {}
    for tid, kind in pending:
        by_ticket.setdefault(tid, []).append((kind or 'item').replace('_', ' '))
    if not by_ticket:
        return []
    tickets = {t.id: t for t in db.scalars(select(ApprovalTicket).where(ApprovalTicket.id.in_(by_ticket)))}
    people = {u.id: (u.display_name or u.username) for u in db.scalars(
        select(User).where(User.id.in_({t.submitter_id for t in tickets.values()})))}
    out = []
    for tid in sorted(by_ticket):
        ticket, kinds = tickets.get(tid), by_ticket[tid]
        if ticket is None:
            continue
        who = people.get(ticket.submitter_id, 'someone')
        since = _firm_date(ticket.created_at).isoformat() if ticket.created_at else ''
        summary = ' '.join((ticket.summary or '').split())[:200]
        names = ', '.join(sorted(set(kinds)))
        out.append(_record('draft', f'Draft #{tid}', tid,
                           summary or f'Draft from {who}', party=who, party_role='sent by',
                           status=f'{len(kinds)} item{"s" if len(kinds) != 1 else ""} waiting ({names})',
                           note=f'Waiting since {since}.' if since else ''))
    return out


# ---------------------------------------------------------------- lookup by notice

def records(db: Session, kind: str, parts: list[str], user: User, today: dt.date) -> list[dict]:
    """The records behind one Books notice, for this person. Nothing for a role that may not see amounts."""
    if user.role not in AMOUNT_ROLES or len(parts) < 2:
        return []
    key = parts[1]
    if kind in ('inv_late', 'inv_soon', 'bill_late', 'bill_soon', 'approve_wait'):
        day = _date(key)
        if day is None:
            return []
        if kind == 'approve_wait':
            return drafts_waiting(db, today)
        finder = invoices if kind.startswith('inv') else bills
        return finder(db, day, today, late=kind.endswith('late'))
    if kind in ('receipt', 'reversal') and key.isdigit():
        return (receipt if kind == 'receipt' else reversal)(db, int(key), today)
    return []


def meta_line(item: dict) -> str:
    bits = []
    if item['party'] and item['type'] != 'draft':
        bits.append(item['party'])
    if item['project']:
        bits.append(item['project'])
    if item['due']:
        bits.append(f'Due {pretty_date(item["due"])}' + (f' ({item["due_note"]})' if item['due_note'] else ''))
    if item['amount']:
        bits.append(f'{item["amount"]} {item["amount_label"]}'.strip())
    if item['status']:
        bits.append(item['status'][:1].upper() + item['status'][1:])
    if not item['title'].startswith(item['ref']):
        bits.append(item['ref'])
    return ' · '.join(bits)


def short_line(item: dict) -> str:
    """The record's name with its amount and how late it is, for the list at the top of an email."""
    extra = [x for x in (item['amount'], item['due_note']) if x]
    return item['title'] + (f' ({", ".join(extra)})' if extra else '')


def text_lines(item: dict) -> list[str]:
    lines = [item['title'] if item['title'].startswith(item['ref']) else f'{item["ref"]}: {item["title"]}']
    if item['party']:
        lines.append(f'  {item["party_role"].capitalize() or "Party"}: {item["party"]}')
    if item['project']:
        lines.append(f'  Project: {item["project"]}')
    if item['due']:
        lines.append(f'  Due: {item["due"]}' + (f' ({item["due_note"]})' if item['due_note'] else ''))
    if item['amount']:
        lines.append(f'  Amount {item["amount_label"]}: {item["amount"]}')
    if item['status']:
        lines.append(f'  Status: {item["status"]}')
    if item['note']:
        lines.append(f'  Note: {item["note"]}')
    return lines


SCHEMA_TYPES = {'invoice': 'Invoice', 'bill': 'Invoice', 'receipt': 'MoneyTransfer', 'reversal': 'Action',
                'draft': 'Action'}


def json_ld(item: dict) -> dict:
    """One record as schema.org data. Amounts are in rupees, as numbers, with the currency."""
    out = {'@type': SCHEMA_TYPES.get(item['type'], 'Thing'), 'identifier': f'studioos-{item["type"]}-{item["id"]}',
           'name': item['title'], 'description': meta_line(item)}
    money = ({'@type': 'MonetaryAmount', 'currency': 'INR', 'value': item['amount_paise'] / 100}
             if isinstance(item['amount_paise'], int) else None)
    if item['type'] in ('invoice', 'bill'):
        out['paymentStatus'] = 'https://schema.org/PaymentDue'
        if item['due']:
            out['paymentDueDate'] = item['due']
        if money:
            out['totalPaymentDue'] = money
        if item['party']:
            out['customer' if item['type'] == 'invoice' else 'provider'] = {'@type': 'Organization', 'name': item['party']}
    elif item['type'] == 'receipt' and money:
        out['amount'] = money
    return out
