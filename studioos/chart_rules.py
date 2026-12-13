"""One home for the small rules every part of the books shares about accounts.

* ``account_is_postable`` / ``postable_clause``: an account takes new postings only if it is switched on,
  allows posting AND its newest profile row has not made it inactive (plan B1). Nothing outside this file
  may read ``GLAccount.active`` or ``GLAccount.posting_allowed`` to decide that; a test enforces it.
* ``next_profile``: every new ``GLAccountProfile`` row is built from the previous one, so a column that one
  ticket type does not know about is never lost (plan B2, trap T4).
"""
from __future__ import annotations

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, object_session

from .db import GLAccount, GLAccountProfile

# Every column a profile row carries except its identity and time stamp. next_profile copies all of these.
PROFILE_COPY_FIELDS = ('parent_id', 'is_group', 'nature', 'account_type', 'description', 'is_active',
                       'child_kind', 'aliases', 'party_id', 'standard_key')


def latest_profile(db: Session, account_id: int) -> GLAccountProfile | None:
    return db.scalar(select(GLAccountProfile).where(GLAccountProfile.account_id == account_id)
                     .order_by(GLAccountProfile.id.desc()).limit(1))


def account_is_postable(db: Session, account: GLAccount | None) -> bool:
    """True when new money may be posted to this account."""
    if account is None or not account.active or not account.posting_allowed:
        return False
    db = db or object_session(account)     # callers without a session at hand pass None
    prof = latest_profile(db, account.id)
    if prof is None:
        return True
    return bool(prof.is_active is None or prof.is_active) and not prof.is_group


def postable_clause():
    """SQL condition for 'this GLAccount row takes postings', for pickers and lists."""
    newest = (select(func.max(GLAccountProfile.id)).where(GLAccountProfile.account_id == GLAccount.id).correlate(GLAccount)
              .scalar_subquery())
    blocked = select(GLAccountProfile.id).where(
        GLAccountProfile.id == newest,
        (GLAccountProfile.is_active.is_(False)) | (GLAccountProfile.is_group.is_(True)))
    return and_(GLAccount.active.is_(True), GLAccount.posting_allowed.is_(True), ~blocked.exists())


def next_profile(prev: GLAccountProfile | None, *, account_id: int, ticket_id: int, **changes) -> GLAccountProfile:
    """A new profile row: every column of ``prev`` carried over, then ``changes`` applied."""
    base = {f: getattr(prev, f) for f in PROFILE_COPY_FIELDS} if prev is not None else {}
    if 'aliases' in base:
        base['aliases'] = list(base['aliases'] or [])
    unknown = set(changes) - set(PROFILE_COPY_FIELDS)
    if unknown:
        raise ValueError(f'Unknown profile field(s): {sorted(unknown)}')
    base.update(changes)
    return GLAccountProfile(account_id=account_id, ticket_id=ticket_id, **base)
