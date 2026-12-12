"""Email notices: the same notices as the bell and phone alerts, also sent by email to people who want them.

How it works, in plain words: StudioOS already makes notices (a task given to you, tasks due today, an invoice past due,
a draft waiting for approval and so on; see task_notices.py and business_notices.py). Each person picks which of their
own notices should also come by email:
  off        no email
  important  only Needs-action and Urgent notices (the default)
  all        every notice
Email goes through the firm's own mail server, set up once with the STUDIOOS_SMTP_* settings that already exist for
emailed summaries (host, port, user, password, from address). There are no keys in the code, and no paid service is needed.
Without those settings email is reported as "not set up" and notices stay in the bell list and on phones.

Rules every email keeps:
- It goes only to the person the notice is for, at the email saved on their StudioOS account.
- Quiet hours apply: a notice held until the morning is emailed in the morning.
- Amounts never reach someone who may not see them: if the notice's details hold an amount and the person's role is not
  in AMOUNT_ROLES (roles.py), the details are left out and the email says to open StudioOS. Titles never hold amounts.
- A notice is emailed at most once. A notice older than a day is never emailed late.
- During tests nothing is sent: every email goes to OUTBOX in memory.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
from email.headerregistry import Address

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import notification_core as core
from .db import NotificationEmail, NotificationEmailChoice, NotificationEvent, User, now
from .roles import AMOUNT_ROLES

log = logging.getLogger('studioos.email')

MODES = ('off', 'important', 'all')
DEFAULT_MODE = 'important'
MODE_LABELS = {'off': 'No email', 'important': 'Only things that need me', 'all': 'Every notice'}
IMPORTANT = ('needs_action', 'urgent')
BATCH = 200
LATEST = dt.timedelta(hours=24)

OUTBOX: list[dict] = []   # filled only while tests run; nothing leaves the machine

_EMAIL = re.compile(r'^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;".]+$')


class MemorySender:
    """Keeps emails in OUTBOX instead of sending them. Used by every test."""

    def configured(self) -> bool:
        return True

    def send(self, to: str, subject: str, text: str) -> None:
        OUTBOX.append({'to': to, 'subject': subject, 'text': text})


def _testing() -> bool:
    return 'PYTEST_CURRENT_TEST' in os.environ


def sender():
    """The mail sender to use: the firm's mail server, or the in-memory outbox while tests run."""
    if _testing():
        return MemorySender()
    from .improve_core import SmtpSender
    return SmtpSender()


def configured(mail=None) -> bool:
    return (mail or sender()).configured()


def address_ok(email: str | None) -> bool:
    text = (email or '').strip()
    return bool(text) and len(text) <= 200 and bool(_EMAIL.match(text))


def mode_for(db: Session, user_id: int) -> str:
    row = db.get(NotificationEmailChoice, user_id)
    return row.mode if row is not None and row.mode in MODES else DEFAULT_MODE


def set_mode(db: Session, user: User, mode: str) -> dict:
    if mode not in MODES:
        raise ValueError('Choose No email, Only things that need me, or Every notice.')
    row = db.get(NotificationEmailChoice, user.id)
    if row is None:
        db.add(NotificationEmailChoice(user_id=user.id, mode=mode, updated_at=now()))
    else:
        row.mode, row.updated_at = mode, now()
    db.flush()
    return status_for(db, user)


def status_for(db: Session, user: User, mail=None) -> dict:
    """What the bell panel needs: is email set up on this StudioOS, does this person have an email address, their choice."""
    return {'configured': configured(mail), 'has_email': address_ok(user.email), 'mode': mode_for(db, user.id),
            'modes': [{'id': m, 'label': MODE_LABELS[m]} for m in MODES]}


def wants(mode: str, urgency: str) -> bool:
    if mode == 'all':
        return True
    if mode == 'important':
        return urgency in IMPORTANT
    return False


