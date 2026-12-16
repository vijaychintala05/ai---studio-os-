"""Daily and financial alerts derived from approved records for the current person."""
from datetime import timedelta, timezone
import json
import os
from typing import Literal
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import rhythm, rhythm_core, rhythm_summaries, settings_catalog
from .access import visible_project_ids
from .chart_of_accounts import local_today
from .db import ChatAlertPreference, FinanceAttachment, FinanceExpense, FinanceReversal, GLJournal
from .db import Project, RecordAttachment, SessionLocal, SummaryDelivery, User, now
from .deps import get_db
from .operating_totals import portfolio_totals
from .security import FINANCE_READ, current_user

router = APIRouter()
AlertKey = Literal['morning', 'overdue', 'spend', 'documents', 'whatsapp']
LABEL = {'morning': 'Morning brief', 'overdue': 'Overdue tasks',
         'spend': 'Budget alerts', 'documents': 'Missing expense documents', 'whatsapp': 'WhatsApp alerts'}


class PreferenceIn(BaseModel):
    key: AlertKey
    action: Literal['snooze', 'off', 'on']


def _instant(value):
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def preferences(db, user_id):
    return {row.key: row for row in db.scalars(select(ChatAlertPreference)
                                               .where(ChatAlertPreference.user_id == user_id))}


def active(rows, key, moment):
    row = rows.get(key)
    if row is None:
        return key != 'whatsapp'
    return not row.disabled and (row.snoozed_until is None or _instant(row.snoozed_until) <= moment)


def _finance_alerts(db, user, today):
    allowed = visible_project_ids(db, user)
    from .project_budget import budget_position

    projects = select(Project).where(Project.deleted_at.is_(None))
    if allowed is not None:
        projects = projects.where(Project.id.in_(allowed))
    totals = portfolio_totals(db)[0]
    # Same rule as the Budget screen: known costs (posted plus still on order) above the approved budget.
    over = [p.name for p in db.scalars(projects.order_by(Project.name))
            if budget_position(p, totals.get(p.id, {}).get('known_costs_paise', 0))['over_budget']]
    start = (today - timedelta(days=30)).isoformat()
    missing = (select(func.count()).select_from(FinanceExpense).join(GLJournal, GLJournal.id == FinanceExpense.journal_id)
               .where(GLJournal.status == 'posted', FinanceExpense.date >= start, FinanceExpense.date <= today.isoformat(),
                      FinanceExpense.receipt_id.is_(None),
                      ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists(),
                      ~select(FinanceAttachment.id).where(FinanceAttachment.target_kind == 'expense',
                                                         FinanceAttachment.target_id == FinanceExpense.id).exists(),
                      ~select(RecordAttachment.id).where(RecordAttachment.kind == 'expense',
                                                        RecordAttachment.record_id == FinanceExpense.id).exists()))
    if allowed is not None:
        missing = missing.where(FinanceExpense.project_id.in_(allowed))
    return over, db.scalar(missing) or 0


def cards_for(db, user, today, rows):
    moment = now()
    todos = rhythm.person_todos(db, user, today)
    result = []

    def add(key, text, view):
        if text and active(rows, key, moment):
            result.append({'key': key, 'title': LABEL[key], 'text': text, 'view': view})

    if active(rows, 'morning', moment) and user.role != 'viewer':
        from .mywork_routes import build_brief_for_user
        brief = build_brief_for_user(db, user, today=today, hour=rhythm_core.MORNING_HOUR, allow_ai=False)
        add('morning', brief['text'], 'mywork')
    overdue = [item for item in todos if item['reason'] == 'overdue']
    if overdue:
        add('overdue', '\n'.join(rhythm_core.item_line(item) for item in overdue[:8]), 'tasks')
    if user.role in FINANCE_READ and any(active(rows, key, moment) for key in ('spend', 'documents')):
        over, missing = _finance_alerts(db, user, today)
        if over:
            add('spend', 'Posted expenses exceed approved budgets for ' + ', '.join(over[:8]) + '.', 'books')
        if missing:
            add('documents', f'{missing} posted expense' + ('' if missing == 1 else 's')
                + ' from the past 30 days have no receipt or supporting document.', 'books')
    return result


