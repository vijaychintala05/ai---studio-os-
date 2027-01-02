"""Passkeys for clients of the client portal. See PASSKEY_PLAN.md and client_portal_routes.py (read its notes first).

Rules this file keeps:
- A client passkey belongs to ONE contact of ONE project. Its relying-party id is that project's own portal address
  (for example villa-one.portal.example.com), so the browser itself will not offer it on any other project's address.
  The server also checks that the contact's project is the project of the address the request arrived on.
- The address (and so the relying-party id) comes only from the Host header of an enabled portal, never from the request body.
- Staff cannot create a passkey FOR a client. The Admin, or a manager on a project they can see, makes a one-time link; the client
  opens it and creates their own. Every link is recorded in the audit history with who made it and why.
- Sign-in answers are the same for every failure. Failures are counted per network address like the code sign-in.
- Clients never get any new write ability: this file only signs people in. What a client may write stays pinned elsewhere.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from .auth_routes import client_ip
from .client_portal_models import ClientContact, ClientSession, ProjectPortal
from .client_portal_routes import (WINDOW_MINUTES, _attempts, _can_link, _cookie_flags, _limit, _note, _portal_for_host,
                                  portal_domain, studio_name)
from .db import Project, SessionLocal, add_audit, now
from .deps import get_db
from .passkey_enrol_routes import BAD_LINK, EnrolmentLink, _hash, issue_link
from .passkey_models import Passkey
from .passkey_routes import (_b64, _client_data_challenge, _new_challenge, _unb64, _use_challenge, _webauthn, active_passkeys)
from .roles import CLIENT_LINK_ROLES
from .security import permit, portal_passwordless

router = APIRouter()
SUBJECT = 'client_contact'
SAME_FAILURE = 'That passkey could not be used. Ask your studio for a new sign-in link.'
FAIL_KEY = 'ppk'      # login_attempts.key_type: wrong passkey or link tries, per network address


def _address(request: Request) -> tuple[str, str]:
    """(relying-party id, origin) of the portal address this request arrived on. Call only after _portal_for_host."""
    host = request.headers.get('host', '').strip().casefold().rstrip('.')
    return host.split(':')[0], f'https://{host}'


def _too_many(db, ip) -> bool:
    return _attempts(db, FAIL_KEY, ip) >= _limit('STUDIOOS_PORTAL_MAX_BAD_CODES_PER_IP', 20, db)


def _fail(db, ip, status=401, detail=SAME_FAILURE):
    _note(db, FAIL_KEY, ip)
    db.commit()
    raise HTTPException(status, detail)


def _start_session(db, contact, portal, response: Response) -> None:
    """The same client session and cookies the code sign-in makes (client_portal_routes.verify_code)."""
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.add(ClientSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), contact_id=contact.id,
                         project_id=portal.project_id, csrf_hash=hashlib.sha256(csrf.encode()).hexdigest(),
                         expires_at=now() + timedelta(hours=_limit('STUDIOOS_PORTAL_SESSION_HOURS', 8, db))))
    add_audit(db, 'portal_sign_in', SUBJECT, contact.id, f'{contact.name} signed in to the client portal with a passkey',
              actor=f'client:{contact.id}')
    db.commit()
    secure = _cookie_flags()
    response.set_cookie('studioos_portal', token, httponly=True, secure=secure, samesite='strict', max_age=28800, path='/')
    response.set_cookie('studioos_portal_csrf', csrf, httponly=False, secure=secure, samesite='strict', max_age=28800, path='/')


class CredentialIn(BaseModel):
    credential: dict


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EnrolVerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    credential: dict


@router.get('/portal-api/passkey/status')
def portal_passkey_status(request: Request):
    with SessionLocal() as db:
        _portal_for_host(db, request)
    return {'available': True, 'passkey_only': portal_passwordless()}


# ---- sign-in -------------------------------------------------------------------------------------------------
@router.post('/portal-api/passkey/login/options')
def login_options(request: Request):
    wa = _webauthn()
    with SessionLocal() as db:
        _portal_for_host(db, request)
        if _too_many(db, client_ip(request)):
            raise HTTPException(429, f'Too many tries. Try again in {WINDOW_MINUTES} minutes.')
        rp_id, _origin = _address(request)
        challenge = _new_challenge(db, 'login', subject=(SUBJECT, None))
    options = wa.generate_authentication_options(rp_id=rp_id, challenge=challenge,
                                                 user_verification=wa.helpers.structs.UserVerificationRequirement.REQUIRED)
    return wa.helpers.options_to_json_dict(options)


@router.post('/portal-api/passkey/login/verify')
def login_verify(v: CredentialIn, request: Request, response: Response):
    wa = _webauthn()
    ip = client_ip(request)
    with SessionLocal() as db:
        portal = _portal_for_host(db, request)
        if _too_many(db, ip):
            raise HTTPException(429, f'Too many tries. Try again in {WINDOW_MINUTES} minutes.')
        rp_id, origin = _address(request)
        try:
            challenge_b64 = _client_data_challenge(v.credential)
            credential_id = str(v.credential['id'])
            parsed = wa.helpers.parse_authentication_credential_json(v.credential)
        except Exception:
            _fail(db, ip)
        passkey = db.scalar(select(Passkey).where(Passkey.credential_id == credential_id, Passkey.subject_type == SUBJECT,
                                                  Passkey.revoked_at.is_(None)))
        contact = db.get(ClientContact, passkey.subject_id) if passkey else None
        handle = parsed.response.user_handle
        handle_ok = handle is None or (passkey is not None and _b64(handle) == passkey.user_handle)
        # Only a contact of THIS address's project, who is switched on, may come in here.
        belongs = bool(contact and contact.active and contact.project_id == portal.project_id)
        challenge = _use_challenge(db, challenge_b64, 'login')
        if not challenge or challenge.subject_type != SUBJECT or not passkey or not belongs or not handle_ok:
            _fail(db, ip)
        try:
            verified = wa.verify_authentication_response(
                credential=v.credential, expected_challenge=_unb64(challenge_b64), expected_rp_id=rp_id,
                expected_origin=origin, credential_public_key=passkey.public_key,
                credential_current_sign_count=passkey.sign_count, require_user_verification=True)
        except Exception:
            _fail(db, ip)
        passkey.sign_count = verified.new_sign_count
        passkey.last_used_at = now()
        db.commit()
        _start_session(db, contact, portal, response)
        return {'name': contact.name}


# ---- the Admin makes a one-time link; the client opens it on their own device ---------------------------------
class LinkIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)
    purpose: str = Field(default='first_passkey', max_length=20)


@router.post('/api/portal/{project_id}/contacts/{contact_id}/enrolment-link')
def staff_make_link(project_id: int, contact_id: int, v: LinkIn, user=Depends(permit(*CLIENT_LINK_ROLES)),
                    db: Session = Depends(get_db)):
    if not _can_link(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    if v.purpose not in ('first_passkey', 'recovery'):
        raise HTTPException(400, 'Unknown link purpose')
    contact = db.get(ClientContact, contact_id)
    portal = db.scalar(select(ProjectPortal).where(ProjectPortal.project_id == project_id))
    if not contact or contact.project_id != project_id:
        raise HTTPException(404, 'Contact not found')
    if not contact.active:
        raise HTTPException(409, 'Switch this person on first')
    if not portal or not portal.enabled or not portal_domain():
        raise HTTPException(409, 'Set up and switch on this project\'s portal address first')
    token, expires = issue_link(db, contact, v.purpose, v.reason, user.username, subject_type=SUBJECT)
    db.commit()
    return {'link': f'https://{portal.slug}.{portal_domain()}/portal-api/ui/enrol.html#{token}',
            'expires_at': expires.isoformat(), 'purpose': v.purpose}


def _open_link(db, token, request, ip):
    """The unused, unexpired link and its active contact - and only on the address of that contact's own project."""
    portal = _portal_for_host(db, request)
    if _too_many(db, ip):
        raise HTTPException(429, f'Too many tries. Try again in {WINDOW_MINUTES} minutes.')
    link = db.scalar(select(EnrolmentLink).where(EnrolmentLink.token_hash == _hash(token),
                                                 EnrolmentLink.subject_type == SUBJECT))
    contact = db.get(ClientContact, link.subject_id) if link else None
    valid = (link is not None and link.used_at is None and contact is not None and contact.active
             and contact.project_id == portal.project_id
             and link.expires_at.replace(tzinfo=None) > now().replace(tzinfo=None))
    if not valid:
        _fail(db, ip, 400, BAD_LINK)
    return link, contact, portal