def app_url() -> str:
    """The staff address people open, for example https://app.sensestudios.in (STUDIOOS_APP_URL). Empty when not set."""
    url = os.getenv('STUDIOOS_APP_URL', '').strip().rstrip('/')
    return url if re.fullmatch(r'https?://[A-Za-z0-9.-]+(?::\d{1,5})?', url) else ''


def details_for(user: User, body: str) -> str:
    """The notice's details as this person may read them in an email: amounts only for roles that may see amounts."""
    text = (body or '').strip()
    if text and user.role not in AMOUNT_ROLES and core.has_amount(text):
        return ''
    return text


def compose(event: NotificationEvent, user: User) -> tuple[str, str]:
    """(subject, plain text) for one notice. Plain text only: nothing in the email runs or loads from elsewhere."""
    subject = f'StudioOS: {event.title}'
    lines = [f'Hello {user.display_name or user.username},', '', event.title]
    details = details_for(user, event.body)
    if details:
        lines += ['', details]
    elif (event.body or '').strip():
        lines += ['', 'Open StudioOS to see the details.']
    base = app_url()
    link = event.link if (event.link or '').startswith('/') and not (event.link or '').startswith('//') else '/'
    lines += ['', f'Open StudioOS: {base}{link}' if base else 'Open StudioOS to see it.']
    lines += ['', '--', 'You get this email because of your StudioOS notice settings. '
              'To change them, open StudioOS, tap the bell, and choose under "Email me".']
    return subject, '\n'.join(lines)


def _record(db: Session, event_id: int, when: dt.datetime, sent: bool, outcome: str) -> None:
    db.add(NotificationEmail(event_id=event_id, handled_at=when, sent=sent, outcome=outcome[:40]))


def deliver_due(db: Session, mail=None, at: dt.datetime | None = None) -> int:
    """Email every due notice that its person wants by email and that has not been looked at yet. Returns how many were sent.
    Called by the scheduler every pass, so notices held for quiet hours go out when quiet hours end. Commits."""
    mail = mail or sender()
    if not mail.configured():
        return 0
    when = at or now()
    done = select(NotificationEmail.event_id)
    events = db.scalars(select(NotificationEvent).where(
        NotificationEvent.deliver_at <= when, NotificationEvent.deliver_at >= when - LATEST,
        NotificationEvent.kind != 'test', NotificationEvent.id.not_in(done))
        .order_by(NotificationEvent.id).limit(BATCH)).all()
    sent = 0
    for event in events:
        user = db.get(User, event.recipient_id)
        if user is None or not user.active:
            _record(db, event.id, when, False, 'person not active')
            continue
        if not wants(mode_for(db, user.id), event.urgency):
            _record(db, event.id, when, False, 'not wanted by email')
            continue
        if not address_ok(user.email):
            _record(db, event.id, when, False, 'no email address')
            continue
        subject, text = compose(event, user)
        try:
            mail.send(Address(addr_spec=user.email.strip()).addr_spec, subject, text)
        except Exception:   # one bad address or a mail server hiccup must not stop the others
            log.warning('StudioOS could not email notice %s', event.id)
            _record(db, event.id, when, False, 'could not send')
            continue
        _record(db, event.id, when, True, 'sent')
        sent += 1
    db.commit()
    return sent


def send_test(user: User, mail=None) -> None:
    """Send this person a test email at their own address, so they can see that email reaches them."""
    mail = mail or sender()
    if not mail.configured():
        raise LookupError('Email is not set up on this StudioOS yet. Ask the owner to add the mail server settings (see RUNBOOK).')
    if not address_ok(user.email):
        raise ValueError('Add your email address to your StudioOS profile first.')
    base = app_url()
    mail.send(user.email.strip(), 'StudioOS: test email',
              f'Hello {user.display_name or user.username},\n\nEmail notices from StudioOS reach you.'
              + (f'\n\nOpen StudioOS: {base}/' if base else ''))
