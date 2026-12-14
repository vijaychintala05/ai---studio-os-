"""Saved, shared and scheduled reports (plan 15.3). Saving is a preference. Sharing is limited to money roles. A schedule
sends an in-app notice with a link only: never figures, and only to people in AMOUNT_ROLES."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import FinanceReportSchedule, FinanceSavedReport, User
from .report_engine import ALL_KINDS
from .roles import AMOUNT_ROLES, BROAD_SCOPE_ROLES

CADENCES = ('daily', 'weekly', 'monthly')
MAX_PER_PERSON = 50
ALLOWED_PARAMS = {'entity_id', 'preset', 'date_from', 'date_to', 'project_id', 'compare', 'account_id', 'tag', 'party_id', 'columns', 'compare_projects'}


def clean_params(params: dict) -> dict:
    if not isinstance(params, dict) or set(params) - ALLOWED_PARAMS:
        raise ValueError('A saved report keeps only a company, period, project, compare count and account.')
    for k, v in params.items():
        if v is not None and not isinstance(v, (int, str)):
            raise ValueError('Report settings must be numbers or text.')
    return dict(params)


def save(db: Session, user: User, *, name: str, kind: str, params: dict, shared_roles: list | None = None) -> FinanceSavedReport:
    name = (name or '').strip()
    if not 2 <= len(name) <= 120:
        raise ValueError('Name the report (2 to 120 characters).')
    if kind not in ALL_KINDS:
        raise ValueError('Unknown report.')
    shared = sorted(set(shared_roles or []))
    if shared:
        if user.role not in BROAD_SCOPE_ROLES:
            raise ValueError('Only an owner or manager may share a report with a role.')
        if set(shared) - set(AMOUNT_ROLES):
            raise ValueError('A report can be shared only with roles that already see amounts.')
    if db.scalar(select(FinanceSavedReport.id).where(FinanceSavedReport.owner_id == user.id, FinanceSavedReport.retired.is_(False)).offset(MAX_PER_PERSON - 1).limit(1)):
        raise ValueError(f'You can keep up to {MAX_PER_PERSON} saved reports. Remove one first.')
    row = FinanceSavedReport(owner_id=user.id, name=name, kind=kind, params=clean_params(params), shared_roles=shared)
    db.add(row); db.flush()
    return row


def visible(db: Session, user: User) -> list[FinanceSavedReport]:
    rows = db.scalars(select(FinanceSavedReport).where(FinanceSavedReport.retired.is_(False)).order_by(FinanceSavedReport.id))
    return [r for r in rows if r.owner_id == user.id or user.role in (r.shared_roles or [])]


def retire(db: Session, user: User, report_id: int) -> None:
    r = db.get(FinanceSavedReport, report_id)
    if r is None or r.owner_id != user.id:
        raise ValueError('Saved report not found.')
    r.retired = True
    for s in db.scalars(select(FinanceReportSchedule).where(FinanceReportSchedule.saved_report_id == r.id)):
        s.active = False


def schedule(db: Session, user: User, *, report_id: int, cadence: str, recipient_ids: list) -> FinanceReportSchedule:
    r = db.get(FinanceSavedReport, report_id)
    if r is None or r.owner_id != user.id or r.retired:
        raise ValueError('Saved report not found.')
    if cadence not in CADENCES:
        raise ValueError('Choose daily, weekly or monthly.')
    ids = sorted(set(recipient_ids or []))
    if not 1 <= len(ids) <= 20 or any(type(i) is not int for i in ids):
        raise ValueError('Choose 1 to 20 people.')
    for i in ids:
        u = db.get(User, i)
        if u is None or not u.active or u.role not in AMOUNT_ROLES:
            raise ValueError('A report can be sent only to active people whose role already sees amounts.')
    row = FinanceReportSchedule(saved_report_id=r.id, cadence=cadence, recipient_ids=ids)
    db.add(row); db.flush()
    return row


def _due(s: FinanceReportSchedule, today: date) -> bool:
    if not s.last_sent_on:
        return True
    last = date.fromisoformat(s.last_sent_on)
    return today >= last + timedelta(days={'daily': 1, 'weekly': 7, 'monthly': 28}[s.cadence]) and (
        s.cadence != 'monthly' or today.month != last.month)


def run_due(db: Session, today: date) -> int:
    """Sends one notice per recipient for every schedule that is due. Returns the number of notices queued."""
    from . import notifications
    made = 0
    for s in db.scalars(select(FinanceReportSchedule).where(FinanceReportSchedule.active.is_(True))):
        r = db.get(FinanceSavedReport, s.saved_report_id)
        if r is None or r.retired or not _due(s, today):
            continue
        ids = [i for i in s.recipient_ids if (u := db.get(User, i)) and u.active and u.role in AMOUNT_ROLES]
        made += len(notifications.send(db, ids, kind='report', urgency='normal', title=f'Your report is ready: {r.name}',
                                       body='Sign in to Books to open it. Figures are not sent by email or notice.',
                                       link=f'/#books/reports?saved={r.id}'))
        s.last_sent_on = today.isoformat()
    return made