@router.post('/portal-api/passkey/enrol/info')
def enrol_info(v: TokenIn, request: Request):
    with SessionLocal() as db:
        link, contact, _portal = _open_link(db, v.token, request, client_ip(request))
        # Said only to the holder of the link: whose page this is, so they know who is asking.
        return {'display_name': contact.name, 'purpose': link.purpose, 'studio': studio_name(db, contact.project_id),
                'project': getattr(db.get(Project, contact.project_id), 'name', '')}


@router.post('/portal-api/passkey/enrol/options')
def enrol_options(v: TokenIn, request: Request):
    wa = _webauthn()
    st = wa.helpers.structs
    with SessionLocal() as db:
        link, contact, _portal = _open_link(db, v.token, request, client_ip(request))
        rp_id, _origin = _address(request)
        exclude = [] if link.purpose == 'recovery' else active_passkeys(db, contact.id, SUBJECT)
        handle = db.scalar(select(Passkey.user_handle).where(Passkey.subject_type == SUBJECT, Passkey.subject_id == contact.id,
                                                             Passkey.user_handle != '').limit(1))
        handle = handle or _b64(wa.helpers.generate_user_handle())
        challenge = _new_challenge(db, 'enrol', user_handle=handle, subject=(SUBJECT, contact.id))
        options = wa.generate_registration_options(
            rp_id=rp_id, rp_name='Client portal', user_name=contact.email or contact.phone or f'client-{contact.id}',
            user_display_name=contact.name, user_id=_unb64(handle), challenge=challenge,
            authenticator_selection=st.AuthenticatorSelectionCriteria(
                resident_key=st.ResidentKeyRequirement.REQUIRED, user_verification=st.UserVerificationRequirement.REQUIRED),
            exclude_credentials=[st.PublicKeyCredentialDescriptor(id=_unb64(p.credential_id)) for p in exclude])
        return wa.helpers.options_to_json_dict(options)


