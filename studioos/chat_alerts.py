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

from . import rhythm, rhythm_core, rhythm_summaries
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


@router.get('/api/chat/alerts')
def chat_alerts(user: User = Depends(current_user), db=Depends(get_db)):
    rows = preferences(db, user.id)
    moment = now()
    today = local_today()
    keys = LABEL if user.role in FINANCE_READ else {key: LABEL[key] for key in ('morning', 'overdue', 'whatsapp')}
    return {'date': today.isoformat(), 'alerts': cards_for(db, user, today, rows),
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
