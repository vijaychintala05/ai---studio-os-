"""Tell one other program that a record changed. Off unless STUDIOOS_UPDATES_URL is set on the server.

Only the server's owner can set it, so no screen, person or AI can point StudioOS somewhere else. The message holds no
field values, names, words or amounts: only what happened, the record type, the record number and the time. The other
program reads the record itself through StudioOS with its own access. Sent once, after the change is saved; a failure
is logged and not retried. STUDIOOS_UPDATES_SECRET, when set, signs the message so the receiver can check the sender.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import threading
import urllib.request

from sqlalchemy import event
from sqlalchemy.orm import Session

log = logging.getLogger('studioos')
_KEY = '_outgoing_updates'


def target() -> str:
    url = os.getenv('STUDIOOS_UPDATES_URL', '').strip()
    return url if url.startswith('https://') else ''


def note(db: Session, what: str, type_key: str, record_id: int):
    """Remember a change; it is sent only if this transaction is committed."""
    if target():
        db.info.setdefault(_KEY, []).append({'event': what, 'type': type_key, 'record_id': record_id,
                                             'at': dt.datetime.now(dt.timezone.utc).isoformat()})


def request_for(message: dict) -> urllib.request.Request:
    body = json.dumps(message, sort_keys=True).encode()
    headers = {'Content-Type': 'application/json', 'User-Agent': 'StudioOS'}
    secret = os.getenv('STUDIOOS_UPDATES_SECRET', '')
    if secret:
        headers['X-StudioOS-Signature'] = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return urllib.request.Request(target(), data=body, headers=headers, method='POST')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _send(messages):
    opener = urllib.request.build_opener(_NoRedirect)
    for message in messages:
        try:
            opener.open(request_for(message), timeout=5).close()
        except Exception as ex:   # the change is already saved: the other program being down must not matter
            log.warning('update about %s #%s was not delivered: %s', message['type'], message['record_id'], type(ex).__name__)


@event.listens_for(Session, 'after_commit')
def _deliver(session):
    messages = session.info.pop(_KEY, None)
    if messages and target():
        threading.Thread(target=_send, args=(messages,), daemon=True).start()


@event.listens_for(Session, 'after_rollback')
def _forget(session):
    session.info.pop(_KEY, None)
