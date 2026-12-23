"""Putting approved staff hours on a client invoice, like Zoho's "bill the hours".

Which entries an invoice billed is part of the details a person approved for it (time_entry_ids), so it is read from the
approved ticket item. A reversed invoice frees its hours again. StudioOS holds staff COST rates only, so the client's rate is
typed on the invoice; costs are never shown here.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ApprovalTicketItem, FinanceReversal, SalesInvoice, Task, User
from .time_models import TimeEntry


def billed_ids(db: Session, project_id: int) -> set[int]:
    """Time entries on a live (not reversed) invoice of this project."""
    live = db.scalars(select(SalesInvoice).where(
        SalesInvoice.project_id == project_id, SalesInvoice.journal_id.is_not(None),
        SalesInvoice.journal_id.not_in(select(FinanceReversal.original_journal_id)))).all()
    wanted = {(i.ticket_id, i.invoice_number) for i in live}
    tickets, out = sorted({i.ticket_id for i in live}), set()
    for start in range(0, len(tickets), 900):
        for item in db.scalars(select(ApprovalTicketItem).where(
                ApprovalTicketItem.ticket_id.in_(tickets[start:start + 900]), ApprovalTicketItem.item_type == 'sales_invoice',
                ApprovalTicketItem.status.in_(('approved', 'committed')))):
            data = item.after_data or {}
            if (item.ticket_id, str(data.get('invoice_number') or '').strip()) in wanted:
                out.update(data.get('time_entry_ids') or [])
    return out


def _approved(db: Session, project_id: int):
    return db.scalars(select(TimeEntry).join(Task, Task.id == TimeEntry.task_id).where(
        Task.project_id == project_id, TimeEntry.status == 'approved').order_by(TimeEntry.work_date, TimeEntry.id)).all()


def unbilled(db: Session, project_id: int) -> list[dict]:
    """Approved hours not yet billed, one row for each person."""
    done = billed_ids(db, project_id)
    people = defaultdict(list)
    for entry in _approved(db, project_id):
        if entry.id not in done:
            people[entry.user_id].append(entry)
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(people or [-1])))}
    return [{'user_id': uid, 'name': names.get(uid, ''), 'hours': round(sum(e.minutes for e in rows) / 60, 3),
             'from': rows[0].work_date, 'to': rows[-1].work_date, 'entry_ids': [e.id for e in rows]}
            for uid, rows in sorted(people.items(), key=lambda x: names.get(x[0], ''))]


def check(db: Session, project_id: int | None, ids) -> None:
    """Every chosen entry must be approved time of this project that no live invoice has billed."""
    if not ids:
        return
    if not isinstance(ids, list) or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Choose the hours to put on this invoice.')
    if project_id is None:
        raise ValueError('Hours can be billed only on a project invoice.')
    if set(ids) - {e.id for e in _approved(db, project_id)}:
        raise ValueError('Only approved time on this project can be billed.')
    if set(ids) & billed_ids(db, project_id):
        raise ValueError('Some of these hours are already billed on another invoice.')
