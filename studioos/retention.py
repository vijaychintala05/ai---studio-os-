"""Retention money: an agreed part of a client invoice or a contractor's bill that is not due until a later day.

The whole amount is still billed, posted and owed. Only when it counts as due changes: until the retention date it is left out
of "overdue" and out of reminders. The terms are part of the details a person approved for that invoice or bill, so they are
read from that approved ticket item; reversing the document removes them with it.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ageing import ageing_bucket, days_overdue, due_day
from .db import ApprovalTicketItem
from .validators import day_or_none

FIELDS = ('retention_paise', 'retention_due_date')


def check(data: dict, total_paise: int, due_date: str) -> None:
    """Both or neither: an amount less than the document, and a day on or after its due date."""
    paise, until = data.get('retention_paise'), data.get('retention_due_date')
    if not paise and not until:
        return
    if type(paise) is not int or not 0 < paise < total_paise:
        raise ValueError('Retention must be more than zero and less than the whole amount.')
    if not day_or_none(until) or str(until) < due_date:
        raise ValueError('Choose the day the retention is due: on or after the due date.')


def terms(db: Session, item_type: str, records) -> dict[int, tuple[int, str]]:
    """{record id: (retention in paise, the day it is due)} for the invoices or bills that hold some back."""
    records = list(records)
    tickets = sorted({r.ticket_id for r in records})
    found: dict[tuple[int, str], tuple[int, str]] = {}
    for start in range(0, len(tickets), 900):
        for item in db.scalars(select(ApprovalTicketItem).where(
                ApprovalTicketItem.ticket_id.in_(tickets[start:start + 900]), ApprovalTicketItem.item_type == item_type,
                ApprovalTicketItem.status.in_(('approved', 'committed')))):
            data = item.after_data or {}
            if data.get('retention_paise'):
                found[item.ticket_id, str(data.get('invoice_number') or '').strip()] = (
                    int(data['retention_paise']), str(data.get('retention_due_date') or ''))
    return {r.id: found[r.ticket_id, r.invoice_number] for r in records if (r.ticket_id, r.invoice_number) in found}


def held(owed_paise: int, term: tuple[int, str] | None, today: str) -> int:
    """How much of what is owed is still held back on this day."""
    return min(owed_paise, term[0]) if term and today <= term[1] else 0


def position(owed_paise: int, term: tuple[int, str] | None, due_date: str | None, today: str) -> dict:
    """What an invoice or bill asks for today: how much, by which day, and what is still held back until when.

    A part payment pays the ordinary part first, so once that is settled the day to go by is the retention's own."""
    owed_paise = max(0, int(owed_paise or 0))
    kept = held(owed_paise, term, today)
    only_retention = bool(term) and owed_paise <= term[0]
    return {'due_paise': owed_paise - kept, 'held_paise': kept, 'held_until': term[1] if term and kept else '',
            'due_date': term[1] if term and only_retention and owed_paise else (due_date or '')}


def invoice_position(db: Session, inv, owed_paise: int, today: str) -> dict:
    return position(owed_paise, terms(db, 'sales_invoice', [inv]).get(inv.id), inv.due_date, today)


def ageing_parts(owed_paise: int, term: tuple[int, str] | None, today: date, normal_due: date | None) -> dict[str, int]:
    """Age the ordinary and retained balances by their respective approved dates.

    A partial settlement reduces the ordinary balance first, matching held().
    Once retention matures it ages from its own date, not the original due date.
    """
    retained = min(owed_paise, term[0]) if term else 0
    parts: dict[str, int] = {}
    ordinary_key = ageing_bucket(days_overdue(today, normal_due))
    if owed_paise > retained:
        parts[ordinary_key] = owed_paise - retained
    if retained:
        key = ageing_bucket(days_overdue(today, due_day(term[1], normal_due)))
        parts[key] = parts.get(key, 0) + retained
    return parts
