"""Connect a Google account: sign in with Google, and keep task reminders in Google Calendar.

How it works, in plain words:
  1. A signed-in person presses "Connect Google" once. Google asks them to allow it.
  2. From then on "Sign in with Google" lets that person, and only that person, into their StudioOS account.
  3. StudioOS makes its own "StudioOS tasks" calendar in their Google account and keeps their open, dated tasks in it,
     with a reminder at 9 in the morning the day before. Google reminds them; StudioOS stays the record.

Rules this keeps:
- Nobody gets in by email address alone. Sign-in works only for a Google account that the person connected while signed in.
- Google sign-in never skips two-factor sign-in, and is off when the firm uses passkeys only.
- StudioOS asks Google for the person's name and email, and permission to manage only calendars it made itself
  (calendar.app.created). It cannot read their mail or their other calendars.
- The events carry the same facts as the private calendar link (calendar_feed.py): same tasks, projects and hidden amounts.
- Google's long-lived key is stored encrypted with the key file (secret_box.py). Without that file this stays off.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import logging
import os
import secrets
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import calendar_feed, secret_box
from .db import GoogleConnection, User, add_audit, now
from .email_notices import address_ok, app_url

log = logging.getLogger('studioos.google')

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
API = 'https://www.googleapis.com/calendar/v3'
CALENDAR_SCOPE = 'https://www.googleapis.com/auth/calendar.app.created'
CALLBACK = '/api/auth/google/callback'
REMIND_MINUTES = 900   # an all-day event starts at midnight, so 900 minutes before is 9 am the day before


class GoogleError(RuntimeError):
    """Google refused or could not be reached. The message never holds a key."""

    def __init__(self, message: str, status: int = 0, code: str = ''):
        super().__init__(message)
        self.status, self.code = status, code


def _client() -> tuple[str, str]:
    return (os.getenv('STUDIOOS_GOOGLE_CLIENT_ID', '').strip(), os.getenv('STUDIOOS_GOOGLE_CLIENT_SECRET', '').strip())


def configured() -> bool:
    return all(_client()) and bool(app_url()) and secret_box.configured()


def redirect_uri() -> str:
    return app_url() + CALLBACK


def _http(method: str, url: str, **kwargs) -> dict:
    """The one place that talks to Google (tests replace it)."""
    try:
        r = httpx.request(method, url, timeout=15, **kwargs)
    except httpx.HTTPError:
        raise GoogleError('Google could not be reached.') from None
    try:
        body = r.json() if r.content else {}
    except ValueError:
        body = {}
    if r.status_code >= 400:
        err = body.get('error')
        raise GoogleError('Google refused the request.', r.status_code, err if isinstance(err, str) else '')
    return body


def authorize_url(*, state: str, nonce: str, verifier: str, connect: bool) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    q = {'client_id': _client()[0], 'redirect_uri': redirect_uri(), 'response_type': 'code',
         'scope': 'openid email profile' + (f' {CALENDAR_SCOPE}' if connect else ''), 'state': state, 'nonce': nonce,
         'code_challenge': challenge, 'code_challenge_method': 'S256'}
    q.update({'access_type': 'offline', 'prompt': 'consent'} if connect else {'prompt': 'select_account'})
    return f'{AUTH_URL}?{urlencode(q)}'


def exchange(code: str, verifier: str, nonce: str) -> dict:
    """Swap Google's one-time code for who the person is (and, when connecting, the long-lived key).
    The identity token comes straight from Google over TLS, so its claims are checked, not its signature."""
    cid, secret = _client()
    out = _http('POST', TOKEN_URL, data={'code': code, 'client_id': cid, 'client_secret': secret,
                                         'redirect_uri': redirect_uri(), 'grant_type': 'authorization_code',
                                         'code_verifier': verifier})
    try:
        part = out['id_token'].split('.')[1]
        claims = json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
        good = (claims['iss'] in ('https://accounts.google.com', 'accounts.google.com') and claims['aud'] == cid
                and claims['exp'] > now().timestamp() and secrets.compare_digest(claims['nonce'], nonce)
                and claims.get('email_verified') is True and claims['sub'] and claims['email'])
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        good = False
    if not good:
        raise GoogleError('Google did not confirm who you are.')
    return {'sub': str(claims['sub']), 'email': str(claims['email']), 'refresh_token': out.get('refresh_token') or '',
            'calendar': CALENDAR_SCOPE in str(out.get('scope', '')).split()}


def status_for(db: Session, user: User) -> dict:
    row = db.get(GoogleConnection, user.id)
    return {'available': configured(), 'connected': row is not None, 'email': row.google_email if row else '',
            'calendar': bool(row and row.refresh_token_enc and not row.problem), 'problem': row.problem if row else ''}


def connect(db: Session, user: User, identity: dict) -> None:
    other = db.scalar(select(GoogleConnection).where(GoogleConnection.google_sub == identity['sub'],
                                                     GoogleConnection.user_id != user.id))
    if other is not None:
        raise ValueError('That Google account is already connected to another StudioOS person.')
    row = db.get(GoogleConnection, user.id)
    if row is None:
        row = GoogleConnection(user_id=user.id, created_at=now())
        db.add(row)
    elif row.google_sub != identity['sub']:
        row.calendar_id, row.synced = '', {}
    row.google_sub, row.google_email = identity['sub'], identity['email'][:200]
    token = identity['refresh_token'] if identity['calendar'] else ''
    row.refresh_token_enc = secret_box.seal(token) if token else ''
    row.problem = '' if token else 'Calendar permission was not given. Connect again and tick the calendar box.'
    if not address_ok(user.email) and address_ok(identity['email']):
        user.email = identity['email'].strip()   # so email notices reach them
    add_audit(db, 'google_connected', 'user', user.id, f'{user.username} connected a Google account', actor=user.username)


def disconnect(db: Session, user: User) -> None:
    row = db.get(GoogleConnection, user.id)
    if row is None:
        return
    if row.refresh_token_enc:
        try:
            _http('POST', REVOKE_URL, data={'token': secret_box.open_sealed(row.refresh_token_enc)})
        except (GoogleError, secret_box.KeyProblem):
            log.warning('StudioOS could not tell Google to forget user %s', user.id)
    db.delete(row)
    add_audit(db, 'google_disconnected', 'user', user.id, f'{user.username} disconnected Google', actor=user.username)


def user_for_sub(db: Session, sub: str) -> User | None:
    row = db.scalar(select(GoogleConnection).where(GoogleConnection.google_sub == sub))
    user = db.get(User, row.user_id) if row else None
    return user if user is not None and user.active else None


# ------------------------------------------------------------------ calendar

def _event(item: dict, today: dt.date, base_url: str) -> dict:
    overdue = item['due'] < today
    day = today if overdue else item['due']
    return {'id': f'studioos{item["id"]}', 'status': 'confirmed', 'transparency': 'transparent',
            'summary': ('Overdue: ' if overdue else '') + item['title'],
            'description': calendar_feed.describe_event(item, overdue, base_url),
            'start': {'date': day.isoformat()}, 'end': {'date': (day + dt.timedelta(days=1)).isoformat()},
            'reminders': {'useDefault': False, 'overrides': [{'method': 'popup', 'minutes': REMIND_MINUTES}]}}


def _mark(event: dict) -> str:
    return hashlib.sha256(json.dumps(event, sort_keys=True).encode()).hexdigest()


def sync_person(db: Session, user: User, row: GoogleConnection, today: dt.date) -> int:
    """Make this person's StudioOS calendar match their tasks. Only differences are sent. Returns how many."""
    wanted = {f'studioos{i["id"]}': _event(i, today, app_url()) for i in calendar_feed.person_tasks(db, user, today)}
    have = dict(row.synced or {})
    if row.calendar_id and have == {k: _mark(v) for k, v in wanted.items()}:
        return 0
    cid, secret = _client()
    token = _http('POST', TOKEN_URL, data={'client_id': cid, 'client_secret': secret, 'grant_type': 'refresh_token',
                                           'refresh_token': secret_box.open_sealed(row.refresh_token_enc)})['access_token']
    auth = {'Authorization': f'Bearer {token}'}
    if not row.calendar_id:
        row.calendar_id = _http('POST', f'{API}/calendars', headers=auth, json={'summary': 'StudioOS tasks'})['id']
        have = {}
    base = f'{API}/calendars/{quote(row.calendar_id, safe="")}/events'
    changed = 0
    try:
        for key, event in wanted.items():
            if have.get(key) == _mark(event):
                continue
            if key in have:
                _http('PUT', f'{base}/{key}', headers=auth, json=event)
            else:
                try:
                    _http('POST', base, headers=auth, json=event)
                except GoogleError as e:
                    if e.status != 409:   # the same task came back: its old event id is still taken
                        raise
                    _http('PUT', f'{base}/{key}', headers=auth, json=event)
            have[key] = _mark(event)
            changed += 1
        for key in [k for k in have if k not in wanted]:
            try:
                _http('DELETE', f'{base}/{key}', headers=auth)
            except GoogleError as e:
                if e.status not in (404, 410):
                    raise
            del have[key]
            changed += 1
    except GoogleError as e:
        if e.status in (404, 410):   # they deleted the calendar or an event in Google: rebuild it on the next pass
            row.calendar_id, have = '', {}
        raise
    finally:
        row.synced = have
    return changed


def sync_due(db: Session, today: dt.date | None = None) -> int:
    """Called by the scheduler every pass. One person's trouble never stops the others. Commits per person."""
    if not configured():
        return 0
    if today is None:
        from .time_rules import studio_zone
        today = now().astimezone(studio_zone()).date()
    total = 0
    for user_id in db.scalars(select(GoogleConnection.user_id).where(GoogleConnection.refresh_token_enc != '',
                                                                     GoogleConnection.problem == '')).all():
        row, user = db.get(GoogleConnection, user_id), db.get(User, user_id)
        if user is None or not user.active:
            continue
        try:
            total += sync_person(db, user, row, today)
        except GoogleError as e:
            if e.code == 'invalid_grant':
                row.problem = 'Google stopped allowing access. Connect Google again.'
            log.warning('StudioOS could not update the Google Calendar of user %s (%s)', user_id, e.status)
        except Exception:
            log.warning('StudioOS could not update the Google Calendar of user %s', user_id, exc_info=True)
        db.commit()
    return total
