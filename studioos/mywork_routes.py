"""My work API (read-only over existing StudioOS records) and unified daily brief.

Answers three questions for the signed-in person:
  What am I responsible for? What should I do next? What is stopping me?

Nothing here writes to a business table. Every query enforces access.task_visible
(for tasks, including personal tasks) or access.visible_project_ids (for project
records). Optional AI rewording of the daily brief runs through ai_gateway (off by
default), verifies all facts, caches in memory, and falls back silently to auto.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .chart_of_accounts import local_date as _firm_date   # stored UTC times read as the firm's day
from . import ai_gateway as GW
from . import ai_wiring
from . import mywork_core as core
from . import rhythm
from . import rhythm_core
from .access import task_visible, visible_project_ids
from .db import (
    ApprovalTicket,
    ApprovalTicketItem,
    Audit,
    Config,
    Cost,
    FlexibleRecord,
    Payment,
    Project,
    SiteReport,
    Task,
    User,
)
from .deps import get_db
from .person_names import person_names
from .roles import APPROVER_ROLES, BOOKS_ROLES, PORTAL_STAFF_ROLES, STAFF_WRITE_ROLES, WORK_ROLES
from .runtime_clock import utc_now
from .security import MONEY_ITEM_TYPES, permit
from .snag_photos import SnagPhoto
from .tickets import RETIRED_TRACKER_KINDS, waiting_task_completions
from .time_models import TimeEntry, TimerRun
from .work_mgmt_models import DrawingRevision
from .work_rules import active_links
from .settings_catalog import saved_value
from .work_rules_core import CLOSED_TASK_STATUSES

router = APIRouter(prefix='/api/my-work', tags=['My Work'])

AI_BRIEF_SETTING_KEY = 'mywork_ai_brief'
MAX_AI_BRIEF_CALLS_PER_DAY = 3

# In-memory cache only (never written to chat history or business tables).
_BRIEF_CACHE: dict[tuple[int, str, str], dict[str, Any]] = {}
_BRIEF_DAILY_CALLS: dict[tuple[int, str], int] = {}


def reset_brief_cache() -> None:
    """Clear the in-memory AI brief cache (used by tests)."""
    _BRIEF_CACHE.clear()
    _BRIEF_DAILY_CALLS.clear()


def local_clock() -> tuple[dt.date, int]:
    """The firm's local date and hour (STUDIOOS_TIMEZONE, default Asia/Kolkata)."""
    try:
        from .time_rules import studio_zone

        now_local = utc_now().astimezone(studio_zone())
        return now_local.date(), now_local.hour
    except Exception:
        if os.getenv('STUDIOOS_SIMULATION_CLOCK'):
            raise
        now_utc = dt.datetime.now(dt.timezone.utc)
        return now_utc.date(), now_utc.hour


def _user_names_ci(user: User) -> set[str]:
    return {str(n).strip().casefold() for n in (user.display_name, user.username) if n and str(n).strip()}


def _iso(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, dt.datetime):
        return value.isoformat()
    return str(value)


def _ai_brief_enabled(db: Session) -> bool:
    row = db.get(Config, AI_BRIEF_SETTING_KEY)
    return bool(row and str(row.value or '').strip().lower() in ('true', '1', 'yes', 'on'))


def _task_belongs_to_user(task: Task, user: User, names_ci: set[str]) -> tuple[bool, bool]:
    """Return (belongs_to_user, is_reviewer_only)."""
    assignee_ci = str(task.assignee or '').strip().casefold()
    if assignee_ci and assignee_ci in names_ci:
        return True, False
    collabs = task.collaborators or []
    if any(str(c or '').strip().casefold() in names_ci for c in collabs):
        return True, False
    if task.project_id is None and task.created_by_id == user.id:
        return True, False
    reviewer_ci = str(task.reviewer or '').strip().casefold()
    review_stage = str(task.review_stage or '').strip().casefold()
    if (
        reviewer_ci
        and reviewer_ci in names_ci
        and review_stage not in ('', 'approved', 'done', 'closed')
        and str(task.status or '').strip().casefold() not in CLOSED_TASK_STATUSES
    ):
        return True, True
    return False, False


def _headlines(db: Session):
    """What each request is about, in one line, read once per screen."""
    from .approval_facts import request_words
    made: dict[int, str] = {}
    lines: dict[int, list] = {}

    def read_ahead(tickets) -> None:
        """Read the lines of every request about to be listed in one go, not one request at a time."""
        wanted = [t.id for t in tickets if t.id not in lines]
        if not wanted:
            return
        lines.update({i: [] for i in wanted})
        for row in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id.in_(wanted)).order_by(ApprovalTicketItem.id)):
            lines[row.ticket_id].append(row)

    def words(ticket) -> str:
        if ticket.id not in made:
            read_ahead([ticket])
            made[ticket.id] = request_words(db, ticket, lines[ticket.id])['headline'][:140]
        return made[ticket.id]
    words.read_ahead = read_ahead
    return words


