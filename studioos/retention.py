"""Retention money: an agreed part of a client invoice or a contractor's bill that is not due until a later day.

The whole amount is still billed, posted and owed. Only when it counts as due changes: until the retention date it is left out
of "overdue" and out of reminders. The terms are part of the details a person approved for that invoice or bill, so they are
read from that approved ticket item; reversing the document removes them with it.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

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
