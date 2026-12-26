"""Home, by role (App Flows map): what each person sees first. Widgets are built from what StudioOS already holds and each person only gets
the widgets their role allows (site engineers get no money widget, only the owner and accounts get Cash and bank). Read-only; a widget
is either a figure (kind 'metric') or a short list (kind 'list') whose rows can open a screen.
Owner: approvals, project health, urgent snags, money waiting for a second approval, cash and bank, today's meetings.
Manager: approvals, projects at risk, overdue tasks, site reports today. Architect: my tasks, tasks this week, snags on my projects.
Site engineer: Today, snags to fix, today's site report. Accounts: payments and costs to approve, vendor balances, cash and bank, unmatched payments."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import assigned_to   # the one "whose task is it" rule
from .chart_of_accounts import local_date as _firm_date   # stored UTC times read as the firm's day
from . import rhythm
from . import rhythm_core
from .work_rules_core import CLOSED_TASK_STATUSES
from .access import task_visible, visible_project_ids
from .books_routes import BOOKS_ROLES, bank_balance_rows, cash_balance_rows, bill_rows, unmatched_payment_totals
from .db import (ApprovalTicket, ApprovalTicketItem, FlexibleRecord, Project, SiteReport, Task, User)
from .deps import get_db
from .security import MONEY_ITEM_TYPES, current_user
from .tickets import RETIRED_TRACKER_KINDS, ticket_outcome, visible_ticket_query

router = APIRouter(prefix='/api/home', tags=['Home'])

from .work_rules_core import SNAG_CLOSED_STATUSES as SNAG_CLOSED   # the one list
WIDGETS = {
    'admin': ('client_activity', 'approvals', 'project_health', 'snags_urgent', 'money_waiting', 'cash_bank', 'meetings_today'),
    'manager': ('client_activity', 'approvals', 'my_requests', 'projects_at_risk', 'tasks_overdue', 'site_today'),
    'architect': ('client_activity', 'my_requests', 'my_tasks', 'tasks_week', 'snags_mine'),
    'site_engineer': ('my_requests', 'my_tasks', 'snags_mine', 'site_report_today'),
    'accounts': ('money_waiting', 'my_requests', 'vendor_balances', 'cash_bank', 'unmatched_payments'),
    'viewer': ('project_health',),
}


def _today():
    from . import universal_engine as u
    return u._today()


def _names(user):
    return {n for n in (user.display_name, user.username) if n}


def metric(key, title, value, detail='', tone='', screen=''):
    return {'key': key, 'title': title, 'kind': 'metric', 'value': value, 'detail': detail, 'tone': tone, 'screen': screen}


def listing(key, title, rows, empty='Nothing.', screen=''):
    tones = [r.get('tone') for r in rows]      # counted over every row, also the ones the short list leaves out
    return {'key': key, 'title': title, 'kind': 'list', 'rows': rows[:6], 'more': max(0, len(rows) - 6), 'empty': empty, 'screen': screen,
            'critical': tones.count('critical'), 'warn': tones.count('warn')}


def project_health_row(health, include_blocker=False):
    status = rhythm_core.LABELS[health['status']]
    name = health['project']
    blocker = health.get('blocking') if include_blocker else None
    detail = f"{blocker['title']} {blocker['reason']}" if blocker else ''
    return {
        'label': f"{name}: {status}" + (f", {detail}" if detail else ''),
        'title': name, 'project_id': health['project_id'], 'status': status, 'detail': detail,
        'tone': {'delayed': 'critical', 'at_risk': 'warn'}.get(health['status'], 'good'),
    }


def _approval_count(db, user):
    from .tickets import waiting_for
    return len(waiting_for(db, user))


# F7: the words and colour a request outcome has on every screen (same as the front end's ticketStatusWords / ticketTone).
OUTCOME_WORDS = {'committed': 'Saved', 'rejected': 'Rejected', 'replaced': 'Replaced by a newer submission', 'returned': 'Returned for correction',
                 'reversed': 'Undone', 'withdrawn': 'Taken back'}
OUTCOME_TONE = {'committed': 'good', 'rejected': 'critical', 'reversed': 'gray', 'replaced': 'gray', 'withdrawn': 'gray'}


def _my_requests(db, user):
    """The person's own recent change requests with the outcome each one reached, newest first."""
    from .approval_facts import request_words

    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=14)
    tickets = db.scalars(select(ApprovalTicket).where(ApprovalTicket.submitter_id == user.id, ApprovalTicket.created_at >= cutoff)
                         .order_by(ApprovalTicket.id.desc()).limit(30)).all()
    rows = []
    for t in tickets:
        items = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == t.id).order_by(ApprovalTicketItem.id)).all()
        outcome = ticket_outcome(t, items)
        rows.append({'label': request_words(db, t, items)['headline'][:120], 'ticket_id': t.id, 'status': OUTCOME_WORDS.get(outcome, 'Waiting for approval'),
                     'tone': OUTCOME_TONE.get(outcome, 'warn'), 'screen': 'tickets'})
    return _review_decisions(db, user, cutoff) + rows


