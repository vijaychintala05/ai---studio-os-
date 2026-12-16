"""A gated, in-app owner briefing using the existing scheduler and unique delivery key.

Only a marker is stored. Current facts are rebuilt when the current reviewer opens Ask Studio.
This job has no provider, messaging, or business-write path.
"""
from datetime import date
import os

from sqlalchemy import select

from . import settings_catalog as settings
from .db import JobRun, SessionLocal, SummaryDelivery, User, now
from .roles import ADMIN_ONLY

JOB = 'ask_studio_brief'
DELIVERY_KEY = 'ask_studio_brief_v1'
MARKER_TEXT = 'Open Ask Studio for today’s current owner briefing.'


def _server_enabled():
    return os.getenv('STUDIOOS_CHAT_SCHEDULED_BRIEF', '').strip().lower() in {'1', 'true'}


def _owner(db):
    ident = settings.value('chat_brief_owner_id', db)
    user = db.get(User, ident) if ident else None
    return user if user and user.active and user.role in ADMIN_ONLY else None


def _ready(db):
    from . import ai_turns
    return _server_enabled() and ai_turns.enabled() and not settings.value('chat_brief_paused', db)


def _history(db, limit=7):
    return db.scalars(select(JobRun).where(JobRun.job == JOB).order_by(JobRun.id.desc()).limit(limit)).all()


def _period(day):
    return f'v1:{day.isoformat()}'


def schedule_due(db, local_now):
    """The existing scheduler already holds its lease. At most one automatic attempt per studio day."""
    if not _ready(db) or local_now.hour < settings.value('chat_brief_hour', db) or _owner(db) is None:
        return False
    return db.scalar(select(JobRun.id).where(
        JobRun.job == JOB, JobRun.detail == _period(local_now.date())).limit(1)) is None


def _has_delivery(db, user_id, today):
    return db.scalar(select(SummaryDelivery.id).where(SummaryDelivery.summary_key == DELIVERY_KEY,
                     SummaryDelivery.user_id == user_id, SummaryDelivery.period == today.isoformat())) is not None


def _insert_delivery(db, user_id, today, *, key=DELIVERY_KEY, marker=MARKER_TEXT):
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    insert = pg_insert if db.get_bind().dialect.name == 'postgresql' else sqlite_insert
    stmt = insert(SummaryDelivery).values(summary_key=key, user_id=user_id,
        period=today.isoformat(), text=marker, channels={'in_app': 'kept'})
    # PostgreSQL drivers need not report an accurate rowcount for INSERT.
    # RETURNING yields one ID only for the worker that claimed this delivery.
    claim = stmt.on_conflict_do_nothing(index_elements=['summary_key', 'user_id', 'period'])
    return db.scalar(claim.returning(SummaryDelivery.id)) is not None


def run(today, *, requested_by=None):
    """Safely retry only this in-app job, never a rhythm job with external delivery."""
    with SessionLocal() as db:
        db.info['write_source'] = 'job:' + JOB
        if not _ready(db):
            return {'job': JOB, 'outcome': 'paused'}
        owner = _owner(db)
        if not owner or (requested_by is not None and owner.id != requested_by):
            return {'job': JOB, 'outcome': 'reviewer_unavailable'}
        try:
            if not _insert_delivery(db, owner.id, today):
                db.rollback()
                return {'job': JOB, 'outcome': 'already_prepared'}
            db.add(JobRun(job=JOB, finished_at=now(), outcome='ok', detail=_period(today)))
            db.commit()
        except Exception:
            db.rollback()
            # Do not retain payloads, prompts, usernames, or exception text in job history.
            db.add(JobRun(job=JOB, finished_at=now(), outcome='failed', detail=_period(today)))
            db.commit()
            return {'job': JOB, 'outcome': 'failed'}
        return {'job': JOB, 'outcome': 'ok'}


def card(db, user, today):
    if user.role not in ADMIN_ONLY or not user.active or not _ready(db):
        return None
    owner = _owner(db)
    if not owner or owner.id != user.id or not _has_delivery(db, user.id, today):
        return None
    from .mywork_routes import build_brief_for_user
    brief = build_brief_for_user(db, user, today=today, hour=settings.value('chat_brief_hour', db), allow_ai=False)
    return {'key': 'scheduled_owner_brief', 'title': 'Scheduled owner briefing', 'read_only': True,
            'view': 'mywork', 'text': brief['text']}


def admin_status(db, user, today: date):
    from . import chat_automations
    owner = _owner(db) if _server_enabled() or chat_automations.enabled() else None
    ready = _ready(db)
    return {'job': JOB, 'server_enabled': _server_enabled(), 'paused': not ready,
            'reviewer': (owner.display_name or owner.username) if owner else None,
            'hour': settings.value('chat_brief_hour', db),
            'can_retry': bool(ready and owner and owner.id == user.id and not _has_delivery(db, user.id, today)),
            'runs': [{'on': row.detail.removeprefix('v1:'), 'outcome': row.outcome} for row in _history(db)]}
