"""How one-time client codes are delivered. STUDIOOS_PORTAL_SENDER is one name or a comma-separated list:
  off (default)  nothing is sent; sign-in cannot complete until a sender is set up
  smtp           email through your own mail service (STUDIOOS_PORTAL_SMTP_HOST/_PORT/_USER/_PASSWORD/_FROM)
  webhook        SMS/WhatsApp (or anything) through your provider: one HTTPS POST per code to STUDIOOS_PORTAL_WEBHOOK_URL
                 with `Authorization: Bearer STUDIOOS_PORTAL_WEBHOOK_TOKEN` and body {"to","via","text"}
  memory         tests only: codes are kept in OUTBOX so a test can read them
With a list such as "smtp,webhook", email goes by smtp and phone numbers by webhook. Passwords and tokens come ONLY from the
environment. A code is never written to a log or an error message. A failure returns False (the caller records that nothing was sent)."""
from __future__ import annotations

import json
import os
import smtplib
import ssl
import urllib.parse
import urllib.request
from email.message import EmailMessage

OUTBOX: list[dict] = []   # memory backend only; never filled unless STUDIOOS_PORTAL_SENDER=memory
MAILBOX: list[dict] = []  # the same, for emails that are not codes
TIMEOUT = 8               # seconds; a slow provider must not hold a request open for long
MINUTES = 10


def backends() -> list[str]:
    return [b.strip().casefold() for b in os.getenv('STUDIOOS_PORTAL_SENDER', 'off').split(',') if b.strip()]


def backend() -> str:      # kept for callers that ask for one name
    names = backends()
    return names[0] if names else 'off'


def ways() -> dict[str, bool]:
    """Which kinds of address a code can go to here."""
    names = backends()
    both = 'memory' in names or 'webhook' in names
    return {'email': both or 'smtp' in names, 'phone': both}


def ready() -> dict[str, bool]:
    """Which kinds of address a code would really reach: named above AND given the settings it needs. For what the screens say."""
    names, out = backends(), ways()
    mail = bool(os.getenv('STUDIOOS_PORTAL_SMTP_HOST', '').strip() and os.getenv('STUDIOOS_PORTAL_SMTP_FROM', '').strip())
    hook = _webhook_url_ok(os.getenv('STUDIOOS_PORTAL_WEBHOOK_URL', '').strip())
    if 'memory' in names:
        return out
    return {'email': ('smtp' in names and mail) or ('smtp' not in names and 'webhook' in names and hook),
            'phone': 'webhook' in names and hook}


def _text(code: str, project: str = '', studio: str = '') -> str:
    opens = f' It opens the client page for {project}' + (f' from {studio}.' if studio else '.') if project else ''
    return f'Your sign-in code is {code}.{opens} It works for {MINUTES} minutes. If you did not ask for it, ignore this message.'


def _one_line(text: str) -> str:
    return ' '.join((text or '').split())


def _send_smtp(to: str, code: str, project: str = '', studio: str = '') -> bool:
    return _smtp_mail(to, f'{project}: your sign-in code' if project else 'Your sign-in code', _text(code, project, studio))


def can_mail() -> bool:
    """Is there a way to email a client at all?"""
    return any(x in backends() for x in ('smtp', 'memory'))


def send_mail(to: str, subject: str, text: str) -> bool:
    """One plain email to a client who may sign in to their portal. Returns True only if it was handed to the mail server."""
    if 'memory' in backends():
        MAILBOX.append({'to': to, 'subject': subject, 'text': text})
        return True
    return 'smtp' in backends() and _smtp_mail(to, subject, text)


def _smtp_mail(to: str, subject: str, text: str) -> bool:
    host, sender = os.getenv('STUDIOOS_PORTAL_SMTP_HOST', '').strip(), os.getenv('STUDIOOS_PORTAL_SMTP_FROM', '').strip()
    if not host or not sender:
        return False
    try:
        port = int(os.getenv('STUDIOOS_PORTAL_SMTP_PORT', '587'))
        msg = EmailMessage()
        msg['From'], msg['To'], msg['Subject'] = sender, to, subject
        msg.set_content(text)
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=ssl.create_default_context()) as smtp:
                user = os.getenv('STUDIOOS_PORTAL_SMTP_USER', '')
                if user:
                    smtp.login(user, os.getenv('STUDIOOS_PORTAL_SMTP_PASSWORD', ''))
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=TIMEOUT) as smtp:
                if port != 25:
                    smtp.starttls(context=ssl.create_default_context())
                user = os.getenv('STUDIOOS_PORTAL_SMTP_USER', '')
                if user:
                    smtp.login(user, os.getenv('STUDIOOS_PORTAL_SMTP_PASSWORD', ''))
                smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException, ValueError):
        return False


def _webhook_url_ok(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in ('127.0.0.1', 'localhost', '::1')
    return bool(parts.hostname) and (parts.scheme == 'https' or (parts.scheme == 'http' and local))


def _send_webhook(to: str, via: str, code: str, project: str = '', studio: str = '') -> bool:
    url = os.getenv('STUDIOOS_PORTAL_WEBHOOK_URL', '').strip()
    if not url or not _webhook_url_ok(url):
        return False
    body = json.dumps({'to': to, 'via': via, 'text': _text(code, project, studio)}).encode()
    request = urllib.request.Request(url, data=body, method='POST', headers={'Content-Type': 'application/json'})
    token = os.getenv('STUDIOOS_PORTAL_WEBHOOK_TOKEN', '')
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    try:
        # No redirects are followed: a provider answer must not send the code (or the token) somewhere else.
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=TIMEOUT) as response:
            return 200 <= response.status < 300
    except (OSError, ValueError):
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send_code(contact, via: str, code: str, project: str = '', studio: str = '') -> bool:
    """Deliver `code` to the contact by 'phone' or 'email'. Returns True only if it was handed to a provider.
    The message says which project the code opens and which studio it comes from, so a client can tell it is real."""
    project, studio = _one_line(project), _one_line(studio)
    to = contact.email if via == 'email' else contact.phone
    names = backends()
    if 'memory' in names:
        OUTBOX.append({'contact_id': contact.id, 'via': via, 'code': code})
        return True
    if not to:
        return False
    if via == 'email' and 'smtp' in names:
        return _send_smtp(to, code, project, studio)
    if 'webhook' in names:
        return _send_webhook(to, via, code, project, studio)
    return False