def _review_decisions(db, user, cutoff):
    """A reviewer's last decision on the person's tasks: approved (task done) or sent back for changes, newest first."""
    names = _names(user)
    if not names:
        return []
    found = []
    for task in db.scalars(select(Task).where(assigned_to(user), Task.deleted_at.is_(None), Task.review_history.is_not(None))):
        history = task.review_history or []
        last = history[-1] if history else None
        if not last or last.get('action') not in ('approve', 'request_changes'):
            continue
        try:
            at = dt.datetime.fromisoformat(str(last.get('at')))
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=dt.timezone.utc)
        if at < cutoff:
            continue
        approved = last['action'] == 'approve' and task.status == 'done'
        if last['action'] == 'approve' and not approved:
            continue    # an internal approval that still waits for the client is not an outcome yet
        found.append((at, {'label': task.title[:60], 'screen': 'tasks', 'task_id': task.id,
                           'status': 'Approved, task done' if approved else 'Changes requested',
                           'tone': 'good' if approved else 'warn'}))
    return [row for _, row in sorted(found, key=lambda x: x[0], reverse=True)]


def _cash(db):
    rows = [*bank_balance_rows(db).all(), *cash_balance_rows(db).all()]
    return sum(int(row.balance_paise) for row in rows), bool(rows)


def _snags(db, allowed, owner_names=None):
    out = []
    # Snags of a deleted project are gone with it, the same as on the Projects list and My work.
    for r in db.scalars(select(FlexibleRecord).join(Project, Project.id == FlexibleRecord.project_id)
                        .where(FlexibleRecord.record_type == 'work_issue', FlexibleRecord.deleted_at.is_(None), Project.deleted_at.is_(None))
                        .order_by(FlexibleRecord.id.desc())):
        d = r.data or {}
        if str(d.get('issue_status', '')).casefold() in SNAG_CLOSED or (allowed is not None and r.project_id not in allowed):
            continue
        out.append((r, d))
    return out


