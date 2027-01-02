"""v0.31 notification core (R1): send an in-app alert to people, list a person's inbox, mark read, set quiet hours.

Rules live in notification_core.py. This file only stores and reads.
Access: an inbox shows only events addressed to the signed-in person. A deep link inside an alert is
checked again by the record's own screen, so an alert never opens a record the person may not see.
"""
from __future__ import annotations

import datetime as dt

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import notification_core as core, web_push
from .db import NotificationEvent, NotificationPreference, NotificationRead, User, now


def quiet_hours_for(db: Session, user_id: int) -> tuple[int, int]:
    pref = db.get(NotificationPreference, user_id)
    if pref is None:
        return core.DEFAULT_QUIET_START, core.DEFAULT_QUIET_END
    return pref.quiet_start, pref.quiet_end


def send(db: Session, recipient_ids, *, kind: str, urgency: str, title: str, body: str = '', link: str = '',
         created_by_id: int | None = None, at: dt.datetime | None = None, push_ready: bool | None = None,
         phone: bool = False) -> list[int]:
    """Queue one event per active recipient. Returns the new event ids. The caller commits, then calls web_push.deliver_due(db).
    Needs-action and Urgent notices use phone alerts for anyone who turned them on; everything else stays in the inbox.
    phone=True sends a normal notice to phones too (a holiday, a message to everyone); it still waits for quiet hours."""
    problems = core.lock_screen_title_problems(title)
    if problems:
        raise ValueError(' '.join(problems))
    if urgency not in core.URGENCIES:
        raise ValueError(f'urgency must be one of {", ".join(core.URGENCIES)}')
    if len(body or '') > 4000:
        raise ValueError('Keep the message under 4000 characters.')
    when = at or now()
    ids = []
    for user_id in sorted(set(recipient_ids)):
        user = db.get(User, user_id)
        if user is None or not user.active:
            continue   # an inactive or unknown person never gets an alert
        start, end = quiet_hours_for(db, user_id)
        ready = web_push.ready_for(db, user_id) if push_ready is None else push_ready
        deliver_at, held = core.plan_delivery(urgency, when, start, end)
        event = NotificationEvent(recipient_id=user_id, kind=kind[:40], urgency=urgency, title=title.strip(),
                                  body=(body or '').strip(), link=(link or '')[:200],
                                  channel='push' if phone and ready else core.channel_for(urgency, ready), held=held,
                                  deliver_at=deliver_at, created_at=when, created_by_id=created_by_id)
        db.add(event)
        db.flush()
        ids.append(event.id)
    return ids


def still_wanted(db: Session):
    """SQL condition: the notice is not a copy of a message the Admin has taken back."""
    from .announcements import recalled_kinds
    return NotificationEvent.kind.not_in(recalled_kinds(db) or [''])


def inbox(db: Session, user: User, at: dt.datetime | None = None, limit: int = 100) -> dict:
    """Alerts for this person that are due now, newest first, with read state. Nothing for anyone else."""
    when = at or now()
    rows = db.scalars(select(NotificationEvent)
                      .where(NotificationEvent.recipient_id == user.id, NotificationEvent.deliver_at <= when, still_wanted(db))
                      .order_by(NotificationEvent.id.desc()).limit(limit)).all()
    read_ids = set(db.scalars(select(NotificationRead.event_id).where(NotificationRead.user_id == user.id)).all())
    items = [{'id': e.id, 'kind': e.kind, 'urgency': e.urgency, 'title': e.title, 'body': e.body, 'link': e.link,
              'held': e.held, 'at': e.deliver_at.isoformat(), 'read': e.id in read_ids} for e in rows]
    unread = sum(1 for i in items if not i['read'])
    return {'items': items, 'unread': unread}


def mark_read(db: Session, user: User, event_id: int, at: dt.datetime | None = None) -> dict:
    event = db.get(NotificationEvent, event_id)
    if event is None or event.recipient_id != user.id:
        raise HTTPException(404, 'Notice not found')   # same answer for "not yours" and "does not exist"
    exists = db.get(NotificationRead, (user.id, event_id))
    if exists is None:
        db.add(NotificationRead(user_id=user.id, event_id=event_id, read_at=at or now()))
        db.flush()
    return {'id': event_id, 'read': True}


def mark_all_read(db: Session, user: User) -> dict:
    """Every notice already delivered to this person. One that waits for quiet hours to end stays new."""
    when = now()
    seen = select(NotificationRead.event_id).where(NotificationRead.user_id == user.id)
    for ident in db.scalars(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id, NotificationEvent.deliver_at <= when,
                                                               NotificationEvent.id.not_in(seen))).all():
        db.add(NotificationRead(user_id=user.id, event_id=ident, read_at=when))
    db.flush()
    return {'read': True}


def set_quiet_hours(db: Session, user: User, start: int, end: int, at: dt.datetime | None = None) -> dict:
    try:
        core.check_quiet_hours(start, end)
    except ValueError as ex:
        raise HTTPException(400, str(ex)) from None
    pref = db.get(NotificationPreference, user.id)
    if pref is None:
        pref = NotificationPreference(user_id=user.id)
        db.add(pref)
    pref.quiet_start, pref.quiet_end, pref.updated_at = start, end, at or now()
    db.flush()
    return {'quiet_start': start, 'quiet_end': end}
