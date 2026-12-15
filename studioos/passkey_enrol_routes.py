"""Admin-made one-time sign-in links, so a person can create their first passkey with no password. See PASSKEY_PLAN.md.

Rules this file keeps:
- Only a hash of the link is stored. A link is random, expires in 24 hours, works once, and a new link cancels older unused ones.
- A link of purpose `recovery` (lost phone) also removes the person's old passkeys and signs them out everywhere.
- Using a link is throttled per network address like sign-in, and every wrong or expired link gets the same answer.
- Creating a link is an Admin action with a typed reason, written to the audit history. The owner account is never managed
  here; the owner uses the server command `python -m studioos.passkey_recover`.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .auth_routes import _managed_user, _session_cookies, client_ip
from .db import LoginAttempt, SessionLocal, User, add_audit, now
from .deps import get_db
from .passkey_models import EnrolmentLink, Passkey
from .passkey_routes import (FAIL_KEY, _b64, _client_data_challenge, _config, _new_challenge, _passkey_dict,
                             _too_many_failures, _unb64, _use_challenge, _webauthn, active_passkeys)
from .security import admin_needs_2fa, end_user_sessions, make_session, permit, user_dict
from .roles import role_lists

router = APIRouter()
LINK_HOURS = 24
PURPOSES = ('first_passkey', 'recovery', 'add_device')
BAD_LINK = 'This sign-in link is not valid or has expired. Ask the Admin for a new one.'


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_link(db: Session, target, purpose: str, reason: str, created_by: str, subject_type: str = 'user') -> tuple[str, object]:
    """Make a new link for one person (a staff User, or a client contact with subject_type='client_contact') and cancel their
    older unused ones. Returns the secret token and its expiry. The caller commits. The token is shown once and never stored."""
    if purpose not in PURPOSES:
        raise ValueError('Unknown link purpose')
    db.execute(update(EnrolmentLink).where(
        EnrolmentLink.subject_type == subject_type, EnrolmentLink.subject_id == target.id, EnrolmentLink.used_at.is_(None)
    ).values(used_at=now()).execution_options(synchronize_session=False))
    token = secrets.token_urlsafe(32)
    expires = now() + timedelta(hours=LINK_HOURS)
    db.add(EnrolmentLink(token_hash=_hash(token), subject_type=subject_type, subject_id=target.id, purpose=purpose,
                         reason=reason[:300], created_by=created_by, expires_at=expires))
    who = getattr(target, 'username', None) or getattr(target, 'name', '')
    add_audit(db, 'passkey_link_created', subject_type, target.id,
              f'Sign-in link ({purpose}) created for {who}: {reason[:300]}', actor=created_by)
    return token, expires


def link_url(token: str) -> str:
    _rp, origins = _config()
    return f'{origins[0]}/static/enrol.html#{token}'


class LinkIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    purpose: str = Field(default='first_passkey', max_length=20)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EnrolVerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    credential: dict
    label: str = Field(default='', max_length=80)


@router.post('/api/users/{user_id}/enrolment-link')
def create_enrolment_link(user_id: int, v: LinkIn, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    _config()    # a plain "not set up" answer before anything is written
    if v.purpose not in ('first_passkey', 'recovery'):
        raise HTTPException(400, 'Unknown link purpose')
    target = _managed_user(db, user_id, user)
    if not target.active:
        raise HTTPException(409, 'Reactivate this account first')
    token, expires = issue_link(db, target, v.purpose, v.reason, user.username)
    db.commit()
    return {'link': link_url(token), 'expires_at': expires.isoformat(), 'purpose': v.purpose}


def _fail_link(db: Session, ip: str):
    db.add(LoginAttempt(key_type=FAIL_KEY, key=ip))
    db.commit()
    raise HTTPException(400, BAD_LINK)


def _open_link(db: Session, token: str, ip: str):
    """The unused, unexpired link and its active person, or the same plain failure for every problem."""
    if _too_many_failures(db, ip):
        raise HTTPException(429, 'Too many tries. Try again later.')
    link = db.scalar(select(EnrolmentLink).where(EnrolmentLink.token_hash == _hash(token)))
    user = db.get(User, link.subject_id) if link and link.subject_type == 'user' else None
    valid = (link is not None and link.used_at is None and user is not None and user.active
             and link.expires_at.replace(tzinfo=None) > now().replace(tzinfo=None))
    if not valid:
        _fail_link(db, ip)
    return link, user


@router.post('/api/auth/enrol/info')
def enrol_info(v: TokenIn, request: Request):
    _config()
    with SessionLocal() as db:
        link, user = _open_link(db, v.token, client_ip(request))
        return {'display_name': user.display_name or user.username, 'purpose': link.purpose}


@router.post('/api/auth/enrol/options')
def enrol_options(v: TokenIn, request: Request):
    rp_id, _origins = _config()
    wa = _webauthn()
    st = wa.helpers.structs
    with SessionLocal() as db:
        link, user = _open_link(db, v.token, client_ip(request))
        # A recovery starts from nothing, so old passkeys are not excluded; otherwise the new device must be new.
        exclude = [] if link.purpose == 'recovery' else active_passkeys(db, user.id)
        handle = db.scalar(select(Passkey.user_handle).where(Passkey.subject_type == 'user', Passkey.subject_id == user.id,
                                                             Passkey.user_handle != '').limit(1))
        handle = handle or _b64(wa.helpers.generate_user_handle())
        challenge = _new_challenge(db, 'enrol', user, handle)
        options = wa.generate_registration_options(
            rp_id=rp_id, rp_name='StudioOS', user_name=user.username, user_display_name=user.display_name or user.username,
            user_id=_unb64(handle), challenge=challenge,
            authenticator_selection=st.AuthenticatorSelectionCriteria(
                resident_key=st.ResidentKeyRequirement.REQUIRED, user_verification=st.UserVerificationRequirement.REQUIRED),
            exclude_credentials=[st.PublicKeyCredentialDescriptor(id=_unb64(p.credential_id)) for p in exclude])
        return wa.helpers.options_to_json_dict(options)


@router.post('/api/auth/enrol/verify')
def enrol_verify(v: EnrolVerifyIn, request: Request, response: Response):
    rp_id, origins = _config()
    wa = _webauthn()
    ip = client_ip(request)
    with SessionLocal() as db:
        link, user = _open_link(db, v.token, ip)
        try:
            challenge_b64 = _client_data_challenge(v.credential)
        except Exception:
            _fail_link(db, ip)
        claimed = _use_challenge(db, challenge_b64, 'enrol', user.id)
        if not claimed:
            _fail_link(db, ip)
        try:
            verified = wa.verify_registration_response(credential=v.credential, expected_challenge=_unb64(challenge_b64),
                                                       expected_rp_id=rp_id, expected_origin=origins,
                                                       require_user_verification=True)
        except Exception:
            raise HTTPException(400, 'That passkey could not be added. Try again with the same link.')
        credential_id = _b64(verified.credential_id)
        if db.scalar(select(Passkey.id).where(Passkey.credential_id == credential_id)):
            raise HTTPException(409, 'That passkey is already registered.')
        # The link is spent only now that the passkey is good, in one step so two tries cannot both succeed.
        spent = db.execute(update(EnrolmentLink).where(
            EnrolmentLink.id == link.id, EnrolmentLink.used_at.is_(None), EnrolmentLink.expires_at > now()
        ).values(used_at=now()).execution_options(synchronize_session=False))
        if spent.rowcount != 1:
            db.rollback()
            _fail_link(db, ip)
        removed = 0
        if link.purpose == 'recovery':
            for old in active_passkeys(db, user.id):
                old.revoked_at = now()
                removed += 1
            end_user_sessions(db, user.id)
        label = (v.label.strip() or 'My passkey')[:80]
        transports = v.credential.get('response', {}).get('transports') or []
        row = Passkey(subject_type='user', subject_id=user.id, credential_id=credential_id,
                      public_key=verified.credential_public_key, sign_count=verified.sign_count,
                      user_handle=claimed.user_handle, label=label,
                      transports=','.join(str(t) for t in transports if isinstance(t, str))[:200])
        db.add(row)
        add_audit(db, 'passkey_added', 'user', user.id,
                  f'{user.username} added a passkey with a sign-in link ({link.purpose}); {removed} old passkey(s) removed',
                  actor=user.username)
        db.commit()
        token, csrf = make_session(db, user)
        _session_cookies(response, token, csrf)
        return {'user': user_dict(user), 'passkey': _passkey_dict(row), 'two_factor_setup_required': admin_needs_2fa(user), 'roles': role_lists()}