def build(db, user, today):
    allowed = visible_project_ids(db, user)
    widgets = WIDGETS.get(user.role, WIDGETS['viewer'])
    names = _names(user)
    todos = rhythm.person_todos(db, user, today) if 'my_tasks' in widgets else []
    tomorrow_week = (today + dt.timedelta(days=7)).isoformat()
    health = rhythm.project_healths(db, today) if {'project_health','projects_at_risk'}.intersection(widgets) else []
    if allowed is not None:
        health = [h for h in health if h['project_id'] in allowed]
    out = {}
    out['approvals'] = lambda: (lambda count: metric('approvals', 'Approvals waiting', count, tone='warn' if count else 'good',
                                                    screen='tickets'))(_approval_count(db, user))
    out['my_requests'] = lambda: listing('my_requests', 'Your requests', _my_requests(db, user), 'No recent requests.', 'tickets')
    out['project_health'] = lambda: listing('project_health', 'Projects', [
        project_health_row(h) for h in health
    ], 'No projects yet.', 'projects')
    out['projects_at_risk'] = lambda: listing('projects_at_risk', 'Projects at risk', [
        project_health_row(h, include_blocker=True) for h in health if h['status'] != 'on_track'
    ], 'Every project is on track.', 'projects')
    pnames, overdue = {}, []
    if 'tasks_overdue' in widgets:
        pnames = {p.id: p.name for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)))}
        overdue = [t for t in db.scalars(select(Task).where(Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES), Task.due_date != '', Task.due_date < today.isoformat()).order_by(Task.due_date))
                   if task_visible(user, allowed, t)]
    out['tasks_overdue'] = lambda: listing('tasks_overdue', 'Overdue tasks', [{'label': f"{t.title} ({pnames.get(t.project_id, 'Personal') if t.project_id else 'Personal'}) was due {rhythm_core.day_text(t.due_date)}" + (f", {t.assignee}" if t.assignee else ''), 'task_id': t.id, 'tone': 'critical'} for t in overdue], 'Nothing overdue.', 'tasks')
    out['my_tasks'] = lambda: listing('my_tasks', 'My tasks today', [{'label': f"{'Snag: ' if i['reason'] == 'snag' else ''}{i['title']}: {rhythm_core.REASONS[i['reason']]}", 'task_id': i['task_id'], 'tone': 'critical' if i['reason'] == 'overdue' else ''} for i in todos], 'Nothing is due today.', 'today')
    week_query = select(Task).where(assigned_to(user), Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES), Task.due_date >= today.isoformat(), Task.due_date <= tomorrow_week).order_by(Task.due_date)
    week = [t for t in db.scalars(week_query).all() if task_visible(user, allowed, t)] if names and 'tasks_week' in widgets else []
    out['tasks_week'] = lambda: listing('tasks_week', 'My tasks this week', [{'label': f"{t.title} due {rhythm_core.day_text(t.due_date)}", 'task_id': t.id} for t in week], 'Nothing due this week.', 'tasks')
    snags = _snags(db, allowed) if {'snags_urgent','snags_mine'}.intersection(widgets) else []
    urgent = [(r, d) for r, d in snags if str(d.get('severity', '')).casefold() in ('critical', 'high')]
    out['snags_urgent'] = lambda: metric('snags_urgent', 'Urgent snags', len(urgent), '; '.join(str(d.get('title', 'Snag')) for _, d in urgent[:2]), 'critical' if urgent else 'good', 'projects')
    mine = [(r, d) for r, d in snags if d.get('owner') == user.id]
    out['snags_mine'] = lambda: listing('snags_mine', 'Snags to fix', [{'label': str(d.get('title', 'Snag')), 'project_id': r.project_id, 'tone': 'critical' if str(d.get('severity', '')).casefold() in ('critical', 'high') else ''} for r, d in mine], 'No snags assigned to you.')
    reports = [r for r in db.scalars(select(SiteReport).where(SiteReport.deleted_at.is_(None))) if (allowed is None or r.project_id in allowed) and (r.report_date or (_firm_date(r.created_at).isoformat())) == today.isoformat()] if {'site_today','site_report_today'}.intersection(widgets) else []
    out['site_today'] = lambda: metric('site_today', 'Site reports today', len(reports), '', 'good' if reports else '', 'site')
    if 'site_report_today' in widgets:
        from .time_rules import studio_zone

        start = dt.datetime.combine(today, dt.time.min, studio_zone()).astimezone(dt.timezone.utc)
        pending = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket).where(
            ApprovalTicket.submitter_id == user.id, ApprovalTicketItem.item_type == 'site_update',
            ApprovalTicketItem.status.in_(('pending','approved')),
            ApprovalTicketItem.created_at >= start, ApprovalTicketItem.created_at < start + dt.timedelta(days=1)))
        waiting = {item.after_data.get('project') for item in pending if allowed is None or item.after_data.get('project') in allowed}
        from .project_budget import is_closed_stage
        # A report counts for its own site only: two sites need two reports.
        sites = {p.id: p.name for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)))
                 if (allowed is None or p.id in allowed) and not is_closed_stage(p.stage)}
        sent = {r.project_id for r in reports} & set(sites) if sites else {r.project_id for r in reports}
        left = [name for ident, name in sorted(sites.items(), key=lambda x: x[1].casefold()) if ident not in sent and ident not in waiting]
        if len(sites) > 1:
            label = f'Sent for {len(sent)} of {len(sites)} sites'
            detail = ('Still to send: ' + ', '.join(left[:3]) + (f' and {len(left) - 3} more' if len(left) > 3 else '')) if left else 'The rest wait for approval.' if len(sent) < len(sites) else ''
        else:
            label, detail = 'Sent' if sent or reports else 'Waiting for approval' if waiting else 'Not sent yet', ''
        out['site_report_today'] = lambda: metric('site_report_today', "Today's site report", label, detail, 'good' if len(sent) >= max(1, len(sites)) else 'warn', 'site')
    meet = [d for r in db.scalars(select(FlexibleRecord).where(FlexibleRecord.record_type == 'meeting_note', FlexibleRecord.deleted_at.is_(None))) if (d := (r.data or {})).get('meeting_date') == today.isoformat()] if 'meetings_today' in widgets else []
    out['meetings_today'] = lambda: listing('meetings_today', "Today's meetings and visits", [{'label': f"{d.get('meeting_type') or 'Meeting'}: {str(d.get('decisions') or d.get('attendees') or '')[:60]}"} for d in meet], 'No meetings recorded for today.')
    if user.role in ('admin', 'accounts'):
        from .tickets import can_review
        waiting = db.execute(select(ApprovalTicketItem, ApprovalTicket.submitter_id).join(ApprovalTicket).where(
            ApprovalTicketItem.item_type.in_(set(MONEY_ITEM_TYPES) - RETIRED_TRACKER_KINDS),
            ApprovalTicketItem.status == 'pending', ApprovalTicket.status.not_in(('committed', 'reversed')),
        )).all()
        # Only requests this person may decide, or sent by them: the same rule My work and Inbox use.
        n = sum(1 for item, submitter in waiting if submitter == user.id or can_review(db, user.role, item.item_type, item, user_id=user.id))
        out['money_waiting'] = lambda: metric('money_waiting', 'Money waiting for approval', n, 'Books entries', 'warn' if n else 'good', 'tickets')
    if user.role in BOOKS_ROLES:
        cash, has = _cash(db)
        out['cash_bank'] = lambda: metric('cash_bank', 'Cash and bank', cash, 'From the ledger' if has else 'No bank or cash account yet', '', 'books')
        owed = {}
        for r in bill_rows(db, today):
            if r['owed_paise'] > 0:
                owed[r['supplier_id']] = owed.get(r['supplier_id'], 0) + r['owed_paise']
        from .db import Party
        pn = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(list(owed) or [-1])))}
        out['vendor_balances'] = lambda: listing('vendor_balances', 'Supplier balances', [{'label': pn.get(k, f'Supplier {k}'), 'amount_paise': v} for k, v in sorted(owed.items(), key=lambda x: -x[1])], 'Nothing owed to suppliers.', 'books')
        unmatched = unmatched_payment_totals(db)['count']
        out['unmatched_payments'] = lambda: metric('unmatched_payments', 'Payments not matched to the bank', unmatched, '', 'warn' if unmatched else 'good', 'books')
    if user.role in ('admin', 'manager', 'architect'):
        from .client_portal_staff import unread_rows
        fresh = unread_rows(db, user, limit=50)
        # pnames is only filled for the overdue-tasks widget, so look up just the projects these rows need.
        portal_ids = {a.project_id for a in fresh} - set(pnames)
        portal_names = {**pnames, **({p.id: p.name for p in db.scalars(select(Project).where(Project.id.in_(portal_ids)))} if portal_ids else {})}
        out['client_activity'] = lambda: listing('client_activity', f'New from clients ({len(fresh)})',
            [{'label': f"{portal_names.get(a.project_id, '')}: {a.summary[:70]}", 'tone': 'warn', 'project_id': a.project_id,
              'tab': 'files' if a.kind == 'client_decision' else 'chat'} for a in fresh], 'Nothing new from clients.')
    return out