def _approved_leave_conflicts(db, user, today):
    """Recompute the owner-only preview from approved dates and visible project tasks."""
    from .access import person_keys, task_visible
    from .db import Task
    from .roles import ADMIN_ONLY
    from .validators import day_or_none
    from .work_mgmt_models import LeaveRequest
    from .work_rules_core import CLOSED_TASK_STATUSES

    if user.role not in ADMIN_ONLY or os.getenv('STUDIOOS_CHAT_LEAVE_CONFLICTS', '').strip().lower() not in {'1', 'true'}:
        return None
    if settings_catalog.value('chat_leave_preview_paused', db):
        return None
    end = today + timedelta(days=29)
    allowed = visible_project_ids(db, user)
    people = {}
    for person in db.scalars(select(User).where(User.active.is_(True))):
        for key in person_keys(person):
            people.setdefault(key, []).append(person.id)
    leave_by_person = {}
    for leave in db.scalars(select(LeaveRequest).where(
            LeaveRequest.status == 'approved', LeaveRequest.from_date <= end.isoformat(),
            LeaveRequest.to_date >= today.isoformat())):
        start, finish = day_or_none(leave.from_date), day_or_none(leave.to_date)
        if start and finish and start <= finish:
            leave_by_person.setdefault(leave.user_id, []).append((start, finish))
    if not leave_by_person:
        return None
    query = (select(Task, Project.name).join(Project, Task.project_id == Project.id)
             .where(Task.deleted_at.is_(None), Project.deleted_at.is_(None),
                    Task.status.not_in(CLOSED_TASK_STATUSES), Task.due_date >= today.isoformat(),
                    Task.due_date <= end.isoformat()).order_by(Task.due_date, Task.id))
    if allowed is not None:
        query = query.where(Task.project_id.in_(allowed))
    lines = []
    for task, project_name in db.execute(query):
        owners = people.get(str(task.assignee or '').strip().lower(), [])
        due = day_or_none(task.due_date)
        if len(owners) != 1 or not due or not task_visible(user, allowed, task):
            continue
        overlapping = sorted({(start, finish) for start, finish in leave_by_person.get(owners[0], [])
                              if start <= due <= finish})
        if overlapping:
            dates = ', '.join(f'{start.isoformat()} to {finish.isoformat()}' if start != finish else start.isoformat()
                              for start, finish in overlapping)
            lines.append(f'{task.title} ({project_name}) · due {due.isoformat()} · approved leave {dates}')
    if not lines:
        return None
    remaining = len(lines) - 8
    text = '\n'.join(lines[:8])
    if remaining > 0:
        text += f'\n{remaining} more. Open Tasks to review.'
    return {'key': 'approved_leave_conflicts', 'title': 'Tasks due during approved leave',
            'text': text, 'view': 'tasks', 'read_only': True}


def _declared_blocker_names(note):
    """Recognize an explicit Blocked: <task title> line. Leave free prose as evidence only."""
    names = set()
    for line in str(note or '').splitlines():
        prefix, sep, detail = line.strip().partition(':')
        if sep and prefix.casefold() == 'blocked' and detail.strip():
            names.add(' '.join(detail.casefold().split()))
    return names


def _site_blocker_preview(db, user, today):
    """Show only recent, open dependencies called out in a project's latest saved site report."""
    from .access import task_visible
    from .db import SiteReport, Task
    from .roles import ADMIN_ONLY
    from .validators import day_or_none
    from .work_rules import active_links

    if user.role not in ADMIN_ONLY or os.getenv('STUDIOOS_CHAT_SITE_BLOCKERS', '').strip().lower() not in {'1', 'true'}:
        return None
    if settings_catalog.value('chat_site_preview_paused', db):
        return None
    allowed = visible_project_ids(db, user)
    start, end = today - timedelta(days=6), today + timedelta(days=29)
    query = (select(SiteReport, Project.name).join(Project, SiteReport.project_id == Project.id)
             .where(SiteReport.deleted_at.is_(None), Project.deleted_at.is_(None),
                    SiteReport.report_date >= start.isoformat(), SiteReport.report_date <= today.isoformat())
             .order_by(SiteReport.report_date.desc(), SiteReport.id.desc()).limit(100))
    if allowed is not None:
        query = query.where(SiteReport.project_id.in_(allowed))
    latest = {}
    for report, project_name in db.execute(query):
        latest.setdefault(report.project_id, (report, project_name))
    blocked_projects = {}
    for project_id, (report, name) in latest.items():
        declared = _declared_blocker_names(report.note)
        if declared:
            blocked_projects[project_id] = (report, name, declared)
    if not blocked_projects:
        return None
    tasks = {t.id: t for t in db.scalars(select(Task).where(Task.project_id.in_(blocked_projects),
                                                           Task.deleted_at.is_(None)))
             if task_visible(user, allowed, t)}
    statuses = {tid: task.status for tid, task in tasks.items()}
    links = active_links(db, tasks)
    lines = []
    for tid, task in sorted(tasks.items(), key=lambda item: (item[1].due_date or '', item[0])):
        due = day_or_none(task.due_date)
        if not due or not today <= due <= end or task.status in rhythm_core.CLOSED:
            continue
        report, project_name, declared = blocked_projects[task.project_id]
        for before in rhythm_core.open_blockers(tid, links, statuses):
            predecessor = tasks.get(before)
            if (predecessor is not None and predecessor.project_id == task.project_id
                    and ' '.join(predecessor.title.casefold().split()) in declared):
                lines.append(f'{project_name} · {task.title} due {due.isoformat()} · '
                             f'{predecessor.title} flagged in site report #{report.id} ({report.report_date})')
                if len(lines) == 8:
                    break
        if len(lines) == 8:
            break
    if not lines:
        return None
    return {'key': 'site_blocker_preview', 'title': 'Possible blockers from site reports',
            'text': '\n'.join(lines), 'view': 'tasks', 'read_only': True}


