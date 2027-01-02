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
- Amounts never reach someone who may not see them: a notice's details are split into its items (task notices list
  their tasks separated by "; "), and any item that holds an amount is left out for a person whose role is not in
  AMOUNT_ROLES (roles.py); the email says how many more there are to see in StudioOS. Titles never hold amounts.
- Each email has a plain-text version and a card version (email_design.py), built from the same checked text.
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

    def send(self, to: str, subject: str, text: str, html: str | None = None, headers: dict | None = None,
             attachments: list | tuple = ()) -> None:
        OUTBOX.append({'to': to, 'subject': subject, 'text': text, 'html': html, 'headers': headers or {},
                       **({'attachments': list(attachments)} if attachments else {})})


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


def email_needed(user: User) -> bool:
    """Everyone needs a working email address on their account, so reminders can reach them. True until they have one."""
    return not address_ok(user.email)


def profile_needed(user: User) -> bool:
    """A person is asked to set up their profile until a phone number is saved on their account. The photo is optional."""
    return not (user.phone or '').strip()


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
    from .settings_catalog import saved_value
    saved = saved_value('app_url')
    url = (saved if saved else os.getenv('STUDIOOS_APP_URL', '')).strip().rstrip('/')
    return url if re.fullmatch(r'https?://[A-Za-z0-9.-]+(?::\d{1,5})?', url) else ''


_MORE = re.compile(r'^(.*\S)\s+and (\d+) more$')
SETTINGS_NOTE = ('You get this email because of your StudioOS notice settings. '
                 'To change them, open StudioOS, tap the bell, and choose under "Email me".')


def items_for(user: User, body: str) -> tuple[list[str], int, int]:
    """(items this person may read, items hidden because they hold an amount, items only counted in the notice).
    Task notices list their tasks as "a; b; c and 2 more"; any other notice is one item."""
    text = (body or '').strip()
    if not text:
        return [], 0, 0
    parts = [p.strip() for p in text.split('; ') if p.strip()]
    extra = 0
    found = _MORE.match(parts[-1]) if len(parts) > 1 else None   # only a list ends in "and N more"
    if found:
        parts[-1], extra = found.group(1), int(found.group(2))
    if user.role in AMOUNT_ROLES:
        return parts, 0, extra
    shown = [p for p in parts if not core.names_amount(p)]
    return shown, len(parts) - len(shown), extra



def _notes(shown: list[str], hidden: int, extra: int, had_body: bool) -> list[str]:
    if had_body and not shown:
        return ['Open StudioOS to see the details.']
    more = hidden + extra
    return [f'and {more} more in StudioOS'] if more else []


def _button(event: NotificationEvent) -> str:
    base = app_url()
    link = event.link if (event.link or '').startswith('/') and not (event.link or '').startswith('//') else '/'
    return f'{base}{link}' if base else ''


IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _local(when: dt.datetime | None) -> dt.datetime:
    when = when or now()
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    from .time_rules import studio_zone
    return when.astimezone(studio_zone())   # the one Studio time zone setting


def json_ld(data: dict) -> str:
    """A JSON-LD block that is safe inside HTML: <, > and & are written as \\u escapes, so nothing can end the block."""
    import json
    text = json.dumps(data, ensure_ascii=True, separators=(',', ':'))
    text = text.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return f'<script type="application/ld+json">{text}</script>'


def headers_for(event: NotificationEvent, tasks: list[dict]) -> dict:
    """Mail headers a program can filter on without reading the body. Values are ids and fixed words only."""
    from . import notice_details
    out = {'X-StudioOS-Notice': str(event.id), 'X-StudioOS-Type': notice_details.kind_of(event),
           'X-StudioOS-Urgency': event.urgency if event.urgency in ('normal', 'needs_action', 'urgent') else 'normal'}
    task_ids = [str(t['id']) for t in tasks if t.get('type', 'task') == 'task']
    records = [f'{t["type"]}:{t["id"]}' for t in tasks if t.get('type', 'task') != 'task']
    if task_ids:
        out['X-StudioOS-Tasks'] = ','.join(task_ids)
    if records:
        out['X-StudioOS-Records'] = ','.join(records)
    return out


