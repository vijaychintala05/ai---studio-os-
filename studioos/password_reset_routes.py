"""Forgot password, by email.

Rules this file keeps:
- The answer to "send me a link" is the same whether or not any account uses that address, and the email is sent after
  the answer, so neither the words nor the time taken tell the two apart.
- The link works once, for 30 minutes, and only its fingerprint is stored. Asking again cancels the older link.
- The link always uses the saved staff address (STUDIOOS_APP_URL), never the address of the incoming request.
- It also stops working if the account's email or password changes some other way.
- A new password signs the person out everywhere and does not sign anyone in, so two-factor login still applies.
- Accounts made for passkeys only get no link: it would give them a password.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import email_design, email_notices
from .auth_routes import NO_PASSWORD, PASSWORDS_OFF, _limit, _recent_failures, client_ip
from .db import LoginAttempt, PasswordReset, SessionLocal, User, add_audit, now
from .deps import get_db
from .security import check_new_password, end_user_sessions, hash_password, passwordless

router = APIRouter(tags=['Password reset'])
log = logging.getLogger('studioos.password_reset')
RESET_MINUTES = 30
PER_ADDRESS = 3   # links one email address may be sent inside the lock-out window
SENT = f'If an account uses that email address, a link to set a new password is on its way. It works for {RESET_MINUTES} minutes.'
NOT_SET_UP = 'Email is not set up on this StudioOS. Ask the owner to reset your password.'
BAD_LINK = 'This link is not valid any more. Ask for a new one on the sign-in screen.'


class AddressIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=100)


class NewPasswordIn(TokenIn):
    password: str = Field(max_length=200)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def ready() -> bool:
    """Can a reset link be emailed at all?"""
    return not passwordless() and bool(email_notices.app_url()) and email_notices.configured()


def _send_links(email: str) -> None:
    with SessionLocal() as db:
        people = db.scalars(select(User).where(func.lower(User.email) == email, User.active.is_(True),
                                               User.password_hash != NO_PASSWORD).limit(3)).all()
        for person in people:
            db.execute(update(PasswordReset).where(PasswordReset.user_id == person.id, PasswordReset.used_at.is_(None))
                       .values(used_at=now()))
            token = secrets.token_urlsafe(32)
            db.add(PasswordReset(user_id=person.id, token_hash=_hash(token), email=email,
                                 password_fingerprint=_hash(person.password_hash),
                                 expires_at=now() + dt.timedelta(minutes=RESET_MINUTES)))
            db.commit()
            link = f'{email_notices.app_url()}/static/reset.html#{token}'
            name = person.display_name or person.username
            title = 'Set a new StudioOS password'
            words = f'This link works once, for {RESET_MINUTES} minutes, for the account "{person.username}".'
            ignore = 'If you did not ask for this, ignore this email. Your password has not changed.'
            html = email_design.card(greeting=f'Hello {name},', urgency='needs_action', title=title, items=[words],
                                     notes=[], button_url=link, button_text='Set a new password', footer=ignore)
            try:
                email_notices.sender().send(email, title, f'Hello {name},\n\n{words}\n\n{link}\n\n{ignore}\n', html=html)
            except Exception:
                log.warning('StudioOS could not email a password reset link')


def tell_changed(user_id: int, how: str) -> None:
    """Email the person whose password has just changed, so a change they did not make is noticed. It holds no link and no
    password. Sent after the answer; a mail that fails changes nothing."""
    if not email_notices.configured():
        return
    with SessionLocal() as db:
        person = db.get(User, user_id)
        email = (person.email or '').strip() if person else ''
        if not email or not email_notices.address_ok(email):
            return
        name = person.display_name or person.username
    title = 'Your StudioOS password was changed'
    words = f'{how}. You were signed out everywhere else.'
    alarm = 'If this was not you, tell the owner of the studio at once.'
    try:
        email_notices.sender().send(email, title, f'Hello {name},\n\n{words}\n\n{alarm}\n', html=email_design.card(
            greeting=f'Hello {name},', urgency='needs_action', title=title, items=[words], notes=[alarm], button_url='', button_text='', footer=''))
    except Exception:
        log.warning('StudioOS could not email that a password was changed')


@router.get('/api/auth/reset/status')
def status():
    return {'email': ready()}


@router.post('/api/auth/reset/request')
def ask(v: AddressIn, request: Request, after: BackgroundTasks, db: Session = Depends(get_db)):
    if passwordless():
        raise HTTPException(403, PASSWORDS_OFF)
    if not ready():
        raise HTTPException(400, NOT_SET_UP)
    email, ip = v.email.strip().lower(), client_ip(request)
    if not email_notices.address_ok(email):
        raise HTTPException(400, 'Enter a full email address.')
    if _recent_failures(db, 'mail-ip', ip) >= _limit('STUDIOOS_LOGIN_MAX_PER_IP', 30, db):
        raise HTTPException(429, 'Too many requests. Try again later.')
    send = _recent_failures(db, 'mail-usr', email[:120]) < PER_ADDRESS
    db.add_all([LoginAttempt(key_type='mail-ip', key=ip), LoginAttempt(key_type='mail-usr', key=email[:120])])
    db.commit()
    if send:
        after.add_task(_send_links, email)
    return {'message': SENT}


def _open(db: Session, token: str) -> tuple[PasswordReset, User]:
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == _hash(token), PasswordReset.used_at.is_(None),
                                                PasswordReset.expires_at > now()))
    person = db.get(User, row.user_id) if row else None
    if (passwordless() or person is None or not person.active or (person.email or '').strip().lower() != row.email
            or _hash(person.password_hash) != row.password_fingerprint):
        raise HTTPException(404, BAD_LINK)
    return row, person


@router.post('/api/auth/reset/info')
def info(v: TokenIn, db: Session = Depends(get_db)):
    row, person = _open(db, v.token)
    return {'name': person.display_name or person.username, 'email': row.email}


@router.post('/api/auth/reset/accept')
def accept(v: NewPasswordIn, after: BackgroundTasks, db: Session = Depends(get_db)):
    row, person = _open(db, v.token)
    try:
        check_new_password(v.password, person.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    spent = db.execute(update(PasswordReset).where(PasswordReset.id == row.id, PasswordReset.used_at.is_(None))
                       .values(used_at=now()))
    if spent.rowcount != 1:
        raise HTTPException(404, BAD_LINK)
    person.password_hash = hash_password(v.password)
    ended = end_user_sessions(db, person.id)
    db.execute(delete(LoginAttempt).where(LoginAttempt.key_type == 'user',
                                          LoginAttempt.key == person.username.casefold()[:120]))
    add_audit(db, 'forgot_password_reset', 'user', person.id,
              f'{person.username} set a new password with an emailed link; {ended} sessions ended', actor=person.username)
    db.commit()
    after.add_task(tell_changed, person.id, 'A new password was set with the link we emailed you')
    return {'ok': True}
