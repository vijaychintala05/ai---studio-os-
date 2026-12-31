"""Passkey (WebAuthn) sign-in for staff, next to the existing password sign-in. See PASSKEY_PLAN.md.

Rules this file keeps:
- A challenge is random, tied to one purpose, valid for 5 minutes and usable once (claimed with one atomic UPDATE).
- Sign-in needs user verification (fingerprint, face or PIN), the exact relying-party id and one of the listed origins.
- Every failure of the sign-in answers the same words, whether or not the passkey or person exists.
- Failed attempts are counted per network address in `login_attempts`, like password sign-in.
- Passkeys are revoked, never deleted. Adding or removing one is written to the audit history.
- Registering needs the person's password (and 2FA code if on), the same check used for other sensitive actions.
"""
from __future__ import annotations

import os
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .auth_routes import _locked_me, _limit, _session_cookies, client_ip, confirm_sensitive_action, LOGIN_WINDOW_MINUTES
from .db import LoginAttempt, User, add_audit, now
from .deps import get_db
from .passkey_models import Passkey, PasskeyChallenge
from .email_notices import email_needed, profile_needed
from .security import admin_needs_2fa, current_user, make_session, user_dict
from .roles import role_lists

router = APIRouter()
CHALLENGE_MINUTES = 5
FAIL_KEY = 'pk-ip'          # login_attempts.key_type (10 characters at most)
SAME_FAILURE = 'That passkey could not be used. Try again, or sign in another way.'


def _webauthn():
    import webauthn
    return webauthn


def _config():
    """The relying-party id and allowed origins. A 503 with plain words while they are not set."""
    rp_id = os.getenv('STUDIOOS_WEBAUTHN_RP_ID', '').strip().casefold()
    origins = [o.strip().rstrip('/') for o in os.getenv('STUDIOOS_WEBAUTHN_ORIGINS', '').split(',') if o.strip()]
    if not rp_id or not origins:
        raise HTTPException(503, 'Passkeys are not set up on this server yet.')
    return rp_id, origins


def _b64(data: bytes) -> str:
    return _webauthn().helpers.bytes_to_base64url(data)


def _unb64(text: str) -> bytes:
    return _webauthn().helpers.base64url_to_bytes(text)


def _new_challenge(db: Session, purpose: str, user: User | None = None, user_handle: str = '',
                   subject: tuple[str, int] | None = None) -> bytes:
    db.execute(delete(PasskeyChallenge).where(PasskeyChallenge.expires_at < now() - timedelta(days=1)))
    raw = _webauthn().helpers.generate_challenge()
    kind, who = subject if subject else (('user', user.id) if user else ('', None))
    db.add(PasskeyChallenge(challenge=_b64(raw), purpose=purpose, subject_type=kind,
                            subject_id=who, user_handle=user_handle,
                            expires_at=now() + timedelta(minutes=CHALLENGE_MINUTES)))
    db.commit()
    return raw


def _use_challenge(db: Session, challenge_b64: str, purpose: str, user_id: int | None = None,
                   commit: bool = True) -> PasskeyChallenge | None:
    """Claim a challenge exactly once. None if unknown, wrong purpose or person, expired or already used."""
    row = db.scalar(select(PasskeyChallenge).where(PasskeyChallenge.challenge == challenge_b64))
    if not row or row.purpose != purpose or (user_id is not None and row.subject_id != user_id):
        return None
    claimed = db.execute(update(PasskeyChallenge).where(
        PasskeyChallenge.id == row.id, PasskeyChallenge.used_at.is_(None), PasskeyChallenge.expires_at > now()
    ).values(used_at=now()).execution_options(synchronize_session=False))
    if commit:
        db.commit()
    return row if claimed.rowcount == 1 else None


def _too_many_failures(db, ip) -> bool:
    since = now() - timedelta(minutes=LOGIN_WINDOW_MINUTES)
    count = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.key_type == FAIL_KEY, LoginAttempt.key == ip, LoginAttempt.created_at >= since)) or 0
    return count >= _limit('STUDIOOS_LOGIN_MAX_PER_IP', 30, db)


def _fail(db, ip):
    db.add(LoginAttempt(key_type=FAIL_KEY, key=ip))
    db.commit()
    raise HTTPException(401, SAME_FAILURE)


def _client_data_challenge(credential: dict) -> str:
    helpers = _webauthn().helpers
    return _b64(helpers.parse_client_data_json(helpers.base64url_to_bytes(credential['response']['clientDataJSON'])).challenge)


def active_passkeys(db: Session, user_id: int, subject_type: str = 'user'):
    return list(db.scalars(select(Passkey).where(
        Passkey.subject_type == subject_type, Passkey.subject_id == user_id, Passkey.revoked_at.is_(None)).order_by(Passkey.id)))