def compose(event: NotificationEvent, user: User, db: Session | None = None,
            today: dt.date | None = None) -> tuple[str, str, str, dict]:
    """(subject, plain text, HTML card, mail headers) for one notice, all built from the same checked facts.
    With db, a notice about tasks also carries each task's facts (see notice_details): reference, project, due date,
    status, priority and who it is assigned to, plus what to do, so an assistant reading the email can follow it."""
    from . import books_details, email_design, notice_details
    sent_at = _local(event.deliver_at)
    today = today or sent_at.date()
    label = email_design.badge(event.urgency)[0]
    subject = f'[StudioOS] {label}: {event.title}'
    name = user.display_name or user.username
    tasks, more = notice_details.notice_items(db, event, user, today) if db is not None else ([], 0)
    books = [t for t in tasks if t.get('type', 'task') != 'task']
    plain = [t for t in tasks if t.get('type', 'task') == 'task']
    if tasks:
        shown = [books_details.short_line(t) if t in books else t['title'] for t in tasks]
        notes = [f'and {more} more in StudioOS'] if more else []
    else:
        shown, hidden, extra = items_for(user, event.body)
        notes = _notes(shown, hidden, extra, bool((event.body or '').strip()))
    url = _button(event)
    action = notice_details.action_for(event)
    lines = [f'Hello {name},', '', f'{event.title} ({label})']
    if shown or notes:
        lines.append('')
        lines += [f'- {t}' for t in shown] if len(shown) > 1 else shown
        lines += notes
    lines += ['', f'What to do: {action}', '', f'Open StudioOS: {url}' if url else 'Open StudioOS to see it.']
    lines += ['', '--', 'Details (the same facts in a fixed form, for you or an assistant reading this email)',
              f'Notice: #{event.id}, {notice_details.kind_name(event)}', f'Urgency: {label}',
              f'Sent: {sent_at.strftime("%Y-%m-%d %H:%M")} India time', f'For: {name}']
    for t in tasks:
        lines += notice_details.text_lines(t)
    if more and tasks:
        lines.append(f'More: {more} more in StudioOS (not listed here)')
    lines += ['', '--', SETTINGS_NOTE]
    data = {'@context': 'https://schema.org', '@type': 'EmailMessage', 'name': event.title, 'description': action,
            'identifier': f'studioos-notice-{event.id}', 'dateCreated': sent_at.isoformat(timespec='minutes'),
            'publisher': {'@type': 'Organization', 'name': 'StudioOS'},
            'about': [{'@type': 'Action', 'identifier': f'studioos-task-{t["id"]}', 'name': t['title'],
                       'actionStatus': 'https://schema.org/PotentialActionStatus',
                       **({'endTime': t['due']} if t['due'] else {}),
                       **({'agent': {'@type': 'Person', 'name': t['assignee']}} if t['assignee'] else {}),
                       'description': notice_details.meta_line(t)} for t in plain]
                     + [books_details.json_ld(t) for t in books],
            'studioos': {'notice_id': event.id, 'notice_type': notice_details.kind_of(event), 'urgency': event.urgency,
                         'what_to_do': action, 'more_in_studioos': more if tasks else 0,
                         'tasks': [{k: t[k] for k in ('id', 'title', 'project', 'project_id', 'due', 'due_note',
                                                      'status', 'priority', 'assignee')} for t in plain],
                         'records': [{k: t[k] for k in ('type', 'id', 'ref', 'title', 'party', 'party_role', 'project',
                                                        'project_id', 'due', 'due_note', 'amount_paise', 'amount',
                                                        'amount_label', 'status', 'note')} for t in books]}}
    if url:
        data['potentialAction'] = {'@type': 'ViewAction', 'name': 'Open in StudioOS', 'url': url}
    items = [(t['title'], notice_details.meta_line(t)) for t in tasks] if tasks else shown
    html = email_design.card(greeting=f'Hello {name},', urgency=event.urgency, title=event.title, items=items,
                             notes=notes, button_url=url, footer=SETTINGS_NOTE, action=action, data=json_ld(data))
    return subject, '\n'.join(lines), html, headers_for(event, tasks)


