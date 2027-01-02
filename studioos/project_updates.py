"""Four small things a project page needs: a short written update, what is waiting on the client, and pinning.

A written update is a person's own note at the screen, like a milestone: saved at once and audited. Its row is never edited:
a correction or a removal is a new row that takes the place of the old one. The AI cannot write one. A pin is one person's own preference and changes nothing else.
"Waiting on client" stores nothing: it reads the client files asking for approval and the unpaid invoices already there.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from .access import can_access_project
from .chart_of_accounts import local_date as _firm_date
from .client_portal_content import current_version, decision_state, visible_deliverables
from .db import Project, UniversalRecordRevision, User, add_audit
from .deps import get_db
from .security import current_user
from .roles import APPROVER_ROLES, MONEY_READ_ROLES, PORTAL_STAFF_ROLES, PROJECT_UPDATE_ROLES
from .sales_receipts import open_invoice_balances
from .work_models import ProjectPin, ProjectUpdate

router = APIRouter(prefix='/api/projects')
HEALTH = {'on_track': 'On track', 'at_risk': 'At risk', 'off_track': 'Off track'}


class UpdateIn(BaseModel):
    health: Literal['on_track', 'at_risk', 'off_track']
    done: str = Field(min_length=1, max_length=3000)
    next_step: str = Field(default='', max_length=3000)
    replaces_id: int | None = None          # the update this one corrects


class RemoveIn(BaseModel):
    """Takes an update away. Sent to the same address as a new update."""
    removes_id: int


class PinIn(BaseModel):
    pinned: bool


def _project(db, user, project_id):
    p = db.get(Project, project_id)
    if not p or p.deleted_at is not None or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    return p


def _update_out(row):
    return {'id': row.id, 'health': row.health, 'health_words': HEALTH.get(row.health, row.health), 'done': row.done,
            'next_step': row.next_step, 'by': row.author, 'at': row.created_at.isoformat(),
            'corrected': row.replaces_id is not None, 'day': _firm_date(row.created_at).isoformat()}   # the studio's own day, for "Update 3 days ago"


def may_read_updates(user) -> bool:
    """Updates talk about the work, so they go with the Tasks section: Accounts, who sees only money, is not shown them."""
    from .project_page import sections_for
    return 'tasks' in sections_for(user.role)


def standing():
    """The updates that count: not corrected, not removed, and not the mark of a removal. The one filter every reader uses."""
    later = aliased(ProjectUpdate)
    return [ProjectUpdate.removed.is_not(True), ~select(later.id).where(later.replaces_id == ProjectUpdate.id).exists()]


def may_correct(user, row) -> bool:
    return row.user_id == user.id or user.role in APPROVER_ROLES


def latest_updates(db, user, project_ids) -> dict[int, dict]:
    """The newest update of each project the caller has already checked, for the Projects list and Sensy."""
    if not may_read_updates(user):
        return {}
    rows = db.scalars(select(ProjectUpdate).where(ProjectUpdate.project_id.in_(project_ids or [-1]), *standing()).order_by(ProjectUpdate.id))
    return {r.project_id: _update_out(r) for r in rows}


def written_healths(db, project_ids=None) -> dict[int, dict]:
    """{project: {'health', 'day'}} from each project's newest written update: how it was said to be going, and when. No words."""
    from sqlalchemy import func
    newest = select(func.max(ProjectUpdate.id)).where(*standing()).group_by(ProjectUpdate.project_id)
    if project_ids is not None:
        newest = newest.where(ProjectUpdate.project_id.in_(project_ids or [-1]))
    return {r.project_id: {'health': r.health, 'day': _firm_date(r.created_at).isoformat()}
            for r in db.scalars(select(ProjectUpdate).where(ProjectUpdate.id.in_(newest)))}


def pinned_ids(db, user) -> set[int]:
    return set(db.scalars(select(ProjectPin.project_id).where(ProjectPin.user_id == user.id)))


