"""Google connect and Google sign-in APIs. See google_connect.py for the rules.

Google sends the person back from another site, so the browser does not send the SameSite=Strict session cookie with that
request. What the person was doing travels in a short-lived, encrypted SameSite=Lax cookie instead, and connecting is
accepted only while the signed-in session that started it still exists."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from . import google_connect, secret_box
from .db import LoginSession, SessionLocal, User, now
from .deps import get_db
from .security import current_user, make_session, passwordless

router = APIRouter(tags=['Google'])
COOKIE = 'studioos_google'
MAX_AGE = 600


def _secure() -> bool:
    return os.getenv('STUDIOOS_SECURE_COOKIE', 'false').casefold() == 'true'


def _begin(response: Response, **who) -> str:
    if not google_connect.configured():
        raise HTTPException(404, 'Google is not set up on this StudioOS.')
    flow = {'state': secrets.token_urlsafe(24), 'nonce': secrets.token_urlsafe(24), 'verifier': secrets.token_urlsafe(48),
            'until': now().timestamp() + MAX_AGE, **who}
    response.set_cookie(COOKIE, secret_box.seal(json.dumps(flow)), httponly=True, secure=_secure(), samesite='lax',
                        max_age=MAX_AGE, path='/api/auth/google')
    return google_connect.authorize_url(state=flow['state'], nonce=flow['nonce'], verifier=flow['verifier'],
                                        connect=who['mode'] == 'connect')


def _page(message: str, ok: bool = False) -> HTMLResponse:
    """A small same-site page. A plain redirect would still count as coming from Google and drop the new session cookie."""
    refresh = '<meta http-equiv="refresh" content="0;url=/">' if ok else ''
    page = HTMLResponse(f'<!doctype html><meta charset="utf-8">{refresh}<title>StudioOS</title>'
                        f'<p>{escape(message)}</p><p><a href="/">Open StudioOS</a></p>',
                        headers={'Cache-Control': 'no-store'})
    page.delete_cookie(COOKIE, path='/api/auth/google')
    return page


@router.get('/api/auth/google/status')
def public_status():
    """Whether the sign-in screen shows the Google button."""
    return {'sign_in': google_connect.configured() and not passwordless()}


@router.get('/api/auth/google/start')
def start_sign_in():
    if passwordless():
        raise HTTPException(403, 'Sign in with your passkey.')
    response = RedirectResponse('/', status_code=303)
    response.headers['location'] = _begin(response, mode='login')
    return response


@router.get('/api/auth/google/connection')
def connection(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return google_connect.status_for(db, user)


@router.post('/api/auth/google/connect')
def start_connect(request: Request, response: Response, user: User = Depends(current_user)):
    session = hashlib.sha256(request.cookies.get('studioos_session', '').encode()).hexdigest()
    return {'url': _begin(response, mode='connect', user_id=user.id, session=session)}


@router.delete('/api/auth/google/connection')
def remove_connection(user: User = Depends(current_user), db: Session = Depends(get_db)):
    google_connect.disconnect(db, db.get(User, user.id))
    db.commit()
    return google_connect.status_for(db, user)


@router.get(google_connect.CALLBACK)
def callback(request: Request, code: str = '', state: str = ''):
    try:
        flow = json.loads(secret_box.open_sealed(request.cookies.get(COOKIE, '')))
        fresh = flow['until'] > now().timestamp() and secrets.compare_digest(state.encode(), flow['state'].encode())
    except (secret_box.KeyProblem, ValueError, KeyError):
        fresh = False
    if not fresh or not code or not google_connect.configured():
        return _page('Google sign-in did not finish. Open StudioOS and try again.')
    try:
        identity = google_connect.exchange(code, flow['verifier'], flow['nonce'])
    except google_connect.GoogleError as e:
        return _page(str(e))
    with SessionLocal() as db:
        if flow['mode'] == 'connect':
            session = db.get(LoginSession, flow['session'])
            user = db.get(User, flow['user_id'])
            if session is None or session.user_id != flow['user_id'] or user is None or not user.active:
                return _page('Your sign-in ended. Sign in to StudioOS and press Connect Google again.')
            try:
                google_connect.connect(db, user, identity)
            except ValueError as e:
                return _page(str(e))
            db.commit()
            return _page('Google is connected. Your tasks will appear in Google Calendar within a few minutes.', ok=True)
        if passwordless():
            return _page('Sign in with your passkey.')
        user = google_connect.user_for_sub(db, identity['sub'])
        if user is None:
            return _page('This Google account is not connected yet. Sign in with your username and password, '
                         'open the bell, and press Connect Google.')
        if user.totp_enabled:
            return _page('Your account uses two-factor codes. Sign in with your username, password and code.')
        token, csrf = make_session(db, user)
    page = _page('Signed in.', ok=True)
    from .auth_routes import _session_cookies
    _session_cookies(page, token, csrf)
    return page
