"""Settings > All settings: every setting StudioOS has, in one place (Admin only).

Read and change: Admin only. Each change and reset writes an audit entry with the old and the new value. Settings are
not business records (the settings table is outside the approval-ticket guard, like the AI provider choice and the
document look); settings that are business rules (budget breach mode, view approval) keep their change requests and
are only drafted from here. Secrets are never returned, only whether they are set.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import settings_catalog as C
from .db import Audit, User, add_audit
from .deps import get_db
from .roles import ADMIN_ONLY
from .security import permit

router = APIRouter(prefix='/api/settings/all', tags=['All settings (Admin)'])

HISTORY_LIMIT = 50


class SettingIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    value: str | int | bool = Field(...)


def _spec(key: str) -> C.Setting:
    spec = C.BY_KEY.get(key)
    if spec is None:
        raise HTTPException(404, 'There is no setting with that name.')
    return spec


@router.get('')
def all_settings(user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    return C.catalog(db)


@router.get('/history')
def history(user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    """The latest setting changes, newest first (from the audit log, which cannot be edited)."""
    rows = db.scalars(select(Audit).where(Audit.entity_type == 'setting')
                      .order_by(Audit.created_at.desc(), Audit.id.desc()).limit(HISTORY_LIMIT))
    return [{'id': r.id, 'when': r.created_at.isoformat() if r.created_at else None, 'who': r.actor,
             'what': r.description} for r in rows]


@router.put('/{key}')
def change(key: str, v: SettingIn, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    spec = _spec(key)
    try:
        old, new = C.save(db, key, v.value)
    except PermissionError as ex:
        raise HTTPException(409, str(ex)) from None
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from None
    add_audit(db, 'update', 'setting', 0,
              f'Changed "{spec.label}" from {C.display(spec, old)} to {C.display(spec, new)}'[:700], actor=user.username)
    db.commit()
    return {**C.describe(spec, db), 'message': f'Saved. {spec.label} is now {C.display(spec, new)}.'}


@router.delete('/{key}')
def reset(key: str, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    spec = _spec(key)
    try:
        old = C.reset(db, key)
    except PermissionError as ex:
        raise HTTPException(409, str(ex)) from None
    now_value = C.value(key, db)
    add_audit(db, 'update', 'setting', 0,
              f'Reset "{spec.label}" from {C.display(spec, old)} to {C.display(spec, now_value)}'[:700], actor=user.username)
    db.commit()
    return {**C.describe(spec, db), 'message': f'Reset. {spec.label} is now {C.display(spec, now_value)}.'}
