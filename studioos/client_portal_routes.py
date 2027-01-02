"""Client portal foundation (step 1): per-project web address, one-time-code sign-in, client session.

Rules this file keeps:
- The project comes ONLY from the web address (host), never from anything the client sends.
- Client sessions are separate from staff sessions: other table, other cookie, host-only cookie (no Domain),
  and every call re-checks that the session's project is the project of the address it arrived on.
- Clients have no role and no row in `users`. This step shows a client NOTHING but their own name and the
  project name; documents, renders, approvals and chat arrive in later steps and must use `portal_context`.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func, delete, update
from sqlalchemy.orm import Session

from .auth_routes import client_ip
from .client_portal_models import ProjectPortal, ClientContact, ClientLoginCode, ClientSession
from .db import SessionLocal, AccountingEntity, Project, LoginAttempt, add_audit, now
from .deps import get_db
from .roles import CLIENT_LINK_ROLES
from . import portal_sender
from .portal_sender import send_code
from .security import permit, _naive, portal_passwordless

router = APIRouter()

SLUG = re.compile(r'^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$')
RESERVED_SLUGS = {'www', 'api', 'admin', 'app', 'portal', 'mail', 'staff', 'studio', 'static', 'docs', 'login', 'mcp', 'test', 'live'}
CODE_MINUTES = 10
WRONG_TRIES = 5
WINDOW_MINUTES = 15
SAME_ANSWER = {'message': 'If that matches a person on this project, a sign-in code has been sent.'}


def portal_domain() -> str:
    return os.getenv('STUDIOOS_PORTAL_DOMAIN', '').strip().casefold().strip('.')


def slug_from_host(host: str) -> str | None:
    """'villa-1.portal.example.com:8443' -> 'villa-1' when the domain matches; otherwise None."""
    domain = portal_domain()
    host = (host or '').strip().casefold().split(':')[0].rstrip('.')
    if not domain or not host.endswith('.' + domain):
        return None
    label = host[: -(len(domain) + 1)]
    return label if SLUG.fullmatch(label) else None


def is_portal_host(host: str) -> bool:
    """True for any address under the portal domain, valid slug or not (so junk labels are refused, not served)."""
    domain = portal_domain()
    host = (host or '').strip().casefold().split(':')[0].rstrip('.')
    return bool(domain) and (host == domain or host.endswith('.' + domain))


def _limit(name, default, db=None):
    """A portal limit: the All settings screen's value when the Admin set one there (read on the caller's session),
    otherwise the server file, otherwise the default."""
    from .settings_catalog import saved_for_env
    saved = saved_for_env(name, db)
    if saved is not None:
        return max(1, int(saved))
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def _pepper() -> bytes:
    """The secret that protects stored sign-in codes. In production it must be set (32+ characters); otherwise the portal
    refuses to issue or check codes rather than run with a known default."""
    value = os.getenv('STUDIOOS_PORTAL_PEPPER', '')
    if os.getenv('STUDIOOS_ENV', '').strip().casefold() == 'production' and len(value) < 32:
        raise HTTPException(503, 'The client portal is not set up yet')
    return (value or 'studioos-portal-v1').encode()


def _code_hash(contact_id: int, code: str) -> str:
    return hmac.new(_pepper(), f'{contact_id}:{code}'.encode(), hashlib.sha256).hexdigest()


def normalise_identifier(text: str) -> tuple[str, str]:
    """-> ('email', 'a@b.com') or ('phone', '9876543210') or ('', '')."""
    text = (text or '').strip()
    if '@' in text:
        text = text.casefold()
        return ('email', text) if re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', text) and len(text) <= 200 else ('', '')
    digits = re.sub(r'\D', '', text)
    if len(digits) >= 10:
        digits = digits[-10:]
        return ('phone', digits)
    return ('', '')


def _attempts(db, key_type, key):
    since = now() - timedelta(minutes=WINDOW_MINUTES)
    return db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.key_type == key_type, LoginAttempt.key == key, LoginAttempt.created_at >= since)) or 0


def _note(db, key_type, key):
    db.add(LoginAttempt(key_type=key_type, key=key[:120]))


def _portal_for_host(db, request) -> ProjectPortal:
    slug = slug_from_host(request.headers.get('host', ''))
    portal = db.scalar(select(ProjectPortal).where(ProjectPortal.slug == slug)) if slug else None
    project = db.get(Project, portal.project_id) if portal else None
    if not portal or not portal.enabled or not project or project.deleted_at is not None:
        raise HTTPException(404, 'Not found')
    return portal


def _cookie_flags():
    return os.getenv('STUDIOOS_SECURE_COOKIE', 'false').casefold() == 'true'


# ---------------------------------------------------------------- sign-in

class CodeRequestIn(BaseModel):
    identifier: str = Field(max_length=200)


class CodeVerifyIn(BaseModel):
    identifier: str = Field(max_length=200)
    code: str = Field(max_length=12)


def studio_name(db: Session, project_id: int) -> str:
    """The company this project belongs to in Books, or the only company there is. Empty when neither is certain."""
    company = db.scalar(select(Project.company_id).where(Project.id == project_id))
    names = db.scalars(select(AccountingEntity.name).where(AccountingEntity.id == company) if company
                       else select(AccountingEntity.name).order_by(AccountingEntity.id).limit(2)).all()
    return names[0] if len(names) == 1 else ''


@router.get('/portal-api/login/ways')
def login_ways(request: Request):
    """What the sign-in page may say before anyone signs in: whose page it is and where codes can go.
    Never the project name or anything about who may sign in."""
    with SessionLocal() as db:
        portal = _portal_for_host(db, request)
        codes = {'email': False, 'phone': False} if portal_passwordless() else portal_sender.ready()
        return {'studio': studio_name(db, portal.project_id), **codes}


NOT_BY = {'phone': 'Codes go by email here. Type your email address.', 'email': 'Codes go by phone here. Type your phone number.'}


@router.post('/portal-api/login/request')
def request_code(v: CodeRequestIn, request: Request):
    ip = client_ip(request)
    if portal_passwordless():   # clients sign in with a passkey only: send nothing, say the same words as always
        with SessionLocal() as db:
            _portal_for_host(db, request)
        return SAME_ANSWER
    with SessionLocal() as db:
        portal = _portal_for_host(db, request)
        db.execute(delete(LoginAttempt).where(LoginAttempt.created_at < now() - timedelta(days=1)))
        if _attempts(db, 'pip', ip) >= _limit('STUDIOOS_PORTAL_MAX_REQUESTS_PER_IP', 20, db):
            raise HTTPException(429, f'Too many requests. Try again in {WINDOW_MINUTES} minutes.')
        _note(db, 'pip', ip)
        via, ident = normalise_identifier(v.identifier)
        can = portal_sender.ways()
        if via and any(can.values()) and not can[via]:   # said for every address of this kind, so it tells nobody who is on the project
            db.commit()
            raise HTTPException(400, NOT_BY[via])
        contact = None
        if via:
            column = ClientContact.email if via == 'email' else ClientContact.phone
            contact = db.scalar(select(ClientContact).where(
                ClientContact.project_id == portal.project_id, ClientContact.active.is_(True), column == ident))
        if contact and _attempts(db, 'pc', str(contact.id)) < _limit('STUDIOOS_PORTAL_MAX_CODES_PER_PERSON', 5, db):
            _note(db, 'pc', str(contact.id))
            code = f'{secrets.randbelow(10**6):06d}'
            db.execute(update(ClientLoginCode).where(ClientLoginCode.contact_id == contact.id,
                                                     ClientLoginCode.used_at.is_(None)).values(used_at=now()))
            db.add(ClientLoginCode(contact_id=contact.id, code_hash=_code_hash(contact.id, code),
                                   expires_at=now() + timedelta(minutes=CODE_MINUTES)))
            db.commit()
            project = db.get(Project, portal.project_id).name
            if not send_code(contact, via, code, project, studio_name(db, portal.project_id)):
                add_audit(db, 'portal_code_not_sent', 'client_contact', contact.id,
                          'A sign-in code was made but no sending service is set up', actor='portal')
                db.commit()
        else:
            db.commit()
    return SAME_ANSWER   # identical whether or not the person exists


@router.post('/portal-api/login/verify')
def verify_code(v: CodeVerifyIn, request: Request, response: Response):
    ip = client_ip(request)
    if portal_passwordless():
        raise HTTPException(403, 'Codes are switched off. Sign in with your passkey.')
    bad = HTTPException(401, 'That code is not valid or has expired. Ask for a new one.')
    with SessionLocal() as db:
        portal = _portal_for_host(db, request)
        if _attempts(db, 'pvf', ip) >= _limit('STUDIOOS_PORTAL_MAX_BAD_CODES_PER_IP', 20, db):
            raise HTTPException(429, f'Too many wrong codes. Try again in {WINDOW_MINUTES} minutes.')
        via, ident = normalise_identifier(v.identifier)
        contact = None
        if via:
            column = ClientContact.email if via == 'email' else ClientContact.phone
            contact = db.scalar(select(ClientContact).where(
                ClientContact.project_id == portal.project_id, ClientContact.active.is_(True), column == ident))
        row = None
        if contact:
            row = db.scalar(select(ClientLoginCode).where(
                ClientLoginCode.contact_id == contact.id, ClientLoginCode.used_at.is_(None)
            ).order_by(ClientLoginCode.id.desc()).limit(1).with_for_update())
        code = re.sub(r'\D', '', v.code or '')
        ok = False
        if row and _naive(row.expires_at) > _naive(now()) and row.wrong_tries < WRONG_TRIES:
            ok = hmac.compare_digest(row.code_hash, _code_hash(contact.id, code))
            if not ok:
                row.wrong_tries += 1
                if row.wrong_tries >= WRONG_TRIES:
                    row.used_at = now()   # burnt: a new code must be requested
        if not ok:
            _note(db, 'pvf', ip)
            db.commit()
            raise bad
        row.used_at = now()
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        session_hours = _limit('STUDIOOS_PORTAL_SESSION_HOURS', 8, db)
        db.add(ClientSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), contact_id=contact.id,
                             project_id=portal.project_id, csrf_hash=hashlib.sha256(csrf.encode()).hexdigest(),
                             expires_at=now() + timedelta(hours=session_hours)))
        add_audit(db, 'portal_sign_in', 'client_contact', contact.id, f'{contact.name} signed in to the client portal', actor=f'client:{contact.id}')
        db.commit()
        name = contact.name
    secure = _cookie_flags()
    max_age = session_hours * 3600
    # No Domain attribute: the browser keeps these for this one project address only.
    response.set_cookie('studioos_portal', token, httponly=True, secure=secure, samesite='strict', max_age=max_age, path='/')
    response.set_cookie('studioos_portal_csrf', csrf, httponly=False, secure=secure, samesite='strict', max_age=max_age, path='/')
    return {'name': name}


# ---------------------------------------------------------------- the one door every later portal route must use

class PortalContext:
    def __init__(self, project_id, project_name, contact_id, contact_name):
        self.project_id, self.project_name, self.contact_id, self.contact_name = project_id, project_name, contact_id, contact_name


def portal_context(request: Request) -> PortalContext:
    """Who is this client and which project is this address? Everything the portal shows must start here."""
    with SessionLocal() as db:
        portal = _portal_for_host(db, request)
        token = request.cookies.get('studioos_portal', '')
        if not token:
            raise HTTPException(401, 'Sign in to continue')
        session = db.get(ClientSession, hashlib.sha256(token.encode()).hexdigest())
        current = _naive(now())
        if not session or _naive(session.expires_at) < current:
            raise HTTPException(401, 'Session expired. Sign in again.')
        idle = timedelta(minutes=_limit('STUDIOOS_PORTAL_IDLE_MINUTES', 120, db))
        if current - _naive(session.last_seen_at or session.created_at) > idle:
            db.delete(session); db.commit()
            raise HTTPException(401, 'Signed out after a period of inactivity. Sign in again.')
        # The session must belong to THIS address's project and to a contact of that same project.
        contact = db.get(ClientContact, session.contact_id)
        if session.project_id != portal.project_id or not contact or not contact.active or contact.project_id != portal.project_id:
            raise HTTPException(401, 'Sign in to continue')
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            csrf = request.headers.get('X-CSRF-Token', '')
            if not csrf or not hmac.compare_digest(hashlib.sha256(csrf.encode()).hexdigest(), session.csrf_hash):
                raise HTTPException(403, 'Invalid or missing CSRF token')
        if current - _naive(session.last_seen_at or session.created_at) > timedelta(seconds=60):
            session.last_seen_at = now(); db.commit()
        project = db.get(Project, portal.project_id)
        return PortalContext(project.id, project.name, contact.id, contact.name)


@router.get('/portal-api/me')
def portal_me(ctx: PortalContext = Depends(portal_context)):
    from .time_rules import studio_zone
    # The studio's time zone, so the portal shows times as the studio keeps them, not the client's computer.
    return {'name': ctx.contact_name, 'project': ctx.project_name,
            'time_zone': getattr(studio_zone(), 'key', 'Asia/Kolkata')}


@router.post('/portal-api/logout')
def portal_logout(request: Request, response: Response, ctx: PortalContext = Depends(portal_context)):
    token = request.cookies.get('studioos_portal', '')
    with SessionLocal() as db:
        db.execute(delete(ClientSession).where(ClientSession.token_hash == hashlib.sha256(token.encode()).hexdigest()))
        db.commit()
    response.delete_cookie('studioos_portal', path='/')
    response.delete_cookie('studioos_portal_csrf', path='/')
    return {'ok': True}


# ---------------------------------------------------------------- staff side (Admin only, on the normal staff address)

class PortalIn(BaseModel):
    slug: str = Field(max_length=40)
    enabled: bool = True


class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    phone: str = Field(default='', max_length=20)
    email: str = Field(default='', max_length=200)


class ContactChangeIn(BaseModel):
    """Switch a person on or off, or correct their details. Only what is given changes."""
    active: bool | None = None
    name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=200)


def _project(db, project_id):
    p = db.get(Project, project_id)
    if not p or p.deleted_at is not None:
        raise HTTPException(404, 'Project not found')
    return p


def _can_link(db: Session, user, project_id: int) -> bool:
    """The owner always; a project manager only for a project they can see."""
    from .access import can_access_project      # imported here: the portal listener loads this file before the app

    return user.role == 'admin' or (user.role in CLIENT_LINK_ROLES and can_access_project(db, user, project_id))


def _project_client(db, project_id) -> dict | None:
    """The client already on the project, so their details need not be typed again."""
    from .db import Party
    client_id = db.scalar(select(Project.client_id).where(Project.id == project_id))
    row = db.get(Party, client_id) if client_id else None
    if row is None or row.deleted_at is not None:
        return None
    phone, email = normalise_identifier(row.phone or ''), normalise_identifier(row.email or '')
    return {'name': row.name, 'phone': phone[1] if phone[0] == 'phone' else '', 'email': email[1] if email[0] == 'email' else ''}


@router.get('/api/portal/{project_id}')
def staff_portal_status(project_id: int, user=Depends(permit(*CLIENT_LINK_ROLES)), db: Session = Depends(get_db)):
    if not _can_link(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    _project(db, project_id)
    portal = db.scalar(select(ProjectPortal).where(ProjectPortal.project_id == project_id))
    contacts = db.scalars(select(ClientContact).where(ClientContact.project_id == project_id).order_by(ClientContact.id)).all()
    domain = portal_domain()
    from .passkey_models import Passkey
    have = dict(db.execute(select(Passkey.subject_id, func.count()).where(
        Passkey.subject_type == 'client_contact', Passkey.revoked_at.is_(None)).group_by(Passkey.subject_id)).all())
    return {'portal': {'slug': portal.slug, 'enabled': portal.enabled,
                       'address': f'{portal.slug}.{domain}' if domain else ''} if portal else None,
            'domain_set': bool(domain), 'codes_by': portal_sender.ready(), 'passkey_only': portal_passwordless(),
            'client': _project_client(db, project_id),
            'can_manage': user.role == 'admin',          # only the owner changes the portal itself; a manager can send links
            'contacts': [{'id': c.id, 'name': c.name, 'phone': c.phone, 'email': c.email, 'active': c.active,
                          'passkeys': have.get(c.id, 0), 'party_id': c.party_id} for c in contacts]}


@router.put('/api/portal/{project_id}')
def staff_set_portal(project_id: int, v: PortalIn, user=Depends(permit('admin')), db: Session = Depends(get_db)):
    _project(db, project_id)
    slug = v.slug.strip().casefold()
    if not SLUG.fullmatch(slug) or slug in RESERVED_SLUGS:
        raise HTTPException(422, 'Use 3 to 40 letters, numbers or hyphens, starting and ending with a letter or number, and not a reserved word')
    taken = db.scalar(select(ProjectPortal).where(ProjectPortal.slug == slug, ProjectPortal.project_id != project_id))
    if taken:
        raise HTTPException(409, 'That address is already used by another project')
    portal = db.scalar(select(ProjectPortal).where(ProjectPortal.project_id == project_id))
    if portal:
        portal.slug, portal.enabled = slug, v.enabled
    else:
        db.add(ProjectPortal(project_id=project_id, slug=slug, enabled=v.enabled, created_by=user.username))
    add_audit(db, 'portal_set', 'project', project_id, f'Client portal address {slug}, {"on" if v.enabled else "off"}', actor=user.username)
    db.commit()
    return {'slug': slug, 'enabled': v.enabled}


def _ways_in(db, project_id, phone_text, email_text, but=None) -> tuple[str, str]:
    """The phone and email a person signs in with, checked: real, at least one, and nobody else's on this project."""
    phone_kind, phone = normalise_identifier(phone_text) if phone_text.strip() else ('', '')
    email_kind, email = normalise_identifier(email_text) if email_text.strip() else ('', '')
    if (phone_text.strip() and phone_kind != 'phone') or (email_text.strip() and email_kind != 'email'):
        raise HTTPException(422, 'Enter a valid 10-digit phone number and/or email address')
    if not phone and not email:
        raise HTTPException(422, 'A phone number or an email address is needed so the client can sign in')
    for col, val in ((ClientContact.phone, phone), (ClientContact.email, email)):
        if val and db.scalar(select(ClientContact).where(ClientContact.project_id == project_id, col == val, ClientContact.active.is_(True),
                                                         ClientContact.id != (but or 0))):
            raise HTTPException(409, 'Someone on this project already uses that phone number or email')
    return phone, email


