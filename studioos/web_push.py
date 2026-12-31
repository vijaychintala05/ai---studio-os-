"""Phone alerts (web push) for StudioOS notices.

How it works, in plain words: when a notice is due, the server taps the person's phone on the shoulder through
Apple's (or Google's or Mozilla's) push service. The tap carries NO text. The StudioOS app on the phone then asks
StudioOS, signed in as that person, what the notice says and shows it. So nothing private ever passes through
a push service, and the lock screen shows only the notice title, which the notification rules already keep free of amounts.

Setup: the owner adds one key pair setting (STUDIOOS_VAPID_PRIVATE_KEY, made by `python ops/make_vapid_key.py`)
to the server's settings. Without it, phone alerts are reported as "not set up" and notices stay in the in-app inbox.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import NotificationEvent, NotificationPush, PushSubscription, now

log = logging.getLogger('studioos.push')

# A subscription address is typed by the phone, so only the real push services are ever contacted.
_ALLOWED_HOST_SUFFIXES = ('.push.apple.com', 'fcm.googleapis.com', '.push.services.mozilla.com', '.notify.windows.com')
MAX_PER_PERSON = 10
FAILURES_BEFORE_DROP = 5


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def new_private_key() -> str:
    """A new key in the text form the setting expects (used by ops/make_vapid_key.py)."""
    return _b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, 'big'))


def _key():
    raw = os.getenv('STUDIOOS_VAPID_PRIVATE_KEY', '').strip()
    if not raw:
        return None
    try:
        return ec.derive_private_key(int.from_bytes(_unb64(raw), 'big'), ec.SECP256R1())
    except Exception:
        log.error('STUDIOOS_VAPID_PRIVATE_KEY is not a valid key; phone alerts are off')
        return None


def configured() -> bool:
    return _key() is not None


def public_key() -> str:
    key = _key()
    if key is None:
        return ''
    return _b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def endpoint_allowed(endpoint: str) -> bool:
    parts = urlsplit(endpoint or '')
    host = (parts.hostname or '').lower()
    if parts.scheme != 'https' or not host or parts.port not in (None, 443) or parts.username or len(endpoint) > 600:
        return False
    return any(host == s.lstrip('.') or host.endswith(s if s.startswith('.') else '.' + s) for s in _ALLOWED_HOST_SUFFIXES)


def _vapid_header(endpoint: str, at: dt.datetime) -> str:
    key = _key()
    parts = urlsplit(endpoint)
    subject = os.getenv('STUDIOOS_VAPID_SUBJECT', '').strip()
    if not subject:
        from .email_notices import app_url   # Apple refuses a made-up contact, so use a real address whenever one is set
        host = os.getenv('STUDIOOS_PUBLIC_HOST', '').strip()
        staff = app_url()
        subject = (f'https://{host}' if host else staff if staff.startswith('https://')
                   else 'mailto:studioos@localhost.invalid')
    head = _b64(json.dumps({'typ': 'JWT', 'alg': 'ES256'}, separators=(',', ':')).encode())
    claims = _b64(json.dumps({'aud': f'{parts.scheme}://{parts.netloc}', 'exp': int(at.timestamp()) + 12 * 3600,
                              'sub': subject}, separators=(',', ':')).encode())
    der = key.sign(f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    jwt = f'{head}.{claims}.{_b64(r.to_bytes(32, "big") + s.to_bytes(32, "big"))}'
    return f'vapid t={jwt}, k={public_key()}'


def ping(endpoint: str, urgent: bool = False, client: httpx.Client | None = None) -> int:
    """Send one empty push. Returns the push service's HTTP status (0 when it could not be reached)."""
    if not configured() or not endpoint_allowed(endpoint):
        return 0
    headers = {'Authorization': _vapid_header(endpoint, now()), 'TTL': '3600',
               'Urgency': 'high' if urgent else 'normal', 'Content-Length': '0'}
    try:
        if client is not None:
            return client.post(endpoint, headers=headers, content=b'').status_code
        with httpx.Client(timeout=10) as c:
            return c.post(endpoint, headers=headers, content=b'').status_code
    except httpx.HTTPError:
        return 0


def has_subscription(db: Session, user_id: int) -> bool:
    return db.scalar(select(PushSubscription.id).where(PushSubscription.user_id == user_id).limit(1)) is not None


def ready_for(db: Session, user_id: int) -> bool:
    return configured() and has_subscription(db, user_id)


def health(db: Session, user_id: int) -> dict:
    """How one person's phone alerts are doing, without the phones' addresses."""
    rows = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)).all()
    reached = max((r.last_ok_at for r in rows if r.last_ok_at), default=None)
    return {'devices': len(rows), 'last_reached': reached.isoformat() if reached else None,
            'failing': bool(rows) and all(r.failures for r in rows)}


def subscribe(db: Session, user_id: int, endpoint: str) -> dict:
    if not endpoint_allowed(endpoint):
        raise ValueError('That phone address is not one StudioOS can send alerts to.')
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if row is None:
        mine = db.scalars(select(PushSubscription).where(PushSubscription.user_id == user_id)
                          .order_by(PushSubscription.id)).all()
        for old in mine[:max(0, len(mine) - MAX_PER_PERSON + 1)]:
            db.delete(old)
        row = PushSubscription(user_id=user_id, endpoint=endpoint)
        db.add(row)
    else:
        row.user_id, row.failures = user_id, 0   # the same phone, now signed in as this person
    db.flush()
    return {'subscribed': True}


def unsubscribe(db: Session, user_id: int, endpoint: str) -> dict:
    row = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint, PushSubscription.user_id == user_id))
    if row is not None:
        db.delete(row)
        db.flush()
    return {'subscribed': False}


def deliver_due(db: Session, client: httpx.Client | None = None) -> int:
    """Push every due 'push' notice that has not been pushed yet. Returns how many notices were pushed.
    Called after a notice is saved and by the scheduler, so held (quiet-hours) notices go out when quiet hours end."""
    if not configured():
        return 0
    when = now()
    from .notifications import still_wanted
    done = select(NotificationPush.event_id)
    events = db.scalars(select(NotificationEvent).where(
        NotificationEvent.channel == 'push', NotificationEvent.deliver_at <= when,
        NotificationEvent.deliver_at >= when - dt.timedelta(hours=24), NotificationEvent.id.not_in(done), still_wanted(db))
        .order_by(NotificationEvent.id).limit(200)).all()
    sent = 0
    for event in events:
        subs = db.scalars(select(PushSubscription).where(PushSubscription.user_id == event.recipient_id)).all()
        reached = False
        for sub in subs:
            code = ping(sub.endpoint, urgent=event.urgency == 'urgent', client=client)
            if 200 <= code < 300:
                reached, sub.failures, sub.last_ok_at = True, 0, when
            elif code in (404, 410):
                db.delete(sub)          # the phone removed the app or turned alerts off
            else:
                sub.failures += 1
                if sub.failures >= FAILURES_BEFORE_DROP:
                    db.delete(sub)
        db.add(NotificationPush(event_id=event.id, pushed_at=when, reached=reached))
        sent += 1 if reached else 0
    db.commit()
    return sent
