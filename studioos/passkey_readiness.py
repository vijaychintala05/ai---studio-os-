"""Is everyone ready for passwords to be switched off? Used by the pre-flight command and by start-up. See PASSKEY_PLAN.md.

Staff need two active passkeys each (so one lost phone never locks anyone out); a client contact on an enabled portal needs one.
Start-up refuses STUDIOOS_PASSWORDLESS=true / STUDIOOS_PORTAL_PASSWORDLESS=true until the list is empty, then remembers
that it was checked, so a person added later can still be enrolled with a link without stopping a restart.
A brand-new installation with only the owner account is let through: the owner gets the first link from
`python -m studioos.passkey_recover`.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from .db import Config, Project, SessionLocal, User
from .passkey_models import Passkey

STAFF_NEEDS = 2
CLIENT_NEEDS = 1


def _counts(db, subject_type):
    rows = db.execute(select(Passkey.subject_id, func.count()).where(
        Passkey.subject_type == subject_type, Passkey.revoked_at.is_(None)).group_by(Passkey.subject_id)).all()
    return {subject_id: n for subject_id, n in rows}


def staff_problems(db) -> list[str]:
    have = _counts(db, 'user')
    people = list(db.scalars(select(User).where(User.active.is_(True)).order_by(User.id)))
    if len(people) <= 1:
        return []       # a new installation: the owner uses the server recovery command
    return [f'{u.display_name or u.username} ({u.username}) has {have.get(u.id, 0)} passkey(s), needs {STAFF_NEEDS}'
            for u in people if have.get(u.id, 0) < STAFF_NEEDS]


def client_problems(db) -> list[str]:
    from .client_portal_models import ClientContact, ProjectPortal
    have = _counts(db, 'client_contact')
    rows = db.execute(select(ClientContact, Project).join(ProjectPortal, ProjectPortal.project_id == ClientContact.project_id)
                      .join(Project, Project.id == ClientContact.project_id)
                      .where(ClientContact.active.is_(True), ProjectPortal.enabled.is_(True), Project.deleted_at.is_(None))
                      .order_by(ClientContact.id)).all()
    return [f'{c.name} (client of {p.name}) has {have.get(c.id, 0)} passkey(s), needs {CLIENT_NEEDS}'
            for c, p in rows if have.get(c.id, 0) < CLIENT_NEEDS]


def problems(scope: str) -> list[str]:
    with SessionLocal() as db:
        if scope == 'staff':
            return staff_problems(db)
        if scope == 'clients':
            return client_problems(db)
        raise ValueError('scope must be staff or clients')


def _needs_setup(scope: str) -> None:
    """Switching passwords off with no passkey address set would lock everyone out, so refuse it plainly."""
    if scope == 'staff':
        from fastapi import HTTPException
        from .passkey_routes import _config
        try:
            _config()
        except HTTPException:
            raise RuntimeError('STUDIOOS_PASSWORDLESS=true needs STUDIOOS_WEBAUTHN_RP_ID and STUDIOOS_WEBAUTHN_ORIGINS set '
                               'to the staff address, or nobody could sign in. Set them, or set STUDIOOS_PASSWORDLESS=false.')
    else:
        from .client_portal_routes import portal_domain
        if not portal_domain():
            raise RuntimeError('STUDIOOS_PORTAL_PASSWORDLESS=true needs STUDIOOS_PORTAL_DOMAIN set, or no client could sign in. '
                               'Set it, or set STUDIOOS_PORTAL_PASSWORDLESS=false.')


def ensure_ready_at_start() -> None:
    """Called once at start-up. Raises RuntimeError in plain words if a switch is on before everyone is ready."""
    from .security import passwordless, portal_passwordless
    for scope, on in (('staff', passwordless()), ('clients', portal_passwordless())):
        if on:
            _needs_setup(scope)
        key = f'passwordless_checked:{scope}'
        with SessionLocal() as db:
            marked = db.get(Config, key)
            if not on:
                if marked:                       # switched back off: the next switch-on is checked again
                    db.delete(marked)
                    db.commit()
                continue
            if marked:
                continue
            found = staff_problems(db) if scope == 'staff' else client_problems(db)
            if found:
                flag = 'STUDIOOS_PASSWORDLESS' if scope == 'staff' else 'STUDIOOS_PORTAL_PASSWORDLESS'
                raise RuntimeError(
                    f'StudioOS will not start with {flag}=true yet. These people cannot sign in without a password:\n - '
                    + '\n - '.join(found)
                    + '\nGive each of them a sign-in link (Team screen) and let them add the passkeys, then start again. '
                      f'Check anytime with: python -m studioos.passkey_preflight. To go back to passwords, set {flag}=false.')
            db.add(Config(key=key, value=datetime.now(timezone.utc).isoformat()))
            db.commit()
