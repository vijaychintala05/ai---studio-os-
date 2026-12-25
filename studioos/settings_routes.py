"""Settings > All settings: every setting StudioOS has, in one place (Admin only).

Read and change: Admin only. Each change and reset writes an audit entry with the old and the new value. Settings are
not business records (the settings table is outside the approval-ticket guard, like the AI provider choice and the
document look); settings that are business rules (budget breach mode, view approval) keep their change requests and
are only drafted from here. Secrets are never returned, only whether they are set.
"""
from __future__ import annotations

import json

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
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
    value: str | int | bool | None = None
    restore_revision: int | None = Field(default=None, gt=0)
    reason: str = Field(default='', max_length=100)


def _spec(key: str) -> C.Setting:
    spec = C.BY_KEY.get(key)
    if spec is None:
        raise HTTPException(404, 'There is no setting with that name.')
    return spec


GUIDANCE_AUDIT_PREFIX = 'chat_guidance_revision:'


def _revision_details(row):
    if not row.entity_type.startswith(GUIDANCE_AUDIT_PREFIX):
        return None
    key = row.entity_type.removeprefix(GUIDANCE_AUDIT_PREFIX)
    if key not in C.BY_KEY or C.BY_KEY[key].kind != 'guidance':
        return None
    try:
        detail = json.loads(row.description)
    except (ValueError, TypeError):
        return None
    if not isinstance(detail, dict) or not isinstance(detail.get('value'), str):
        return None
    return {'key': key, 'value': detail['value'], 'reason': detail.get('reason', ''),
            'label': C.BY_KEY[key].label}


def _record_guidance_revision(db, user, spec, value, reason='', restored_from=None):
    detail = json.dumps({'value': value, 'reason': reason.strip()}, ensure_ascii=False)
    if len(detail) > 700:
        raise HTTPException(422, 'Use fewer control or escaped characters in the guidance and reason.')
    add_audit(db, 'restore' if restored_from else 'update', GUIDANCE_AUDIT_PREFIX + spec.key,
              restored_from or 0, detail, actor=user.username)


@router.get('')
def all_settings(user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    return C.catalog(db)


def _ticket_change(db: Session, row: Audit) -> str | None:
    """A setting changed through an approved request: its name, the new value and the value before, read from that request."""
    found = re.match(r'Ticket #(\d+), item #(\d+)', row.description or '')
    if not found:
        return None
    from .approval_facts import facts, label
    from .db import ApprovalTicketItem
    item = db.get(ApprovalTicketItem, int(found[2]))
    if item is None:
        return None
    lines = {x['label']: x['value'] for x in facts(db, item)}
    name = lines.pop('Setting', None) or {'budget_mode': 'When a budget is passed', 'view_setting': 'Who may add views without approval'}.get(item.item_type) or label(item.item_type)
    lines.pop('Now', None)
    new = lines.pop('New', None) or lines.pop('Value', None)
    before = (item.before_data or {}).get('value')
    words = f'{name}: {new}' if new else ', '.join([name, *(f'{k} {v}' for k, v in lines.items())])
    return f"{words}{f' (before: {before})' if before not in (None, '', []) else ''}. Request #{found[1]}"


@router.get('/history')
def history(user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    """The latest setting changes, newest first (from the audit log, which cannot be edited)."""
    rows = db.scalars(select(Audit).where(or_(
        Audit.entity_type == 'setting', Audit.entity_type.startswith(GUIDANCE_AUDIT_PREFIX, autoescape=True)))
        .order_by(Audit.created_at.desc(), Audit.id.desc()).limit(HISTORY_LIMIT))
    from .activity_words import sender_names
    rows, out = rows.all(), []
    names = sender_names(db, rows)
    for row in rows:
        entry = {'id': row.id, 'when': row.created_at.isoformat() if row.created_at else None,
                 'who': names.get(row.actor) or row.actor, 'what': row.description}
        said = _ticket_change(db, row)
        if said:
            entry['what'] = said
        revision = _revision_details(row)
        if revision:
            prefix = f'Restored version #{row.entity_id} of' if row.action == 'restore' else 'Saved'
            entry.update(what=f"{prefix} {revision['label']}", guidance_revision=revision)
        out.append(entry)
    return out


@router.put('/{key}')
def change(key: str, v: SettingIn, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    spec = _spec(key)
    raw = v.value
    if v.restore_revision is not None:
        if spec.kind != 'guidance' or v.value is not None:
            raise HTTPException(422, 'Restore a guidance revision without sending a new value.')
        row = db.get(Audit, v.restore_revision)
        detail = _revision_details(row) if row is not None else None
        if detail is None or detail['key'] != key:
            raise HTTPException(404, 'This guidance revision was not found.')
        raw = detail['value']
    if raw is None:
        raise HTTPException(422, 'Provide a value or a guidance revision.')
    try:
        old, new = C.save(db, key, raw)
    except PermissionError as ex:
        raise HTTPException(409, str(ex)) from None
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from None
    if spec.kind == 'guidance':
        _record_guidance_revision(db, user, spec, new, v.reason, restored_from=v.restore_revision)
    else:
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
    if spec.kind == 'guidance':
        _record_guidance_revision(db, user, spec, now_value, 'Reset to default')
    else:
        add_audit(db, 'update', 'setting', 0,
                  f'Reset "{spec.label}" from {C.display(spec, old)} to {C.display(spec, now_value)}'[:700], actor=user.username)
    db.commit()
    return {**C.describe(spec, db), 'message': f'Reset. {spec.label} is now {C.display(spec, now_value)}.'}
