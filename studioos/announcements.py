"""Messages the Admin sends to everyone at once: who gets one, sending it, who has read it, reminding and recalling.

Only the Admin may send (owner decision, 4 Dec 2026). A normal message also goes to phones but waits for quiet hours; an
urgent one does not wait. The title shows on a lock screen, so the shared title rule (no amounts) applies to it.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import notifications
from .announcement_models import Announcement, AnnouncementAck
from .db import NotificationEvent, NotificationRead, Project, ProjectMember, User, add_audit, now
from .people_models import PersonProfile
from .roles import ALL_ROLES
from .time_rules import studio_today, studio_zone

NORMAL_PER_DAY = 3           # so people do not start to ignore them; urgent messages are not limited, only recorded
URGENCIES = ('normal', 'urgent')
AUDIENCES = ('all', 'role', 'project', 'people')
LATEST_DAYS = 90


class TooMany(ValueError):
    pass


def kinds(announcement_id: int) -> tuple[str, str]:
    return f'announce:{announcement_id}', f'announce_again:{announcement_id}'


def _aware(value):
    return value if value is None or value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def audience_ids(db: Session, audience: dict, sender_id: int | None = None) -> list[int]:
    """The active people a message is for, worked out when it is sent."""
    kind = audience.get('kind')
    q = select(User.id).where(User.active.is_(True))
    if kind == 'role':
        q = q.where(User.role == audience.get('role'))
    elif kind == 'project':
        q = q.where(User.id.in_(select(ProjectMember.user_id).where(ProjectMember.project_id == audience.get('project_id'))))
    elif kind == 'people':
        q = q.where(User.id.in_(audience.get('user_ids') or [-1]))
    elif kind != 'all':
        return []
    if kind != 'people':                       # a group message is for the others; someone who left the firm is not part of a group
        q = q.where(User.id.not_in(select(PersonProfile.user_id).where(PersonProfile.status == 'exited')))
        if sender_id is not None:
            q = q.where(User.id != sender_id)
    return list(db.scalars(q.order_by(User.id)))


def clean_audience(db: Session, audience: dict) -> dict:
    kind = audience.get('kind')
    if kind not in AUDIENCES:
        raise ValueError('Choose who the message is for')
    if kind == 'role':
        if audience.get('role') not in ALL_ROLES:
            raise ValueError('Choose a role')
        out = {'kind': kind, 'role': audience['role']}
    elif kind == 'project':
        project = db.get(Project, audience['project_id']) if type(audience.get('project_id')) is int else None
        if project is None or project.deleted_at is not None:
            raise ValueError('Choose a project')
        out = {'kind': kind, 'project_id': project.id}
    elif kind == 'people':
        ids = audience.get('user_ids')
        if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
            raise ValueError('Choose at least one person')
        out = {'kind': kind, 'user_ids': sorted(set(ids))}
    else:
        out = {'kind': kind}
    if not audience_ids(db, out):
        raise ValueError('Nobody with an active login matches that choice')
    return out


def create(db: Session, sender: User, *, request_key: str, title: str, body: str, urgency: str, audience: dict,
           needs_ack: bool, pin_until: dt.date | None, send_at: dt.datetime | None) -> Announcement:
    """Save a message and, unless it is for later, send it. The caller commits."""
    from . import notification_core as core
    done = db.scalar(select(Announcement).where(Announcement.request_key == request_key))
    if done is not None:
        if done.created_by_id != sender.id:
            raise ValueError('Reload the page and try again')
        return done
    title, body = title.strip(), body.strip()
    problems = core.lock_screen_title_problems(title)
    if problems:
        raise ValueError(' '.join(problems))
    if not body:
        raise ValueError('Write the message')
    if urgency not in URGENCIES:
        raise ValueError('A message is normal or urgent')
    audience = clean_audience(db, audience)
    when, today = now(), studio_today()
    if send_at is not None:
        send_at = (send_at if send_at.tzinfo else send_at.replace(tzinfo=studio_zone())).astimezone(dt.timezone.utc)
        if send_at <= when:
            raise ValueError('Choose a time that has not passed, or send it now')
        if send_at > when + dt.timedelta(days=LATEST_DAYS):
            raise ValueError(f'A message can be planned up to {LATEST_DAYS} days ahead')
    if pin_until is not None and pin_until < (send_at or when).astimezone(studio_zone()).date():
        raise ValueError('The last day to keep it on Home is before it is sent')
    if urgency == 'normal':
        day = (send_at or when).astimezone(studio_zone()).date()
        start = dt.datetime.combine(day, dt.time(), studio_zone()).astimezone(dt.timezone.utc)
        used = db.scalar(select(func.count(Announcement.id)).where(
            Announcement.urgency == 'normal', Announcement.send_at >= start, Announcement.send_at < start + dt.timedelta(days=1),
            ~(Announcement.recalled_at.is_not(None) & Announcement.sent_at.is_(None)))) or 0
        if used >= NORMAL_PER_DAY:
            raise TooMany(f'{NORMAL_PER_DAY} messages already go out that day. Choose another day, or mark it urgent if it cannot wait')
    row = Announcement(request_key=request_key, title=title, body=body, urgency=urgency, audience=audience, needs_ack=needs_ack,
                       pin_until=pin_until.isoformat() if pin_until else None, send_at=send_at or when, created_by_id=sender.id)
    db.add(row)
    db.flush()
    planned = f' for {send_at.astimezone(studio_zone()):%d %b %Y %H:%M}' if send_at else ''
    add_audit(db, 'announcement_created', 'announcement', row.id, f'"{title}" ({urgency}){planned or ", sent now"}', actor=sender.username)
    if send_at is None:
        dispatch(db, row, when)
    return row


def dispatch(db: Session, row: Announcement, when: dt.datetime | None = None) -> int:
    when = when or now()
    ids = notifications.send(db, audience_ids(db, row.audience, row.created_by_id), kind=kinds(row.id)[0], urgency=row.urgency, title=row.title,
                             body=row.body, link='/', created_by_id=row.created_by_id, at=when, phone=True)
    row.sent_at = when
    db.flush()
    return len(ids)


def send_due(db: Session, when: dt.datetime | None = None) -> int:
    """Send the planned messages whose time has come. Called by the scheduler; the caller commits."""
    when = when or now()
    rows = db.scalars(select(Announcement).where(Announcement.sent_at.is_(None), Announcement.recalled_at.is_(None),
                                                 Announcement.send_at <= when).order_by(Announcement.id)).all()
    return sum(dispatch(db, row, when) for row in rows)


def _reached(db: Session, row: Announcement) -> dict[int, dict]:
    """{person: {'read', 'got_it'}} for everyone the message was sent to."""
    events = db.scalars(select(NotificationEvent).where(NotificationEvent.kind.in_(kinds(row.id)))).all()
    read = set(db.scalars(select(NotificationRead.event_id).where(NotificationRead.event_id.in_([e.id for e in events] or [-1]))))
    acks = set(db.scalars(select(AnnouncementAck.user_id).where(AnnouncementAck.announcement_id == row.id)))
    out = {}
    for e in events:
        state = out.setdefault(e.recipient_id, {'read': False, 'got_it': e.recipient_id in acks})
        state['read'] = state['read'] or e.id in read or state['got_it']
    return out


def sent_list(db: Session, limit: int = 30) -> list[dict]:
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User))}
    out = []
    for row in db.scalars(select(Announcement).order_by(Announcement.id.desc()).limit(limit)):
        people = [{'id': uid, 'name': names.get(uid, ''), **state} for uid, state in _reached(db, row).items()]
        out.append({'id': row.id, 'title': row.title, 'body': row.body, 'urgency': row.urgency, 'needs_ack': row.needs_ack,
                    'pin_until': row.pin_until, 'by': names.get(row.created_by_id, ''),
                    'send_at': _aware(row.send_at).isoformat(), 'reminded': row.reminded_at is not None,
                    'state': 'recalled' if row.recalled_at else 'sent' if row.sent_at else 'planned',
                    'people': sorted(people, key=lambda p: (p['read'], p['name'].casefold()))})
    return out


def remind(db: Session, row: Announcement, sender: User) -> int:
    """One reminder to the people who have not read it. The caller commits."""
    if row.sent_at is None or row.recalled_at is not None:
        raise ValueError('Only a message that was sent can be reminded about')
    if row.reminded_at is not None:
        raise ValueError('A reminder was already sent for this message')
    waiting = [uid for uid, state in _reached(db, row).items() if not state['read']]
    if not waiting:
        raise ValueError('Everyone has read it')
    ids = notifications.send(db, waiting, kind=kinds(row.id)[1], urgency=row.urgency, title='A message is waiting for you to read',
                             body=f'{row.title}\n{row.body}'[:4000], link='/', created_by_id=sender.id, phone=True)
    row.reminded_at = now()
    add_audit(db, 'announcement_reminded', 'announcement', row.id, f'Reminder to {len(ids)} people', actor=sender.username)
    return len(ids)


def recall(db: Session, row: Announcement, sender: User) -> None:
    """Take a message back: it leaves everyone's bell and Home. An alert already shown on a phone cannot be unsent."""
    if row.recalled_at is None:
        row.recalled_at = now()
        add_audit(db, 'announcement_recalled', 'announcement', row.id, f'"{row.title}" recalled', actor=sender.username)


