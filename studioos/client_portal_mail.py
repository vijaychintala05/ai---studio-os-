"""A short email to a client when something waits for them on their portal: a file to look at, or a reply from the studio.

Rules this file keeps:
- Only people who may sign in to that project's portal, are switched on and have an email address, and only while the portal is on.
- The email names the project and what kind of thing waits. It never repeats a message or attaches a file: the client signs in to read it.
- Several things that happen together arrive as one email, at most one an hour, and nothing the client has already seen is sent.
- Nothing older than a day is ever emailed, so switching this on does not send old news.
- The owner can switch it off under All settings. It uses the client portal's own mail settings (portal_sender.py).
What was sent is written to the history (audit) with no message text, and that row is how a later pass knows what a client was told.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import portal_sender
from .client_portal_content import decision_state, visible_deliverables
from .client_portal_models import ClientChatMessage, ClientContact, ClientSession, ProjectPortal
from .client_portal_routes import portal_domain
from .db import Audit, Project, UniversalRecordRevision, add_audit, now
from .settings_catalog import value as setting

LATEST = dt.timedelta(hours=24)
GAP = dt.timedelta(hours=1)
SETTLE = dt.timedelta(minutes=2)       # let a studio finish typing before the first email
ACTION = 'portal_client_email'


def _utc(value: dt.datetime | None) -> dt.datetime:
    if value is None:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n)


def _address(portal: ProjectPortal) -> str:
    return f'https://{portal.slug}.{portal_domain()}'


def waiting_for(db: Session, project_id: int, since: dt.datetime) -> tuple[int, int, int, dt.datetime]:
    """(files waiting for an answer, other new files, replies from the studio) after ``since``, and when the newest one came."""
    replies = [_utc(at) for at in db.scalars(select(ClientChatMessage.created_at).where(
        ClientChatMessage.project_id == project_id, ClientChatMessage.sender_kind == 'staff')) if _utc(at) > since]
    ask = other = 0
    newest = max(replies, default=since)
    for rec in visible_deliverables(db, project_id):
        changed = _utc(db.scalar(select(func.max(UniversalRecordRevision.created_at)).where(UniversalRecordRevision.record_id == rec.id)) or rec.created_at)
        if changed <= since:
            continue
        state = decision_state(db, rec)
        if state is None:
            other += 1
        elif state['state'] == 'pending':
            ask += 1
        else:
            continue
        newest = max(newest, changed)
    return ask, other, len(replies), newest


def message(project: str, ask: int, other: int, replies: int, url: str) -> tuple[str, str]:
    lines = []
    if ask:
        lines.append(_plural(ask, 'A file is waiting for your answer.', '{} files are waiting for your answer.'))
    if other:
        lines.append(_plural(other, 'A new file is there for you.', '{} new files are there for you.'))
    if replies:
        lines.append(_plural(replies, 'Your design team sent you a message.', 'Your design team sent you {} messages.'))
    subject = f'{project}: ' + ('a file is waiting for your answer' if ask == 1 else 'files are waiting for your answer' if ask else
                                'a message from your design team' if replies else 'a new file for you')
    return subject, f'Hello,\n\nThere is something new on your page for {project}:\n\n' + '\n'.join(f'- {x}' for x in lines) + \
        f'\n\nOpen your page and sign in: {url}\n\nYou get this email because your studio shares this project with you.'


def send_due(db: Session, at: dt.datetime | None = None) -> int:
    """One scheduler pass. Returns how many emails were handed to the mail server. Commits."""
    if not portal_domain() or not portal_sender.can_mail() or not setting('portal_client_emails', db):
        return 0
    when, sent = _utc(at or now()), 0
    for portal in db.scalars(select(ProjectPortal).where(ProjectPortal.enabled.is_(True)).order_by(ProjectPortal.id)).all():
        project = db.get(Project, portal.project_id)
        if project is None or project.deleted_at is not None:
            continue
        for contact in db.scalars(select(ClientContact).where(ClientContact.project_id == project.id, ClientContact.active.is_(True),
                                                              ClientContact.email != '').order_by(ClientContact.id)).all():
            told = _utc(db.scalar(select(func.max(Audit.created_at)).where(
                Audit.action == ACTION, Audit.entity_type == 'client_contact', Audit.entity_id == contact.id)))
            if told > when - GAP:
                continue
            seen = _utc(db.scalar(select(func.max(ClientSession.last_seen_at)).where(ClientSession.contact_id == contact.id)))
            ask, other, replies, newest = waiting_for(db, project.id, max(told, seen, when - LATEST, _utc(contact.created_at)))
            if not (ask or other or replies) or newest > when - SETTLE:
                continue
            subject, text = message(project.name, ask, other, replies, _address(portal))
            if not portal_sender.send_mail(contact.email, subject, text):
                continue
            add_audit(db, ACTION, 'client_contact', contact.id, f'{contact.name} was emailed that something waits on the client portal', actor='portal')
            db.commit()
            sent += 1
    return sent