def _passkey_dict(p: Passkey):
    return {'id': p.id, 'label': p.label, 'transports': p.transports,
            'created_at': p.created_at.isoformat() if p.created_at else None,
            'last_used_at': p.last_used_at.isoformat() if p.last_used_at else None}


class CredentialIn(BaseModel):
    credential: dict


class RegisterOptionsIn(BaseModel):
    password: str = Field(default='', max_length=200)
    code: str = Field(default='', max_length=40)
    passkey: dict | None = None      # a passkey answer from /api/auth/passkey/confirm/options, instead of password and code


class RegisterVerifyIn(BaseModel):
    credential: dict
    label: str = Field(default='', max_length=80)


@router.get('/api/auth/passkey/status')
def passkey_status():
    from .security import passwordless
    try:
        _config()
        return {'available': True, 'passwordless': passwordless()}
    except HTTPException:
        return {'available': False, 'passwordless': False}


# ---- sign-in -----------------------------------------------------------------
@router.post('/api/auth/passkey/login/options')
def login_options(request: Request):
    from .db import SessionLocal
    rp_id, _origins = _config()
    wa = _webauthn()
    with SessionLocal() as db:
        if _too_many_failures(db, client_ip(request)):
            raise HTTPException(429, f'Too many failed sign-ins. Try again in {LOGIN_WINDOW_MINUTES} minutes.')
        challenge = _new_challenge(db, 'login')
    options = wa.generate_authentication_options(rp_id=rp_id, challenge=challenge,
                                                 user_verification=wa.helpers.structs.UserVerificationRequirement.REQUIRED)
    return wa.helpers.options_to_json_dict(options)


@router.post('/api/auth/passkey/login/verify')
def login_verify(v: CredentialIn, request: Request, response: Response):
    from .db import SessionLocal
    rp_id, origins = _config()
    wa = _webauthn()
    ip = client_ip(request)
    with SessionLocal() as db:
        if _too_many_failures(db, ip):
            raise HTTPException(429, f'Too many failed sign-ins. Try again in {LOGIN_WINDOW_MINUTES} minutes.')
        try:
            challenge_b64 = _client_data_challenge(v.credential)
            credential_id = str(v.credential['id'])
            parsed = wa.helpers.parse_authentication_credential_json(v.credential)
        except Exception:
            _fail(db, ip)
        passkey = db.scalar(select(Passkey).where(Passkey.credential_id == credential_id,
                                                  Passkey.subject_type == 'user', Passkey.revoked_at.is_(None)))
        user = db.get(User, passkey.subject_id) if passkey else None
        handle = parsed.response.user_handle
        handle_ok = handle is None or (passkey is not None and _b64(handle) == passkey.user_handle)
        # The challenge is claimed first, so a failed attempt can never be replayed.
        if not _use_challenge(db, challenge_b64, 'login') or not passkey or not user or not user.active or not handle_ok:
            _fail(db, ip)
        try:
            verified = wa.verify_authentication_response(
                credential=v.credential, expected_challenge=_unb64(challenge_b64), expected_rp_id=rp_id,
                expected_origin=origins, credential_public_key=passkey.public_key,
                credential_current_sign_count=passkey.sign_count, require_user_verification=True)
        except Exception:
            _fail(db, ip)
        passkey.sign_count = verified.new_sign_count
        passkey.last_used_at = now()
        db.commit()
        token, csrf = make_session(db, user)
        add_audit(db, 'passkey_login', 'user', user.id, f'{user.username} signed in with a passkey', actor=user.username)
        db.commit()
        _session_cookies(response, token, csrf)
        return {'user': user_dict(user), 'two_factor_setup_required': admin_needs_2fa(user), 'email_needed': email_needed(user), 'profile_needed': profile_needed(user), 'roles': role_lists()}