def recalled_kinds(db: Session) -> list[str]:
    return [k for i in db.scalars(select(Announcement.id).where(Announcement.recalled_at.is_not(None))) for k in kinds(i)]


def _mine(db: Session, user: User, row: Announcement | None, when: dt.datetime) -> bool:
    return row is not None and row.recalled_at is None and db.scalar(select(NotificationEvent.id).where(
        NotificationEvent.recipient_id == user.id, NotificationEvent.kind == kinds(row.id)[0],
        NotificationEvent.deliver_at <= when).limit(1)) is not None


def on_home(db: Session, user: User) -> list[dict]:
    """The messages to show above Home for this person: kept there by the sender or waiting for "Got it"."""
    when, today = now(), studio_today().isoformat()
    acked = select(AnnouncementAck.announcement_id).where(AnnouncementAck.user_id == user.id)
    rows = db.scalars(select(Announcement).where(
        Announcement.sent_at.is_not(None), Announcement.recalled_at.is_(None), Announcement.id.not_in(acked),
        (Announcement.pin_until >= today) | (Announcement.needs_ack.is_(True) & Announcement.pin_until.is_(None)))
        .order_by(Announcement.id.desc()).limit(20)).all()
    return [{'id': r.id, 'title': r.title, 'body': r.body, 'urgent': r.urgency == 'urgent'} for r in rows if _mine(db, user, r, when)]


def got_it(db: Session, user: User, row: Announcement | None) -> bool:
    """Record "Got it" once and mark the person's copy as read. False when the message is not theirs."""
    when = now()
    if not _mine(db, user, row, when):
        return False
    if db.get(AnnouncementAck, (row.id, user.id)) is None:
        db.add(AnnouncementAck(announcement_id=row.id, user_id=user.id, at=when))
    for event_id in db.scalars(select(NotificationEvent.id).where(NotificationEvent.recipient_id == user.id,
                                                                  NotificationEvent.kind.in_(kinds(row.id)))).all():
        notifications.mark_read(db, user, event_id)
    db.flush()
    return True