@router.get('/{project_id}/updates')
def list_updates(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _project(db, user, project_id)
    may = may_read_updates(user)
    rows = db.scalars(select(ProjectUpdate).where(ProjectUpdate.project_id == project_id, *standing()).order_by(ProjectUpdate.id.desc()).limit(10)) if may else []
    return {'updates': [{**_update_out(r), 'can_correct': user.role in PROJECT_UPDATE_ROLES and may_correct(user, r)} for r in rows], 'can_read': may, 'can_post': user.role in PROJECT_UPDATE_ROLES,
            'pinned': project_id in pinned_ids(db, user)}


@router.post('/{project_id}/updates')
def post_update(project_id: int, v: UpdateIn | RemoveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _project(db, user, project_id)
    if user.role not in PROJECT_UPDATE_ROLES:
        raise HTTPException(403, 'Architect or manager access required')
    old_id = v.removes_id if isinstance(v, RemoveIn) else v.replaces_id
    old = db.scalar(select(ProjectUpdate).where(ProjectUpdate.id == old_id, ProjectUpdate.project_id == project_id, *standing())) if old_id else None
    if old_id and old is None:
        raise HTTPException(404, 'That update was already corrected or removed. Open the project again.')
    if old is not None and not may_correct(user, old):
        raise HTTPException(403, 'Only the person who wrote this update, a manager or the Admin can change it')
    if isinstance(v, RemoveIn):
        db.add(ProjectUpdate(project_id=project_id, health=old.health, done='', next_step='', author=user.display_name or user.username,
                             user_id=user.id, replaces_id=old.id, removed=True))
        add_audit(db, 'delete', 'project_update', old.id, 'Removed a project update', actor=user.username)
        db.commit()
        return {'removed': True}
    done, next_step = v.done.strip(), v.next_step.strip()
    if not done:
        raise HTTPException(422, 'Say what happened')
    row = ProjectUpdate(project_id=project_id, health=v.health, done=done, next_step=next_step,
                        author=user.display_name or user.username, user_id=user.id, replaces_id=old.id if old else None)
    db.add(row)
    db.flush()
    add_audit(db, 'update' if old else 'create', 'project_update', row.id, f"{'Corrected' if old else 'Posted'} a project update: {HEALTH[v.health]}", actor=user.username)
    db.commit()
    return _update_out(row)


@router.put('/{project_id}/pin')
def pin_project(project_id: int, v: PinIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _project(db, user, project_id)
    row = db.get(ProjectPin, (user.id, project_id))
    if v.pinned and row is None:
        db.add(ProjectPin(user_id=user.id, project_id=project_id))
    elif not v.pinned and row is not None:
        db.delete(row)
    db.commit()
    return {'pinned': v.pinned}


@router.get('/{project_id}/waiting')
def waiting_on_client(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Longest wait first. Each half is left out for a role that does not deal with it."""
    _project(db, user, project_id)
    return waiting_for(db, user, project_id)


def waiting_for(db, user, project_id: int) -> dict:
    """The one reader of "waiting on client", for the project page and Sensy. The caller has checked project access."""
    out = {}
    if user.role in PORTAL_STAFF_ROLES:
        asked = []
        for rec in visible_deliverables(db, project_id):
            if (decision_state(db, rec) or {}).get('state') != 'pending':
                continue
            since = db.scalar(select(UniversalRecordRevision.created_at).where(
                UniversalRecordRevision.record_id == rec.id, UniversalRecordRevision.version == current_version(db, rec))) or rec.created_at
            asked.append({'id': rec.id, 'title': (rec.data or {}).get('title', ''), 'since': since.date().isoformat()})
        out['approvals'] = sorted(asked, key=lambda a: a['since'])
    if user.role in MONEY_READ_ROLES:
        owed = [{'id': inv.id, 'number': inv.invoice_number, 'due': inv.due_date, 'owed_paise': left}
                for inv, left in open_invoice_balances(db) if inv.project_id == project_id]
        out['payments'] = sorted(owed, key=lambda a: a['due'])
    return out
