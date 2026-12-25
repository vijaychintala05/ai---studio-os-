"""My profile (each person looks after their own name, photo and details) and email invitations from the owner.

Profile rules: a person changes only their own record. The name is how tasks are matched to people (access.py), so it may
not repeat another person's name or username, and cannot change while open tasks are assigned under it. Job, pay and
emergency contact stay on the People screen, where changes are approved.

Invitation rules: only the Admin invites, never to the Admin role. The link works once, for 7 days; only its fingerprint
is stored. No account exists until the invited person opens the link and chooses their own username and password."""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from . import email_notices
from .db import Invitation, Task, User, UserProfile, add_audit, now
from .deps import get_db
from .form_fields import PERSON_FIELDS, details
from .validators import iso_day
from .security import current_user, hash_password, check_new_password, make_session, passwordless, permit, user_dict, ROLES
from .work_rules_core import CLOSED_TASK_STATUSES

router = APIRouter(tags=['Profile and invitations'])
MAX_PHOTO = 1_000_000
INVITE_DAYS = 7
BAD_INVITE = 'This invitation link is not valid any more. Ask the owner to send a new one.'


class ProfileIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=150)
    phone: str = Field(default='', max_length=30)
    address: str = Field(default='', max_length=500)
    date_of_birth: str = Field(default='', max_length=10)
    about: str = Field(default='', max_length=500)


class PhotoIn(BaseModel):
    photo_base64: str = Field(max_length=1_400_000)   # '' removes the photo


class InviteIn(BaseModel):
    email: str = Field(max_length=200)
    name: str = Field(min_length=1, max_length=150)
    role: str


class TokenIn(BaseModel):
    token: str = Field(max_length=100)


class AcceptIn(TokenIn):
    username: str = Field(min_length=3, max_length=100, pattern=r'^[A-Za-z0-9._-]+$')
    password: str = Field(min_length=12, max_length=200)


def name_taken(db: Session, name: str, except_id: int = 0) -> bool:
    key = name.strip().casefold()
    return any(key in ((u.username or '').casefold(), (u.display_name or '').strip().casefold())
               for u in db.scalars(select(User).where(User.id != except_id)))


def _profile(db: Session, me: User) -> dict:
    row = db.get(UserProfile, me.id)
    photo = f'data:{row.photo_type};base64,{base64.b64encode(row.photo).decode()}' if row and row.photo else ''
    return {'display_name': me.display_name or '', 'username': me.username, 'email': me.email or '', 'phone': me.phone or '',
            'address': row.address if row else '', 'date_of_birth': row.date_of_birth if row else '',
            'about': row.about if row else '', 'photo': photo}


def _row(db: Session, user_id: int) -> UserProfile:
    row = db.get(UserProfile, user_id)
    if row is None:
        row = UserProfile(user_id=user_id)
        db.add(row)
    return row


@router.get('/api/me/profile')
def my_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _profile(db, db.get(User, user.id))


