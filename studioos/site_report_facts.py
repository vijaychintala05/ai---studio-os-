"""What the daily site reports say, read in one place so every screen shows the same workers, work and plans.

Nothing here writes, and every caller passes only projects the person may already see. A deleted or corrected report is left out."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from .chart_of_accounts import local_date
from .db import Party, SiteReport
from .sitework_models import SiteReportDetail, SiteReportLine, SiteReportWorker

PLAN_KEPT_DAYS = 14          # a planned line nobody answered stops being asked about after this


def report_day(report) -> str:
    return report.report_date or local_date(report.created_at).isoformat()


def open_plan_lines(db, project_id, *, before=None, ignore_report=None) -> list:
    """Planned lines no later report has answered yet, oldest first. `before`: only plans written before that date."""
    live = select(SiteReport.id).where(SiteReport.project_id == project_id, SiteReport.deleted_at.is_(None))
    if ignore_report is not None:
        live = live.where(SiteReport.id != ignore_report)
    answered = select(SiteReportLine.plan_line_id).where(SiteReportLine.report_id.in_(live), SiteReportLine.kind == 'today',
                                                         SiteReportLine.plan_line_id.is_not(None))
    q = select(SiteReportLine).join(SiteReport, SiteReport.id == SiteReportLine.report_id).where(
        SiteReportLine.report_id.in_(live), SiteReportLine.kind == 'tomorrow', SiteReportLine.id.not_in(answered))
    if before is not None:
        q = q.where(SiteReport.report_date < before.isoformat(), SiteReport.report_date >= (before - dt.timedelta(days=PLAN_KEPT_DAYS)).isoformat())
    return list(db.scalars(q.order_by(SiteReport.report_date, SiteReportLine.report_id, SiteReportLine.position)))


def line_out(line) -> dict:
    return {k: getattr(line, k) for k in ('id', 'text', 'trade', 'room_id', 'place', 'task_id', 'needs_task', 'workers_needed', 'materials_needed',
                                          'plan_line_id', 'outcome', 'reason')}


def open_plan(db, project_id, today) -> list[dict]:
    """The planned lines a new report asks about, each with the day it was planned on and for."""
    lines = open_plan_lines(db, project_id, before=today + dt.timedelta(days=1))
    ids = {x.report_id for x in lines} or {-1}
    made = dict(db.execute(select(SiteReport.id, SiteReport.report_date).where(SiteReport.id.in_(ids))).all())
    due = dict(db.execute(select(SiteReportDetail.report_id, SiteReportDetail.plan_date).where(SiteReportDetail.report_id.in_(ids))).all())
    return [{**line_out(x), 'report_id': x.report_id, 'planned_on': made[x.report_id], 'plan_date': due.get(x.report_id)} for x in lines]


def facts(db, reports) -> dict:
    """{report id: its separate parts} for these reports. A report saved as a plain note has none."""
    ids = {r.id for r in reports} or {-1}
    details = db.scalars(select(SiteReportDetail).where(SiteReportDetail.report_id.in_(ids))).all()
    workers = db.scalars(select(SiteReportWorker).where(SiteReportWorker.report_id.in_(ids)).order_by(SiteReportWorker.id)).all()
    lines = db.scalars(select(SiteReportLine).where(SiteReportLine.report_id.in_(ids)).order_by(SiteReportLine.position, SiteReportLine.id)).all()
    names = dict(db.execute(select(Party.id, Party.name).where(Party.id.in_({w.contractor_id for w in workers if w.contractor_id} or {-1}))).all())
    out = {d.report_id: {'people': d.people, 'work_done': d.work_done, 'tomorrow': d.tomorrow, 'materials': d.materials, 'problems': d.problems, 'plan_date': d.plan_date, 'no_work_reason': d.no_work_reason or '',
                         'replaces_id': d.replaces_id, 'created_by': d.created_by, 'workers': [], 'work': [], 'plan': []} for d in details}
    for w in workers:
        out[w.report_id]['workers'].append({'trade': w.trade, 'contractor_id': w.contractor_id, 'contractor': names.get(w.contractor_id, ''), 'count': w.count})
    for x in lines:
        out[x.report_id]['work' if x.kind == 'today' else 'plan'].append(line_out(x))
    return out


def earlier_versions(db, report_ids) -> dict:
    """{report id: ids of the reports it corrected, newest first}, so photos of a corrected report stay with it."""
    out = {}
    for rid in report_ids:
        chain, at = [], rid
        while (d := db.get(SiteReportDetail, at)) is not None and d.replaces_id is not None and d.replaces_id not in chain:
            at = d.replaces_id
            chain.append(at)
        out[rid] = chain
    return out


def next_working_day(db, day) -> dt.date:
    """The first day after `day` that is neither a weekly off nor a firm-wide holiday."""
    from .people_rules import working_days
    for n in range(1, 15):
        at = day + dt.timedelta(days=n)
        if working_days(db, at, at) > 0:
            return at
    return day + dt.timedelta(days=1)