def collect_work_items(
    db: Session,
    user: User,
    today: dt.date,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Collect all v1 work items for `user`, strictly enforcing task_visible & visible_project_ids."""
    allowed = visible_project_ids(db, user)
    names_ci = _user_names_ci(user)
    user_label = user.display_name or user.username
    users_by_id = {u.id: (u.display_name or u.username) for u in db.scalars(select(User)).all()}
    # F12: show the person's name, not their username, under Responsible.
    users_by_username = {u.username: (u.display_name or u.username) for u in db.scalars(select(User)).all()}
    projects_by_id = {
        p.id: p.name
        for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()
        if allowed is None or p.id in allowed
    }

    items: list[dict[str, Any]] = []
    about = _headlines(db)
    closed_yesterday = 0
    yesterday = today - dt.timedelta(days=1)

    # ------------------------------------------------------------------ 1. Tasks + Hard Dependencies
    task_query = (
        select(Task)
        .outerjoin(Project, Project.id == Task.project_id)
        .where(
            Task.deleted_at.is_(None),
            or_(Task.project_id.is_(None), Project.deleted_at.is_(None)),
        )
    )
    all_tasks = db.scalars(task_query).all()
    visible_tasks = [t for t in all_tasks if task_visible(user, allowed, t)]
    visible_by_id = {t.id: t for t in visible_tasks}

    my_tasks: list[tuple[Task, bool]] = []
    for t in visible_tasks:
        belongs, reviewer_only = _task_belongs_to_user(t, user, names_ci)
        if belongs:
            my_tasks.append((t, reviewer_only))

    my_task_ids = {t.id for t, _ in my_tasks}
    links = active_links(db, my_task_ids) if my_task_ids else []
    referenced_ids = my_task_ids | {l['predecessor_id'] for l in links} | {l['successor_id'] for l in links}
    all_status_of = {
        t.id: ('deleted' if t.deleted_at else str(t.status or 'open').casefold())
        for t in db.scalars(select(Task).where(Task.id.in_(list(referenced_ids)))).all()
    } if referenced_ids else {}

    waiting_done = waiting_task_completions(db) if my_tasks else {}
    for t, reviewer_only in my_tasks:
        t_status = str(t.status or 'open').strip().casefold()
        if t_status in CLOSED_TASK_STATUSES:
            comp_date = core.parse_date(t.completed_at or t.updated_at)
            if comp_date == yesterday:
                closed_yesterday += 1

        blocked_by = rhythm_core.open_blockers(t.id, links, all_status_of) if t_status not in CLOSED_TASK_STATUSES else []
        has_pred = rhythm_core.has_hard_predecessor(t.id, links)
        ready_to_start = bool(has_pred and not blocked_by and t_status not in CLOSED_TASK_STATUSES)

        # Successors assigned to OTHER people that are waiting on this task
        blocking_ids: list[int] = []
        blocking_labels: list[str] = []
        if t_status not in CLOSED_TASK_STATUSES:
            for lk in links:
                if lk['predecessor_id'] == t.id and lk['kind'] == 'hard':
                    succ_id = lk['successor_id']
                    if all_status_of.get(succ_id, 'open') in CLOSED_TASK_STATUSES:
                        continue
                    succ = visible_by_id.get(succ_id)
                    if succ is None:
                        continue
                    succ_assignee_ci = str(succ.assignee or '').strip().casefold()
                    if succ_assignee_ci and succ_assignee_ci in names_ci:
                        continue
                    blocking_ids.append(succ_id)
                    who = users_by_username.get(succ.assignee, succ.assignee) or 'Team'   # the person's name, not their username
                    blocking_labels.append(f"{who}'s '{succ.title}'")

        blocked_by_labels: list[str] = []
        waiting_on = ''
        for pred_id in blocked_by:
            pred = visible_by_id.get(pred_id)
            if pred is not None:
                pred_name = users_by_username.get(pred.assignee, pred.assignee) if pred.assignee else ''
                who = pred_name or 'Owner'
                blocked_by_labels.append(f"{who}'s '{pred.title}'")
                if not waiting_on:
                    waiting_on = pred_name or pred.title
            else:
                blocked_by_labels.append(f'Task #{pred_id}')

        proj_name = projects_by_id.get(t.project_id, '') if t.project_id is not None else 'Personal'
        wtype = 'review' if reviewer_only else 'task'
        if t_status in CLOSED_TASK_STATUSES:
            next_action = 'Completed'
        elif reviewer_only:
            next_action = 'Review and sign off'
        elif blocked_by:
            next_action = f'Follow up on {blocked_by_labels[0]}' if blocked_by_labels else 'Wait for blocker'
        elif t_status == 'in_progress':
            next_action = 'Continue and mark done'
        else:
            next_action = 'Open the task and mark it In progress'  # F10: say where to start

        impact = ''
        if blocking_ids:
            n_b = len(blocking_ids)
            impact = f"Blocking {n_b} task{'s' if n_b != 1 else ''}"

        items.append(core.make_work_item(
            item_id=f'task:{t.id}',
            title=t.title,
            work_type=wtype,
            expected_outcome='Approve review stage' if reviewer_only else 'Mark the task done',
            project_id=t.project_id,
            project_name=proj_name,
            responsible_person=users_by_username.get(t.assignee, t.assignee) or user_label,
            assigned_by=users_by_id.get(t.created_by_id, '') if t.created_by_id else '',
            priority=t.priority or 'Medium',
            due_date=t.due_date or '',
            status='blocked' if (blocked_by and t_status not in CLOSED_TASK_STATUSES) else t_status,
            next_action=next_action,
            today=today,
            blocked_by=blocked_by,
            blocking=blocking_ids,
            waiting_on=waiting_on,
            source={
                'entity_type': 'task',
                'entity_id': t.id,
                'label': f'Task #{t.id}',
                'screen': 'tasks',
                'tab': '',
            },
            impact=impact,
            attachments_count=len(t.attachments or []),
            updated_at=_iso(t.updated_at or t.completed_at or t.created_at),
            ready_to_start=ready_to_start,
            completed_at=_iso(t.completed_at or (t.updated_at if t_status in CLOSED_TASK_STATUSES else None)),
            blocked_by_labels=blocked_by_labels,
            blocking_labels=blocking_labels,
        ))
        # What the screen may offer on this task. The server decides; the browser only shows it.
        is_open = t_status not in CLOSED_TASK_STATUSES
        pending_done = is_open and t.id in waiting_done
        may_work = user.role in WORK_ROLES
        items[-1].update(
            pending_done=pending_done,
            needs_review=(t.review_requirement or 'none') != 'none',
            can_time=is_open and not reviewer_only and may_work,
            can_complete=is_open and not reviewer_only and not pending_done and not blocked_by and (may_work or t.project_id is None),
        )
        if pending_done:
            items[-1]['next_action'] = 'Waiting for approval'

    # ------------------------------------------------------------------ 2. Snags (FlexibleRecord work_issue)
    snag_query = (
        select(FlexibleRecord)
        .join(Project, Project.id == FlexibleRecord.project_id)
        .where(
            FlexibleRecord.record_type == rhythm_core.SNAG_TYPE,
            FlexibleRecord.deleted_at.is_(None),
            Project.deleted_at.is_(None),
        )
    )
    if allowed is not None:
        snag_query = snag_query.where(FlexibleRecord.project_id.in_(allowed or {-1}))
    snag_rows = db.scalars(snag_query).all()
    my_snags = [r for r in snag_rows if (r.data or {}).get('owner') == user.id]
    snag_ids = [r.id for r in my_snags]
    snag_photo_counts: dict[int, int] = {}
    if snag_ids:
        for sid, cnt in db.execute(
            select(SnagPhoto.record_id, func.count(SnagPhoto.id))
            .where(SnagPhoto.record_id.in_(snag_ids))
            .group_by(SnagPhoto.record_id)
        ).all():
            snag_photo_counts[int(sid)] = int(cnt)

    for r in my_snags:
        d = r.data or {}
        raw_st = str(d.get('issue_status', 'open') or 'open').strip().casefold()
        is_closed = raw_st in rhythm_core.SNAG_CLOSED
        raised_id = d.get('raised_by')
        assigned_by = users_by_id.get(raised_id, '') if isinstance(raised_id, int) else ''
        items.append(core.make_work_item(
            item_id=f'snag:{r.id}',
            title=str(d.get('title') or f'Snag #{r.id}'),
            work_type='snag',
            expected_outcome='Resolve and close the snag',
            project_id=r.project_id,
            project_name=projects_by_id.get(r.project_id, ''),
            responsible_person=user_label,
            assigned_by=assigned_by,
            priority=d.get('severity') or 'Medium',
            due_date=str(d.get('due_date') or ''),
            status='done' if is_closed else raw_st,
            next_action='Resolved' if is_closed else 'Inspect and rectify snag',
            today=today,
            source={
                'entity_type': 'snag',
                'entity_id': r.id,
                'label': f'Snag #{r.id}',
                'screen': 'projects',
                'tab': 'site',   # the project page shows snags on its "Site & Snags" tab
            },
            impact=f"Severity: {d.get('severity')}" if d.get('severity') else '',
            attachments_count=snag_photo_counts.get(r.id, 0),
            updated_at=_iso(r.created_at),
            completed_at=_iso(r.created_at) if is_closed else '',
        ))

    # ------------------------------------------------------------------ 3. Books money approval tickets (admin, accounts)
    seen_ticket_ids: set[int] = set()
    if user.role in BOOKS_ROLES:
        books_money_types = set(MONEY_ITEM_TYPES) - RETIRED_TRACKER_KINDS
        money_ticket_rows = db.execute(
            select(ApprovalTicketItem, ApprovalTicket)
            .join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
            .where(
                ApprovalTicketItem.item_type.in_(books_money_types),
                ApprovalTicketItem.status == 'pending',
                ApprovalTicket.status.notin_(['committed', 'reversed']),
            )
            .order_by(ApprovalTicket.id, ApprovalTicketItem.id)
        ).all()
        about.read_ahead([tk for _, tk in money_ticket_rows])
        for t_item, tk in money_ticket_rows:
            if tk.id in seen_ticket_ids:
                continue
            ad = t_item.after_data or {}
            pid = ad.get('project_id')
            if pid is not None and allowed is not None and int(pid) not in allowed:
                continue
            from .tickets import can_review
            if tk.submitter_id != user.id and not can_review(db, user.role, t_item.item_type, t_item, user_id=user.id):
                continue   # owner decision: never list someone else's request this role would be refused on opening
            seen_ticket_ids.add(tk.id)
            paise = int(ad.get('amount_paise') or ad.get('total_paise') or 0)
            amt_txt = core.format_inr_paise(paise) if paise else ''
            can_decide = (user.role == 'admin') or (tk.submitter_id != user.id)
            title_part = about(tk)
            items.append(core.make_work_item(
                item_id=f'money_ticket:{tk.id}',
                title=title_part,
                work_type='money_approval',
                expected_outcome='Approve or return the Books entry' if can_decide else 'Approved by another approver',
                project_id=int(pid) if pid is not None else None,
                project_name=projects_by_id.get(int(pid), 'Studio') if pid is not None else 'Studio',
                responsible_person=user_label,
                assigned_by=users_by_id.get(tk.submitter_id, '') if tk.submitter_id else '',
                priority='high',
                due_date=str(ad.get('date') or ''),
                status='open' if can_decide else 'waiting',
                next_action='Approve or return' if can_decide else 'Needs another approver',
                today=today,
                waiting_on='' if can_decide else 'Another approver',
                source={
                    'entity_type': 'ticket',
                    'entity_id': tk.id,
                    'label': f'Change request #{tk.id}',
                    'screen': 'tickets',
                    'tab': '',
                },
                impact=(f'{amt_txt} waiting for approval' if amt_txt else 'Waiting for approval') if can_decide
                else (f'{amt_txt} (needs another approver)' if amt_txt else 'Needs another approver'),
                updated_at=_iso(tk.created_at),
                can_decide=can_decide,
                amount_paise=paise,
            ))

    # ------------------------------------------------------------------ 3b. Change requests (ApprovalTicket)
    if user.role in APPROVER_ROLES:
        pending_ticket_ids = db.scalars(
            select(ApprovalTicketItem.ticket_id).where(ApprovalTicketItem.status == 'pending').distinct()
        ).all()
        if pending_ticket_ids:
            approver_tickets = db.scalars(
                select(ApprovalTicket)
                .where(
                    ApprovalTicket.id.in_(pending_ticket_ids),
                    ApprovalTicket.status.notin_(['committed', 'reversed']),
                )
                .order_by(ApprovalTicket.id)
            ).all()
            from .tickets import waiting_for
            mine_to_decide = {t.id for t in waiting_for(db, user)}
            about.read_ahead([tk for tk in approver_tickets if tk.id in mine_to_decide])
            for tk in approver_tickets:
                if tk.id in seen_ticket_ids or tk.id not in mine_to_decide:
                    continue             # a request this person may not approve, or sent themselves, is not waiting for them
                seen_ticket_ids.add(tk.id)
                submitter = users_by_id.get(tk.submitter_id, '')
                items.append(core.make_work_item(
                    item_id=f'ticket:{tk.id}',
                    title=about(tk),
                    work_type='approval',
                    expected_outcome='Approve or return the change request',
                    project_id=None,
                    project_name='Studio',
                    responsible_person=user_label,
                    assigned_by=submitter,
                    priority='high',
                    due_date='',
                    status='open',
                    next_action='Approve or return',
                    today=today,
                    source={
                        'entity_type': 'ticket',
                        'entity_id': tk.id,
                        'label': f'Change request #{tk.id}',
                        'screen': 'tickets',
                        'tab': '',
                    },
                    impact='Waiting for your decision',
                    updated_at=_iso(tk.created_at),
                    can_decide=True,
                ))

    # User's own submitted tickets (waiting, rejected items -> fix & resubmit, or recently committed)
    own_tickets = db.scalars(
        select(ApprovalTicket)
        .where(
            ApprovalTicket.submitter_id == user.id,
            ApprovalTicket.status != 'reversed',
        )
        .order_by(ApprovalTicket.id.desc())
        .limit(100)
    ).all()
    from .tickets import SUPERSEDED_REVIEW_NOTE, WITHDRAWN_NOTE
    own_open_ids = [tk.id for tk in own_tickets if tk.status != 'committed' and tk.id not in seen_ticket_ids]
    own_item_statuses: dict[int, set[str]] = {}
    own_decided_at: dict[int, object] = {}
    if own_open_ids:
        for tid, st, at, why in db.execute(
            select(ApprovalTicketItem.ticket_id, ApprovalTicketItem.status, ApprovalTicketItem.decided_at, ApprovalTicketItem.review_note)
            .where(ApprovalTicketItem.ticket_id.in_(own_open_ids))
        ).all():
            taken_back = why in (SUPERSEDED_REVIEW_NOTE, WITHDRAWN_NOTE)      # by the person themselves: nothing to tell them
            own_item_statuses.setdefault(int(tid), set()).add('taken back' if taken_back else str(st or '').casefold())
            if at is not None:
                own_decided_at[int(tid)] = at

    about.read_ahead([tk for tk in own_tickets if tk.id not in seen_ticket_ids])
    for tk in own_tickets:
        if tk.id in seen_ticket_ids:
            continue
        if tk.status == 'committed':
            items.append(core.make_work_item(
                item_id=f'ticket:{tk.id}',
                title=about(tk),
                work_type='approval',
                expected_outcome='Saved',
                project_id=None,
                project_name='Studio',
                responsible_person=user_label,
                assigned_by=user_label,
                priority='low',
                due_date='',
                status='done',
                next_action='Saved',
                today=today,
                source={
                    'entity_type': 'ticket',
                    'entity_id': tk.id,
                    'label': f'Change request #{tk.id}',
                    'screen': 'tickets',
                    'tab': '',
                },
                updated_at=_iso(tk.committed_at or tk.created_at),
                completed_at=_iso(tk.committed_at or tk.created_at),
            ))
            continue

        statuses = own_item_statuses.get(tk.id, set())
        if 'returned' in statuses:
            items.append(core.make_work_item(
                item_id=f'ticket:{tk.id}',
                title=about(tk),
                work_type='approval',
                expected_outcome='Fix it and send it again',
                project_id=None,
                project_name='Studio',
                responsible_person=user_label,
                assigned_by=user_label,
                priority='high',
                due_date='',
                status='open',
                next_action='Fix and send again',
                today=today,
                source={
                    'entity_type': 'ticket',
                    'entity_id': tk.id,
                    'label': f'Change request #{tk.id}',
                    'screen': 'tickets',
                    'tab': '',
                },
                impact='Sent back to you for a fix',
                updated_at=_iso(tk.created_at),
                is_fix_and_resubmit=True,
            ))
        elif statuses == {'rejected'}:
            # The answer is no and there is nothing left to do: it belongs with what is finished, not with the work ahead.
            decided = own_decided_at.get(tk.id) or tk.created_at
            items.append(core.make_work_item(
                item_id=f'ticket:{tk.id}',
                title=about(tk),
                work_type='approval',
                expected_outcome='Rejected',
                project_id=None,
                project_name='Studio',
                responsible_person=user_label,
                assigned_by=user_label,
                priority='low',
                due_date='',
                status='done',
                next_action='Rejected. Open it to read why.',
                today=today,
                source={
                    'entity_type': 'ticket',
                    'entity_id': tk.id,
                    'label': f'Change request #{tk.id}',
                    'screen': 'tickets',
                    'tab': '',
                },
                updated_at=_iso(decided),
                completed_at=_iso(decided),
            ))
        elif 'pending' in statuses or statuses == {'approved', 'rejected'}:
            items.append(core.make_work_item(
                item_id=f'ticket:{tk.id}',
                title=about(tk),
                work_type='approval',
                expected_outcome='Approved by an approver',
                project_id=None,
                project_name='Studio',
                responsible_person=user_label,
                assigned_by=user_label,
                priority='medium',
                due_date='',
                status='waiting',
                next_action='Wait for approval',
                today=today,
                waiting_on='an approver',
                source={
                    'entity_type': 'ticket',
                    'entity_id': tk.id,
                    'label': f'Change request #{tk.id}',
                    'screen': 'tickets',
                    'tab': '',
                },
                updated_at=_iso(tk.created_at),
                is_own_waiting=True,
            ))

    # ------------------------------------------------------------------ 4. Legacy pending Cost/Payment approvals (admin, accounts)
    if user.role in BOOKS_ROLES:
        pending_costs = db.scalars(
            select(Cost)
            .join(Project, Project.id == Cost.project_id)
            .where(Cost.deleted_at.is_(None), Cost.status == 'pending', Project.deleted_at.is_(None))
            .order_by(Cost.id)
        ).all()
        for c in pending_costs:
            if allowed is not None and c.project_id not in allowed:
                continue
            can_decide = (user.role == 'admin') or (c.created_by_id != user.id)
            amt_txt = core.format_inr_paise(c.amount_paise)
            items.append(core.make_work_item(
                item_id=f'cost:{c.id}',
                title=f"Cost approval: {c.title}",
                work_type='money_approval',
                expected_outcome='Approve or reject the cost entry' if can_decide else 'Approved by another approver',
                project_id=c.project_id,
                project_name=projects_by_id.get(c.project_id, ''),
                responsible_person=user_label,
                assigned_by=users_by_id.get(c.created_by_id, '') if c.created_by_id else '',
                priority='high',
                due_date=c.expense_date or '',
                status='open' if can_decide else 'waiting',
                next_action='Approve or return' if can_decide else 'Needs another approver',
                today=today,
                waiting_on='' if can_decide else 'Another approver',
                source={
                    'entity_type': 'cost',
                    'entity_id': c.id,
                    'label': f'Cost #{c.id}',
                    'screen': 'approvals' if user.role == 'admin' else 'budget',
                    'tab': '',
                },
                impact=f'{amt_txt} waiting for approval' if can_decide else f'{amt_txt} (needs another approver)',
                updated_at=_iso(c.created_at),
                can_decide=can_decide,
                amount_paise=int(c.amount_paise or 0),
            ))

        pending_payments = db.scalars(
            select(Payment)
            .join(Project, Project.id == Payment.project_id)
            .where(Payment.deleted_at.is_(None), Payment.status == 'pending', Project.deleted_at.is_(None))
            .order_by(Payment.id)
        ).all()
        for p in pending_payments:
            if allowed is not None and p.project_id not in allowed:
                continue
            can_decide = (user.role == 'admin') or (p.created_by_id != user.id)
            amt_txt = core.format_inr_paise(p.amount_paise)
            items.append(core.make_work_item(
                item_id=f'payment:{p.id}',
                title=f"Payment approval #{p.id} ({amt_txt})",
                work_type='money_approval',
                expected_outcome='Approve or reject the payment' if can_decide else 'Approved by another approver',
                project_id=p.project_id,
                project_name=projects_by_id.get(p.project_id, ''),
                responsible_person=user_label,
                assigned_by=users_by_id.get(p.created_by_id, '') if p.created_by_id else '',
                priority='high',
                due_date=p.paid_date or '',
                status='open' if can_decide else 'waiting',
                next_action='Approve or return' if can_decide else 'Needs another approver',
                today=today,
                waiting_on='' if can_decide else 'Another approver',
                source={
                    'entity_type': 'payment',
                    'entity_id': p.id,
                    'label': f'Payment #{p.id}',
                    'screen': 'approvals' if user.role == 'admin' else 'books',
                    'tab': '',
                },
                impact=f'{amt_txt} waiting for approval' if can_decide else f'{amt_txt} (needs another approver)',
                updated_at=_iso(p.created_at),
                can_decide=can_decide,
                amount_paise=int(p.amount_paise or 0),
            ))

    # ------------------------------------------------------------------ 5. Timesheet approvals & own rejected entries
    if user.role in APPROVER_ROLES:
        submitted_ts = db.scalars(
            select(TimeEntry)
            .where(TimeEntry.status == 'submitted', TimeEntry.user_id != user.id)
            .order_by(TimeEntry.work_date, TimeEntry.id)
        ).all()
        reviewer_names = person_names(db)
        for te in submitted_ts:
            proj_id = None
            proj_name = 'Studio'
            if te.task_id is not None:
                linked_task = visible_by_id.get(te.task_id)
                if linked_task is None:
                    continue
                proj_id = linked_task.project_id
                proj_name = projects_by_id.get(proj_id, '') if proj_id is not None else 'Personal'
            who = reviewer_names.get(te.user_id, f'Staff #{te.user_id}')   # M21: tells two people with one name apart
            hrs = round((te.minutes or 0) / 60, 2)
            items.append(core.make_work_item(
                item_id=f'timesheet:{te.id}',
                title=f"Timesheet: {who} ({hrs:g} h on {rhythm_core.day_text(te.work_date)})",
                work_type='timesheet_approval',
                expected_outcome='Approve or return the timesheet entry',
                project_id=proj_id,
                project_name=proj_name,
                responsible_person=user_label,
                assigned_by=who,
                priority='medium',
                due_date=te.work_date or '',
                status='in_review',
                next_action='Approve or return',
                today=today,
                source={
                    'entity_type': 'timesheet',
                    'entity_id': te.id,
                    'label': f'Timesheet #{te.id}',
                    'screen': 'timesheets',
                    'tab': '',
                },
                updated_at=_iso(te.submitted_at or te.created_at),
                can_decide=True,
            ))

    own_rejected_ts = db.scalars(
        select(TimeEntry)
        .where(TimeEntry.user_id == user.id,
               (TimeEntry.status == 'rejected') | ((TimeEntry.status == 'draft') & (TimeEntry.decision_reason != '')))
        .order_by(TimeEntry.work_date, TimeEntry.id)
    ).all()
    for te in own_rejected_ts:
        proj_id = None
        proj_name = 'Studio'
        if te.task_id is not None and te.task_id in visible_by_id:
            proj_id = visible_by_id[te.task_id].project_id
            proj_name = projects_by_id.get(proj_id, '') if proj_id is not None else 'Personal'
        items.append(core.make_work_item(
            item_id=f'timesheet:{te.id}',
            title=(f"Fix rejected timesheet ({rhythm_core.day_text(te.work_date)})" if te.status == 'rejected'
                   else f"Fix timesheet sent back ({rhythm_core.day_text(te.work_date)})"),   # F15: a sent-back entry is a draft with a reason
            work_type='task',
            expected_outcome='Update and resubmit timesheet entry',
            project_id=proj_id,
            project_name=proj_name,
            responsible_person=user_label,
            assigned_by=users_by_id.get(te.decided_by, '') if te.decided_by else '',
            priority='medium',
            due_date=te.work_date or '',
            status='open',
            next_action='Fix and resubmit',
            today=today,
            source={
                'entity_type': 'timesheet',
                'entity_id': te.id,
                'label': f'Timesheet #{te.id}',
                'screen': 'mytime',
                'tab': '',
            },
            impact=te.decision_reason[:120] if te.decision_reason else '',
            updated_at=_iso(te.decided_at or te.created_at),
            is_fix_and_resubmit=True,
        ))

    # ------------------------------------------------------------------ 6. Drawing revisions (architect, manager, admin)
    if user.role in PORTAL_STAFF_ROLES:
        dr_query = (
            select(DrawingRevision)
            .join(Project, Project.id == DrawingRevision.project_id)
            .where(
                DrawingRevision.send_for_revision.is_(True),
                DrawingRevision.revision_assignee_id == user.id,
                Project.deleted_at.is_(None),
            )
            .order_by(DrawingRevision.id.desc())
        )
        if allowed is not None:
            dr_query = dr_query.where(DrawingRevision.project_id.in_(allowed or {-1}))
        revisions = db.scalars(dr_query).all()
        sent_in = {(data or {}).get('drawing_id') for data in db.scalars(select(ApprovalTicketItem.after_data).join(
            ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
            ApprovalTicketItem.item_type == 'intake_file_accept', ApprovalTicketItem.status == 'pending',
            ApprovalTicket.submitter_id == user.id))} if revisions else set()
        for dr in revisions:
            if str(dr.status or '').strip().casefold() in ('approved', 'closed', 'done'):
                continue
            items.append(core.make_work_item(
                item_id=f'drawing:{dr.id}',
                title=f"Revise drawing {dr.drawing_no} ({dr.revision}): {dr.title}",
                work_type='drawing_revision',
                expected_outcome='Upload revised drawing and submit for review',
                project_id=dr.project_id,
                project_name=projects_by_id.get(dr.project_id, ''),
                responsible_person=user_label,
                assigned_by=users_by_id.get(dr.created_by, '') if dr.created_by else '',
                priority='high',
                due_date='',
                status='open',
                next_action='Wait for the revised drawing to be approved' if dr.id in sent_in else 'Add the revised drawing',
                today=today,
                source={
                    'entity_type': 'drawing',
                    'entity_id': dr.id,
                    'label': f'Drawing {dr.drawing_no}',
                    'screen': 'projects',
                    'tab': 'documents',
                    'revision': dr.revision,
                    'sent_in': dr.id in sent_in,
                },
                impact=dr.notes[:120] if dr.notes else f'{dr.discipline} revision requested',
                attachments_count=1 if (dr.document_id or dr.file_link) else 0,
                updated_at=_iso(dr.created_at),
            ))

    # ------------------------------------------------------------------ 7. Today's site report (site_engineer)
    site_report_missing = False
    if user.role == 'site_engineer' and projects_by_id:
        today_iso = today.isoformat()
        has_report = any(
            (r.project_id in projects_by_id)
            and ((r.report_date or (_firm_date(r.created_at).isoformat() if r.created_at else '')) == today_iso)
            for r in db.scalars(select(SiteReport).where(SiteReport.deleted_at.is_(None))).all()
        )
        if not has_report:
            site_report_missing = True
            first_pid = sorted(projects_by_id)[0]
            items.append(core.make_work_item(
                item_id='site_report:today',
                title="Submit today's site report",
                work_type='site_report',
                expected_outcome="Log today's site progress and photos",
                project_id=first_pid,
                project_name=projects_by_id[first_pid],
                responsible_person=user_label,
                assigned_by='',
                priority='high',
                due_date=today_iso,
                status='open',
                next_action='Log site report',
                today=today,
                source={
                    'entity_type': 'site_report',
                    'entity_id': 0,
                    'label': "Today's site report",
                    'screen': 'site',
                    'tab': '',
                },
                updated_at='',
            ))

    # Projects at risk for admin/manager brief (strictly filtered by allowed projects)
    projects_at_risk: list[str] = []
    if user.role in APPROVER_ROLES:
        for h in rhythm.project_healths(db, today):
            if (allowed is None or h['project_id'] in allowed) and h['status'] != 'on_track':
                projects_at_risk.append(h['project'])

    meta = {
        'closed_yesterday': closed_yesterday,
        'site_report_missing': site_report_missing,
        'projects_at_risk': projects_at_risk,
    }
    return items, meta


def build_brief_for_user(
    db: Session,
    user: User,
    *,
    items: list[dict[str, Any]] | None = None,
    meta: dict[str, Any] | None = None,
    today: dt.date | None = None,
    hour: int | None = None,
    allow_ai: bool = True,
    transport: Any = None,
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Build the unified daily brief (auto first; optional AI rewording with strict fact check & cache)."""
    if today is None or hour is None:
        loc_today, loc_hour = local_clock()
        today = today or loc_today
        hour = loc_hour if hour is None else hour
    if items is None or meta is None:
        items, meta = collect_work_items(db, user, today)

    auto_brief = core.daily_brief(
        user.display_name or user.username,
        items,
        today,
        hour,
        user.role,
        projects_at_risk=meta.get('projects_at_risk'),
        closed_yesterday=int(meta.get('closed_yesterday') or 0),
        site_report_missing=bool(meta.get('site_report_missing')),
    )

    if not allow_ai or not _ai_brief_enabled(db):
        return auto_brief

    cache_key = (user.id, auto_brief['date'], auto_brief['facts_hash'])
    if cache_key in _BRIEF_CACHE:
        cached = _BRIEF_CACHE[cache_key]
        return {**auto_brief, 'headline': cached['headline'], 'text': cached['text'], 'written_by': 'ai'}

    day_key = (user.id, auto_brief['date'])
    if _BRIEF_DAILY_CALLS.get(day_key, 0) >= (saved_value('ai_brief_calls_per_day', db) or MAX_AI_BRIEF_CALLS_PER_DAY):
        return auto_brief

    gw = ai_wiring.gateway(db, transport=transport)
    if not gw.is_on():
        return auto_brief

    system_prompt = (
        'Rewrite the user work summary in at most 3 short, warm, plain-English sentences. '
        'Use ONLY the exact numbers, rupee amounts, dates, person names, and project names given. '
        'Do not give financial advice. Do not invent any facts. Stay under 400 characters.'
    )
    user_prompt = auto_brief['text']

    try:
        res = gw.call('mywork_brief', system_prompt, user_prompt, user_id=user.id, masked=False)
        db.commit()
    except GW.GatewayRefused:
        db.commit()
        return auto_brief
    except Exception:
        return auto_brief

    _BRIEF_DAILY_CALLS[day_key] = _BRIEF_DAILY_CALLS.get(day_key, 0) + 1
    candidate = str(res.get('text') or '').strip()
    if not core.verify_ai_brief(candidate, auto_brief['text']):
        try:
            ai_wiring.DbLog(db).append(GW.mark_outcome(res['row'], 'invalid'))
            db.commit()
        except Exception:
            pass
        return auto_brief

    _BRIEF_CACHE[cache_key] = {'headline': candidate, 'text': f"{auto_brief['greeting']}\n{candidate}"}
    return {
        **auto_brief,
        'headline': candidate,
        'text': f"{auto_brief['greeting']}\n{candidate}",
        'written_by': 'ai',
    }


@router.get('')
def get_my_work(
    section: str = Query('today'),
    period: str = Query('all'),
    project_id: int | None = Query(None),
    work_type: str | None = Query(None),
    since: str | None = Query(None),
    view: str = Query('list'),
    user: User = Depends(permit(*STAFF_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    today, hour = local_clock()
    all_items, meta = collect_work_items(db, user, today)

    sec = section if section in core.SECTIONS else 'today'
    per = period if period in core.PERIODS else 'all'

    counts = core.section_counts(all_items)
    needs_attention = core.build_needs_attention(all_items)
    brief = build_brief_for_user(db, user, items=all_items, meta=meta, today=today, hour=hour, allow_ai=True)

    # Changed since last visit (only tasks and tickets, which have real change timestamps)
    since_dt = core.parse_datetime(since)
    changed_count = 0
    if since_dt is not None:
        for item in all_items:
            etype = (item.get('source') or {}).get('entity_type')
            if etype not in ('task', 'ticket'):
                continue
            upd = core.parse_datetime(item.get('updated_at'))
            if upd is not None and upd > since_dt:
                changed_count += 1

    # Distinct projects and work_types present in user's own items (zero leakage)
    proj_map: dict[int, str] = {}
    wtypes: set[str] = set()
    for item in all_items:
        if item['project_id'] is not None and item['project_name']:
            proj_map[int(item['project_id'])] = item['project_name']
        wtypes.add(item['work_type'])

    filtered = [i for i in all_items if sec in i.get('sections', ())]
    filtered = [i for i in filtered if core.matches_period(i, per, today)]
    if project_id is not None:
        filtered = [i for i in filtered if i['project_id'] == project_id]
    if work_type:
        filtered = [i for i in filtered if i['work_type'] == work_type]
    filtered.sort(key=core.sort_key)

    result: dict[str, Any] = {
        'date': today.isoformat(),
        'hour': hour,
        'role': user.role,
        'role_label': core.ROLE_LABELS.get(user.role, user.role),
        'section': sec,
        'period': per,
        'view': 'plan' if view == 'plan' else 'list',
        'brief': brief,
        'counts': counts,
        'needs_attention': needs_attention,
        'changed_count': changed_count,
        'items': filtered,
        'projects': [{'id': pid, 'name': name} for pid, name in sorted(proj_map.items(), key=lambda x: x[1].casefold())],
        'work_types': sorted(wtypes),
    }
    plan_source = [i for i in all_items if i['status'] != 'done']
    if project_id is not None:
        plan_source = [i for i in plan_source if i['project_id'] == project_id]
    if work_type:
        plan_source = [i for i in plan_source if i['work_type'] == work_type]
    plan = core.build_day_plan(plan_source)
    result['next_item'] = core.pick_next(plan)
    result['timer'] = _running_timer(db, user, all_items)
    if view == 'plan':
        result['plan'] = plan
    return result


def _running_timer(db: Session, user: User, items: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The person's own running timer, named only from a task they may see."""
    run = db.scalar(select(TimerRun).where(TimerRun.user_id == user.id, TimerRun.stopped_at.is_(None), TimerRun.discarded.is_(False)))
    if run is None:
        return None
    title = run.activity
    if run.task_id:
        task = db.get(Task, run.task_id)
        visible = task is not None and task_visible(user, visible_project_ids(db, user), task)
        title = task.title if visible else 'A task'
    started = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=dt.timezone.utc)
    return {
        'task_id': run.task_id,
        'title': title,
        'started_at': started.isoformat(),
        'item': next((i for i in items if i['id'] == f'task:{run.task_id}'), None),
    }


@router.get('/brief')
def get_my_work_brief(
    refresh: int = Query(0),
    user: User = Depends(permit(*STAFF_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    today, hour = local_clock()
    return build_brief_for_user(db, user, today=today, hour=hour, allow_ai=True, force_refresh=bool(refresh))


@router.get('/item/{kind}/{item_id}')
def get_my_work_item(
    kind: str,
    item_id: int,
    user: User = Depends(permit(*STAFF_WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    today, _ = local_clock()
    all_items, _ = collect_work_items(db, user, today)
    target_key = f'{kind}:{item_id}'
    found = next((i for i in all_items if i['id'] == target_key), None)
    if found is None:
        raise HTTPException(404, 'Work item not found')

    attachments: list[dict[str, Any]] = []
    audit_entity_type = kind
    if kind == 'task':
        task = db.get(Task, item_id)
        if task is None or not task_visible(user, visible_project_ids(db, user), task):
            raise HTTPException(404, 'Work item not found')
        attachments = list(task.attachments or [])
    elif kind == 'snag':
        audit_entity_type = 'flexible_record'
        photos = db.scalars(select(SnagPhoto).where(SnagPhoto.record_id == item_id).order_by(SnagPhoto.id)).all()
        attachments = [{'id': p.id, 'name': getattr(p, 'filename', f'Photo #{p.id}')} for p in photos]
    elif kind in ('ticket', 'money_ticket'):
        audit_entity_type = 'approval_ticket'
    elif kind == 'drawing':
        audit_entity_type = 'drawing_revision'
        dr = db.get(DrawingRevision, item_id)
        if dr and dr.file_link:
            attachments = [{'name': f'{dr.drawing_no} ({dr.revision})', 'url': dr.file_link}]

    history_rows = db.scalars(
        select(Audit)
        .where(Audit.entity_type == audit_entity_type, Audit.entity_id == item_id)
        .order_by(Audit.id.desc())
        .limit(20)
    ).all()
    from .activity_words import task_history
    history = task_history(db, history_rows)
    return {'item': found, 'attachments': attachments, 'history': history}