# ---- confirming a sensitive action with a passkey ------------------------------
@router.post('/api/auth/passkey/confirm/options')
def confirm_options(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A fresh challenge for the signed-in person's own passkeys. The answer goes with the sensitive request itself."""
    rp_id, _origins = _config()
    wa = _webauthn()
    mine = active_passkeys(db, user.id)
    if not mine:
        raise HTTPException(409, 'You have no passkey yet. Add one first, or confirm with your password.')
    challenge = _new_challenge(db, 'confirm', user)
    st = wa.helpers.structs
    options = wa.generate_authentication_options(
        rp_id=rp_id, challenge=challenge, user_verification=st.UserVerificationRequirement.REQUIRED,
        allow_credentials=[st.PublicKeyCredentialDescriptor(id=_unb64(p.credential_id)) for p in mine])
    return wa.helpers.options_to_json_dict(options)


def verify_confirmation(db: Session, user: User, credential: dict) -> None:
    """Check a passkey answer given with a sensitive request. Raises 403 with one plain message on any problem.
    The caller's transaction (and any row lock it holds) is not committed here."""
    rp_id, origins = _config()
    wa = _webauthn()
    bad = HTTPException(403, 'The passkey check did not work. Try again.')
    try:
        challenge_b64 = _client_data_challenge(credential)
        parsed = wa.helpers.parse_authentication_credential_json(credential)
        credential_id = str(credential['id'])
    except Exception:
        raise bad
    passkey = db.scalar(select(Passkey).where(Passkey.credential_id == credential_id, Passkey.subject_type == 'user',
                                              Passkey.subject_id == user.id, Passkey.revoked_at.is_(None)))
    handle = parsed.response.user_handle
    if not passkey or (handle is not None and _b64(handle) != passkey.user_handle):
        raise bad
    if not _use_challenge(db, challenge_b64, 'confirm', user.id, commit=False):
        raise bad
    try:
        verified = wa.verify_authentication_response(
            credential=credential, expected_challenge=_unb64(challenge_b64), expected_rp_id=rp_id, expected_origin=origins,
            credential_public_key=passkey.public_key, credential_current_sign_count=passkey.sign_count,
            require_user_verification=True)
    except Exception:
        raise bad
    passkey.sign_count = verified.new_sign_count
    passkey.last_used_at = now()


# ---- a signed-in person manages their own passkeys ---------------------------
@router.get('/api/auth/passkeys')
def my_passkeys(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_passkey_dict(p) for p in active_passkeys(db, user.id)]


@router.post('/api/auth/passkeys/register/options')
def register_options(v: RegisterOptionsIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rp_id, _origins = _config()
    wa = _webauthn()
    me = _locked_me(db, user)
    confirm_sensitive_action(db, me, request, v.password, v.code, v.passkey)
    db.commit()
    everything = list(db.scalars(select(Passkey).where(Passkey.subject_type == 'user', Passkey.subject_id == me.id)))
    handle = next((p.user_handle for p in everything if p.user_handle), '') or _b64(wa.helpers.generate_user_handle())
    challenge = _new_challenge(db, 'register', me, handle)
    st = wa.helpers.structs
    options = wa.generate_registration_options(
        rp_id=rp_id, rp_name='StudioOS', user_name=me.username, user_display_name=me.display_name or me.username,
        user_id=_unb64(handle), challenge=challenge,
        authenticator_selection=st.AuthenticatorSelectionCriteria(
            resident_key=st.ResidentKeyRequirement.REQUIRED, user_verification=st.UserVerificationRequirement.REQUIRED),
        exclude_credentials=[st.PublicKeyCredentialDescriptor(id=_unb64(p.credential_id)) for p in active_passkeys(db, me.id)])
    return wa.helpers.options_to_json_dict(options)


@router.post('/api/auth/passkeys/register/verify')
def register_verify(v: RegisterVerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rp_id, origins = _config()
    wa = _webauthn()
    me = _locked_me(db, user)
    try:
        challenge_b64 = _client_data_challenge(v.credential)
    except Exception:
        raise HTTPException(400, 'That passkey could not be added. Start again.')
    claimed = _use_challenge(db, challenge_b64, 'register', me.id)
    if not claimed:
        raise HTTPException(400, 'That passkey request has expired. Start again.')
    try:
        verified = wa.verify_registration_response(credential=v.credential, expected_challenge=_unb64(challenge_b64),
                                                   expected_rp_id=rp_id, expected_origin=origins,
                                                   require_user_verification=True)
    except Exception:
        raise HTTPException(400, 'That passkey could not be added. Try again.')
    credential_id = _b64(verified.credential_id)
    if db.scalar(select(Passkey.id).where(Passkey.credential_id == credential_id)):
        raise HTTPException(409, 'That passkey is already registered.')
    handle = claimed.user_handle
    transports = v.credential.get('response', {}).get('transports') or []
    label = v.label.strip() or 'My passkey'
    row = Passkey(subject_type='user', subject_id=me.id, credential_id=credential_id,
                  public_key=verified.credential_public_key, sign_count=verified.sign_count, user_handle=handle,
                  transports=','.join(str(t) for t in transports if isinstance(t, str))[:200], label=label[:80])
    db.add(row)
    add_audit(db, 'passkey_added', 'user', me.id, f'{me.username} added a passkey: {label[:80]}', actor=me.username)
    db.commit()
    return _passkey_dict(row)


@router.delete('/api/auth/passkeys/{passkey_id}')
def revoke_passkey(passkey_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    me = _locked_me(db, user)
    row = db.get(Passkey, passkey_id)
    if not row or row.subject_type != 'user' or row.subject_id != me.id or row.revoked_at is not None:
        raise HTTPException(404, 'Passkey not found')
    if len(active_passkeys(db, me.id)) <= 1:
        raise HTTPException(409, 'Keep at least one passkey. Add another one first.')
    row.revoked_at = now()
    add_audit(db, 'passkey_removed', 'user', me.id, f'{me.username} removed the passkey: {row.label}', actor=me.username)
    db.commit()
    return {'ok': True}