def _record(db: Session, event_id: int, when: dt.datetime, sent: bool, outcome: str) -> None:
    db.add(NotificationEmail(event_id=event_id, handled_at=when, sent=sent, outcome=outcome[:40]))


BACKLOG_AFTER = dt.timedelta(minutes=30)
BACKLOG_MOST = 3


def _fold_backlog(db: Session, events, mail, when: dt.datetime) -> tuple[int, set[int]]:
    """Email has just been switched on (nothing was handled in the last hour) and older notices are waiting: a person with more
    than a few gets ONE email that says how many are under the bell, not one for each. Returns (emails sent, notices folded)."""
    def at(value):
        return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)
    if db.scalar(select(NotificationEmail.event_id).where(NotificationEmail.handled_at >= when - dt.timedelta(hours=1)).limit(1)):
        return 0, set()
    waiting: dict[int, list] = {}
    for event in events:
        if at(event.deliver_at) < when - BACKLOG_AFTER:
            waiting.setdefault(event.recipient_id, []).append(event)
    sent, folded = 0, set()
    for user_id, rows in waiting.items():
        user = db.get(User, user_id)
        if user is None or not user.active or not address_ok(user.email):
            continue
        rows = [e for e in rows if wants(mode_for(db, user_id), e.urgency)]
        if len(rows) <= BACKLOG_MOST:
            continue
        from . import email_design
        name, url = user.display_name or user.username, f'{app_url()}/' if app_url() else ''
        title = 'You have earlier notices in StudioOS'
        words = f'{len(rows)} notices came before email was switched on. They are under the bell in StudioOS. New ones will reach you here.'
        text = f'Hello {name},\n\n{words}' + (f'\n\nOpen StudioOS: {url}' if url else '') + f'\n\n--\n{SETTINGS_NOTE}'
        html = email_design.card(greeting=f'Hello {name},', urgency='normal', title=title, items=[words], notes=[], button_url=url, footer=SETTINGS_NOTE)
        try:
            mail.send(Address(addr_spec=user.email.strip()).addr_spec, f'[StudioOS] {title}', text, html=html)
        except Exception:
            log.warning('StudioOS could not email the earlier notices to one person')
            continue
        for event in rows:
            _record(db, event.id, when, True, 'in one email with others')
        folded |= {e.id for e in rows}
        sent += 1
    return sent, folded


def deliver_due(db: Session, mail=None, at: dt.datetime | None = None) -> int:
    """Email every due notice that its person wants by email and that has not been looked at yet. Returns how many were sent.
    Called by the scheduler every pass, so notices held for quiet hours go out when quiet hours end. Commits."""
    mail = mail or sender()
    if not mail.configured():
        return 0
    when = at or now()
    from .notifications import still_wanted
    done = select(NotificationEmail.event_id)
    events = db.scalars(select(NotificationEvent).where(
        NotificationEvent.deliver_at <= when, NotificationEvent.deliver_at >= when - LATEST,
        NotificationEvent.kind != 'test', NotificationEvent.id.not_in(done), still_wanted(db))
        .order_by(NotificationEvent.id).limit(BATCH)).all()
    sent, old = _fold_backlog(db, events, mail, when)
    for event in events:
        if event.id in old:
            continue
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
        subject, text, html, headers = compose(event, user, db, today=_local(when).date())
        try:
            mail.send(Address(addr_spec=user.email.strip()).addr_spec, subject, text, html=html, headers=headers)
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
        raise LookupError('Email is not set up on this StudioOS yet. Whoever installed it adds the mail server settings (Email, in the installation guide).')
    if not address_ok(user.email):
        raise ValueError('Add your email address to your StudioOS profile first.')
    from . import email_design
    name = user.display_name or user.username
    url = f'{app_url()}/' if app_url() else ''
    title = 'Email notices reach you'
    text = f'Hello {name},\n\nEmail notices from StudioOS reach you.' + (f'\n\nOpen StudioOS: {url}' if url else '')
    html = email_design.card(greeting=f'Hello {name},', urgency='normal', title=title,
                             items=['This is how StudioOS notices will look in your email.'], notes=[], button_url=url,
                             footer=SETTINGS_NOTE)
    mail.send(user.email.strip(), 'StudioOS: test email', text, html=html)