@router.post('/api/portal/{project_id}/contacts')
def staff_add_contact(project_id: int, v: ContactIn, user=Depends(permit('admin')), db: Session = Depends(get_db)):
    project = _project(db, project_id)
    phone, email = _ways_in(db, project_id, v.phone, v.email)
    # A person at the project's client: tied to that client's contact in Books (BOOKS_PROJECTS_GAPS H2).
    c = ClientContact(project_id=project_id, party_id=project.client_id, name=v.name.strip(), phone=phone, email=email,
                      created_by=user.username)
    db.add(c); db.flush()
    add_audit(db, 'portal_contact_added', 'client_contact', c.id, f'Client contact {c.name} added to project {project_id}', actor=user.username)
    db.commit()
    return {'id': c.id}


@router.patch('/api/portal/{project_id}/contacts/{contact_id}')
def staff_set_contact_active(project_id: int, contact_id: int, v: ContactChangeIn, user=Depends(permit('admin')), db: Session = Depends(get_db)):
    c = db.get(ClientContact, contact_id)
    if not c or c.project_id != project_id:
        raise HTTPException(404, 'Contact not found')
    if v.active is not None:
        c.active = v.active
        if not v.active:   # switching someone off signs them out everywhere at once
            db.execute(delete(ClientSession).where(ClientSession.contact_id == c.id))
        add_audit(db, 'portal_contact_active', 'client_contact', c.id, f'Client contact {c.name} {"on" if v.active else "off"}', actor=user.username)
    if v.name is not None or v.phone is not None or v.email is not None:
        phone, email = _ways_in(db, project_id, c.phone if v.phone is None else v.phone, c.email if v.email is None else v.email, but=c.id)
        if (phone, email) != (c.phone, c.email):
            # A code on its way to the old number or address, and anyone already signed in with it, must not get in.
            db.execute(delete(ClientSession).where(ClientSession.contact_id == c.id))
            db.execute(update(ClientLoginCode).where(ClientLoginCode.contact_id == c.id, ClientLoginCode.used_at.is_(None)).values(used_at=now()))
        c.name, c.phone, c.email = (v.name or c.name).strip(), phone, email
        add_audit(db, 'portal_contact_changed', 'client_contact', c.id, f'Client contact {c.name}: details corrected', actor=user.username)
    db.commit()
    return {'id': c.id, 'active': c.active}