@router.get('/api/chat/alerts')
def chat_alerts(user: User = Depends(current_user), db=Depends(get_db)):
    rows = preferences(db, user.id)
    moment = now()
    today = local_today()
    keys = LABEL if user.role in FINANCE_READ else {key: LABEL[key] for key in ('morning', 'overdue', 'whatsapp')}
    alerts = cards_for(db, user, today, rows)
    from .chat_briefing import card as scheduled_brief
    from . import chat_automations
    previews = (scheduled_brief,) if chat_automations.server_enabled() else (
        _approved_leave_conflicts, _site_blocker_preview, scheduled_brief)
    for preview in previews:
        card = preview(db, user, today)
        if card:
            if preview is scheduled_brief:
                if not active(rows, 'morning', moment):
                    continue
                alerts = [row for row in alerts if row['key'] != 'morning']
            alerts.append(card)
    for card in chat_automations.cards(db, user, today):
        if card['key'] in ('ask_auto_staff', 'ask_auto_site', 'ask_auto_finance'):
            if not active(rows, 'morning', moment):
                continue
            alerts = [a for a in alerts if a['key'] != 'morning']
        if not any(a['key'] == card['key'] for a in alerts):
            alerts.append(card)
    return {'date': today.isoformat(), 'alerts': alerts,
            'preferences': [{'key': key, 'label': label,
                             'enabled': (not rows[key].disabled if key in rows else key != 'whatsapp'),
                             'snoozed': key in rows and not rows[key].disabled and not active(rows, key, moment)}
                            for key, label in keys.items()]}


@router.post('/api/chat/alerts')
def set_chat_alert(value: PreferenceIn, user: User = Depends(current_user), db=Depends(get_db)):
    if value.key in ('spend', 'documents') and user.role not in FINANCE_READ:
        raise HTTPException(403, 'Financial access is required for this alert.')
    if value.key == 'whatsapp' and value.action == 'snooze':
        raise HTTPException(422, 'Turn WhatsApp alerts on or off.')
    columns = {'disabled': value.action == 'off',
               'snoozed_until': now() + timedelta(days=1) if value.action == 'snooze' else None}
    insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    stmt = insert(ChatAlertPreference).values(user_id=user.id, key=value.key, **columns)
    db.execute(stmt.on_conflict_do_update(index_elements=['user_id', 'key'], set_=columns))
    db.commit()
    return chat_alerts(user, db)


WHATSAPP_TEXT = 'You have updates in StudioOS. Open Chat to see them.'


def _webhook():
    url = os.getenv('STUDIOOS_CHAT_WHATSAPP_WEBHOOK_URL', '').strip()
    token = os.getenv('STUDIOOS_CHAT_WHATSAPP_WEBHOOK_TOKEN', '').strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or not token:
        return None
    return url, token


def _send_ping(phone, destination):
    from .portal_sender import _NoRedirect

    url, token = destination
    body = json.dumps({'to': phone, 'via': 'whatsapp', 'text': WHATSAPP_TEXT}).encode()
    request = Request(url, data=body, method='POST',
                      headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
    with build_opener(_NoRedirect).open(request, timeout=8) as response:
        return 200 <= response.status < 300


def deliver_whatsapp(today, *, sender=None):
    """Send at most one generic ping per person per day after an explicit opt-in."""
    from .data_safety import environment
    from .improve_wiring import _contacts

    destination = None
    if sender is None:
        destination = _webhook()
        if environment() != 'production' or destination is None:
            return 0
        sender = _send_ping
    with SessionLocal() as db:
        members = db.scalars(select(User).join(ChatAlertPreference, ChatAlertPreference.user_id == User.id)
                             .where(User.active.is_(True), ChatAlertPreference.key == 'whatsapp',
                                    ChatAlertPreference.disabled.is_(False))).all()
        if not members:
            return 0
        contacts = _contacts(db)
        sent = 0
        for user in members:
            phone = contacts.get(user.id, {}).get('whatsapp')
            prefs = preferences(db, user.id)
            if not phone or not active(prefs, 'whatsapp', now()) or not cards_for(db, user, today, prefs):
                continue
            insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
            stmt = insert(SummaryDelivery).values(summary_key='rhythm_whatsapp', user_id=user.id, period=today.isoformat(),
                                                  text=WHATSAPP_TEXT, channels={'whatsapp': 'requested'})
            claimed = db.scalar(stmt.on_conflict_do_nothing(index_elements=['summary_key', 'user_id', 'period'])
                                .returning(SummaryDelivery.id))
            db.commit()  # Claim first: retries must not message the same number twice.
            if claimed is None:
                continue
            try:
                sent += int(bool(sender(phone, destination)))
            except (OSError, ValueError):
                continue
        return sent