@router.put('/api/me/profile')
def save_profile(v: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    me = db.get(User, user.id)
    name = v.display_name.strip()
    if not name:
        raise HTTPException(400, 'Enter your name.')
    try:
        phone = details({'phone': v.phone}, {'phone': PERSON_FIELDS['phone']}).get('phone')
        born = iso_day(v.date_of_birth, 'Date of birth', required=False)
        born = born.isoformat() if born else ''
    except ValueError as e:
        raise HTTPException(400, str(e))
    old = (me.display_name or '').strip()
    if name != old:
        if name_taken(db, name, me.id):
            raise HTTPException(409, 'Someone else already uses that name.')
        if name.casefold() != old.casefold() and old and old.casefold() != me.username.casefold() and db.scalar(
                select(Task.id).where(func.lower(func.trim(Task.assignee)) == old.lower(), Task.deleted_at.is_(None),
                                      Task.status.notin_(CLOSED_TASK_STATUSES)).limit(1)):
            raise HTTPException(409, 'Open tasks are assigned to your current name. Ask the owner to move them first.')
        me.display_name = name
    me.phone = phone
    row = _row(db, me.id)
    row.address, row.date_of_birth, row.about = v.address.strip(), born, v.about.strip()
    add_audit(db, 'update', 'user', me.id, f'{me.username} updated their own profile', actor=me.username)
    db.commit()
    return _profile(db, me)


@router.put('/api/me/profile/photo')
def save_photo(v: PhotoIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    raw, kind = b'', ''
    if v.photo_base64:
        try:
            raw = base64.b64decode(v.photo_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, 'That picture could not be read.')
        kind = ('image/jpeg' if raw.startswith(b'\xff\xd8\xff') else
                'image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else '')
        if not kind or len(raw) > MAX_PHOTO:
            raise HTTPException(400, 'Use a JPG or PNG picture under 1 MB.')
    row = _row(db, user.id)
    row.photo, row.photo_type = raw or None, kind
    add_audit(db, 'update', 'user', user.id, f'{user.username} changed their profile photo', actor=user.username)
    db.commit()
    return _profile(db, db.get(User, user.id))


@router.get('/api/people-photos')
def people_photos(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Photos to show beside a task's assignee, looked up the way tasks name people: display name or username."""
    out = {}
    rows = db.execute(select(User, UserProfile).join(UserProfile, UserProfile.user_id == User.id)
                      .where(User.active.is_(True), UserProfile.photo.is_not(None)))
    for person, profile in rows:
        src = f'data:{profile.photo_type};base64,{base64.b64encode(profile.photo).decode()}'
        for key in (person.username, person.display_name):
            if key and key.strip():
                out[key.strip().lower()] = src
    return out


# ------------------------------------------------------------------ invitations

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _open(db: Session, token: str) -> Invitation:
    row = db.scalar(select(Invitation).where(Invitation.token_hash == _hash(token), Invitation.used_at.is_(None),
                                             Invitation.expires_at > now()))
    if row is None or passwordless():
        raise HTTPException(404, BAD_INVITE)
    return row


@router.get('/api/invitations')
def invitations(user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    rows = db.scalars(select(Invitation).where(Invitation.used_at.is_(None), Invitation.expires_at > now())
                      .order_by(Invitation.id.desc()))
    return [{'id': r.id, 'email': r.email, 'name': r.name, 'role': r.role} for r in rows]


@router.post('/api/invitations')
def invite(v: InviteIn, request: Request, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    email, name = v.email.strip().lower(), v.name.strip()
    if passwordless():
        raise HTTPException(400, 'Passwords are switched off. Use Add person, which makes a passkey link.')
    if v.role not in ROLES or v.role == 'admin':
        raise HTTPException(400, 'Choose a role other than Admin.')
    if not email_notices.address_ok(email):
        raise HTTPException(400, 'Enter a full email address.')
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(409, 'Someone in StudioOS already has that email.')
    if not name or name_taken(db, name):
        raise HTTPException(409, 'Someone else already uses that name.')
    db.execute(update(Invitation).where(Invitation.email == email, Invitation.used_at.is_(None)).values(used_at=now()))
    token = secrets.token_urlsafe(32)
    db.add(Invitation(token_hash=_hash(token), email=email, name=name, role=v.role, created_by=user.username,
                      expires_at=now() + dt.timedelta(days=INVITE_DAYS)))
    add_audit(db, 'create', 'invitation', 0, f'Invited {email} as {v.role}', actor=user.username)
    db.commit()
    base = email_notices.app_url() or str(request.base_url).rstrip('/')
    link = f'{base}/static/invite.html#{token}'
    sent = False
    mail = email_notices.sender()
    if email_notices.app_url() and mail.configured():
        try:
            mail.send(email, 'You are invited to StudioOS',
                      f'Hello {name},\n\nYou are invited to join StudioOS. Open this link to make your account '
                      f'(it works once, for {INVITE_DAYS} days):\n{link}\n')
            sent = True
        except Exception:   # the owner still gets the link to pass on
            sent = False
    return {'sent': sent, 'link': link}


@router.delete('/api/invitations/{invitation_id}')
def cancel(invitation_id: int, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    row = db.get(Invitation, invitation_id)
    if row is None or row.used_at is not None:
        raise HTTPException(404, 'Invitation not found')
    row.used_at = now()
    add_audit(db, 'delete', 'invitation', row.id, f'Cancelled the invitation for {row.email}', actor=user.username)
    db.commit()
    return {'cancelled': True}


@router.post('/api/auth/invite/info')
def invite_info(v: TokenIn, db: Session = Depends(get_db)):
    row = _open(db, v.token)
    return {'name': row.name, 'email': row.email}


@router.post('/api/auth/invite/accept')
def accept(v: AcceptIn, response: Response, db: Session = Depends(get_db)):
    row = _open(db, v.token)
    if db.scalar(select(User.id).where(func.lower(User.username) == v.username.lower())) or name_taken(db, v.username):
        raise HTTPException(409, 'That username is taken. Choose another.')
    if name_taken(db, row.name) or db.scalar(select(User.id).where(func.lower(User.email) == row.email)):
        raise HTTPException(409, BAD_INVITE)
    try:
        check_new_password(v.password, v.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    spent = db.execute(update(Invitation).where(Invitation.id == row.id, Invitation.used_at.is_(None)).values(used_at=now()))
    if spent.rowcount != 1:
        raise HTTPException(404, BAD_INVITE)
    person = User(username=v.username, display_name=row.name, role=row.role, email=row.email,
                  password_hash=hash_password(v.password))
    db.add(person)
    db.flush()
    add_audit(db, 'create', 'user', person.id, f'{v.username} accepted an invitation from {row.created_by}', actor=v.username)
    token, csrf = make_session(db, person)
    from .auth_routes import _session_cookies
    _session_cookies(response, token, csrf)
    return {'user': user_dict(person)}