def first_steps(db: Session) -> dict:
    """What a new studio still has to set up before the other screens have anything to show."""
    from .db import AccountingEntity, GLAccount, GLJournal
    company = db.scalar(select(AccountingEntity.id).limit(1)) is not None
    return {'company': company,
            # The first invoice and bill need accounts to post to: an income account and a client account say the chart is in place.
            'accounts': {'income', 'debtor'} <= set(db.scalars(select(GLAccount.kind).where(GLAccount.kind.in_(('income', 'debtor'))).distinct())),
            'opening': db.scalar(select(GLJournal.id).where(GLJournal.source_event == 'OPENING_BALANCES').limit(1)) is not None,
            'project': db.scalar(select(Project.id).where(Project.deleted_at.is_(None)).limit(1)) is not None,
            'people': (db.scalar(select(func.count()).select_from(User).where(User.active.is_(True))) or 0) > 1}


@router.get('')
def home(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .staff_reimbursements import amount_owed

    today = _today()
    makers = build(db, user, today)
    keys = [k for k in WIDGETS.get(user.role, WIDGETS['viewer']) if k in makers]
    result = {'role': user.role, 'date': today.isoformat(), 'widgets': [makers[k]() for k in keys]}
    owed = amount_owed(db, user.id)
    if owed:
        result['owed_to_you_paise'] = owed
    if user.role == 'admin':
        steps = first_steps(db)
        if not all(done for step, done in steps.items() if step != 'opening'):      # a firm that is new has no opening balances to add
            result['first_steps'] = steps
    return result