@router.post('/portal-api/passkey/enrol/verify')
def enrol_verify(v: EnrolVerifyIn, request: Request, response: Response):
    wa = _webauthn()
    ip = client_ip(request)
    with SessionLocal() as db:
        link, contact, portal = _open_link(db, v.token, request, ip)
        rp_id, origin = _address(request)
        try:
            challenge_b64 = _client_data_challenge(v.credential)
        except Exception:
            _fail(db, ip, 400, BAD_LINK)
        claimed = _use_challenge(db, challenge_b64, 'enrol', contact.id)
        if not claimed or claimed.subject_type != SUBJECT:
            _fail(db, ip, 400, BAD_LINK)
        try:
            verified = wa.verify_registration_response(credential=v.credential, expected_challenge=_unb64(challenge_b64),
                                                       expected_rp_id=rp_id, expected_origin=origin,
                                                       require_user_verification=True)
        except Exception:
            raise HTTPException(400, 'That passkey could not be added. Try again with the same link.')
        credential_id = _b64(verified.credential_id)
        if db.scalar(select(Passkey.id).where(Passkey.credential_id == credential_id)):
            raise HTTPException(409, 'That passkey is already registered.')
        spent = db.execute(update(EnrolmentLink).where(
            EnrolmentLink.id == link.id, EnrolmentLink.used_at.is_(None), EnrolmentLink.expires_at > now()
        ).values(used_at=now()).execution_options(synchronize_session=False))
        if spent.rowcount != 1:
            db.rollback()
            _fail(db, ip, 400, BAD_LINK)
        removed = 0
        if link.purpose == 'recovery':
            for old in active_passkeys(db, contact.id, SUBJECT):
                old.revoked_at = now()
                removed += 1
            db.execute(delete(ClientSession).where(ClientSession.contact_id == contact.id))
        transports = v.credential.get('response', {}).get('transports') or []
        db.add(Passkey(subject_type=SUBJECT, subject_id=contact.id, credential_id=credential_id,
                       public_key=verified.credential_public_key, sign_count=verified.sign_count,
                       user_handle=claimed.user_handle, label='Client device',
                       transports=','.join(str(t) for t in transports if isinstance(t, str))[:200]))
        add_audit(db, 'passkey_added', SUBJECT, contact.id,
                  f'{contact.name} added a passkey with a sign-in link ({link.purpose}); {removed} old passkey(s) removed',
                  actor=f'client:{contact.id}')
        db.commit()
        _start_session(db, contact, portal, response)
        return {'name': contact.name}
