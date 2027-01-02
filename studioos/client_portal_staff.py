"""Staff side of the client portal: one project's status, its unread client activity, and the client-files API (used by the Client portal section of the project page).

Only admin, manager and architect (the roles that may talk to clients) use these, and only for projects they can access.
Changes to client files are DRAFT tickets (nothing changes until a person approves), exactly like the record edits.
"""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, func

from .access import can_access_project, visible_project_ids
from .client_conversation import PROPOSERS
from .client_portal_content import DELIVERABLE_TYPE, client_versions, client_visible, current_version, decision_state, _document_for
from .client_portal_models import ClientContact, PortalActivity, PortalActivityRead, ProjectPortal
from .client_portal_routes import portal_domain
from .db import Document, FlexibleRecord, Project, RecordType
from .deps import get_db
from .security import permit

router = APIRouter()
KINDS = Literal['Drawing', 'Render', 'Material selection', 'Report', 'Other']
RELEASES = Literal['Draft', 'Final', 'Superseded']


def _project(db, user, project_id):
    p = db.get(Project, project_id)
    if not p or p.deleted_at is not None or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    return p


def seen_map(db, user) -> dict:
    return {r.project_id: r.last_seen_id for r in db.scalars(select(PortalActivityRead).where(PortalActivityRead.user_id == user.id))}


def unread_rows(db, user, project_id=None, limit=200):
    """Newest-first activity this person has not read yet, only for projects they can access."""
    allowed = visible_project_ids(db, user)
    stmt = select(PortalActivity).order_by(PortalActivity.id.desc()).limit(2000)
    if project_id is not None:
        stmt = stmt.where(PortalActivity.project_id == project_id)
    if allowed is not None:
        stmt = stmt.where(PortalActivity.project_id.in_(allowed or [-1]))
    seen = seen_map(db, user)
    return [r for r in db.scalars(stmt) if r.id > seen.get(r.project_id, 0)][:limit]


# ------------------------------------------------------------------ one project's Client portal: status and unread activity

@router.get('/api/portal/{project_id}/status')
def staff_status(project_id: int, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    _project(db, user, project_id)
    portal = db.scalar(select(ProjectPortal).where(ProjectPortal.project_id == project_id))
    domain = portal_domain()
    contacts = db.scalar(select(func.count()).select_from(ClientContact).where(ClientContact.project_id == project_id, ClientContact.active.is_(True))) or 0
    return {'domain_set': bool(domain), 'contacts': contacts, 'files_ready': files_ready(db),
            'portal': {'slug': portal.slug, 'enabled': portal.enabled, 'address': f'{portal.slug}.{domain}' if domain else ''} if portal else None}


@router.get('/api/portal/{project_id}/inbox')
def staff_inbox(project_id: int, limit: int = 30, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    """Latest client activity on this project, each marked read or not for the person asking."""
    _project(db, user, project_id)
    if not 1 <= limit <= 200:
        raise HTTPException(422, 'Invalid page size')
    seen = seen_map(db, user).get(project_id, 0)
    rows = db.scalars(select(PortalActivity).where(PortalActivity.project_id == project_id).order_by(PortalActivity.id.desc()).limit(limit)).all()
    unread = db.scalar(select(func.count()).select_from(PortalActivity).where(PortalActivity.project_id == project_id, PortalActivity.id > seen)) or 0
    return {'unread': unread, 'items': [{'id': r.id, 'kind': r.kind, 'summary': r.summary, 'actor': r.actor, 'at': r.created_at.isoformat(), 'unread': r.id > seen} for r in rows]}


@router.post('/api/portal/{project_id}/inbox/seen')
def staff_inbox_seen(project_id: int, only: Literal['', 'messages'] = '', user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    """Everything up to now is read. ``only=messages`` (a reply was sent) stops before a client's answer on a file: that is still news."""
    from sqlalchemy.exc import IntegrityError
    from .db import now
    _project(db, user, project_id)
    top = db.scalar(select(func.max(PortalActivity.id)).where(PortalActivity.project_id == project_id)) or 0
    if only:
        answer = db.scalar(select(func.min(PortalActivity.id)).where(PortalActivity.project_id == project_id, PortalActivity.kind != 'client_message',
                                                                    PortalActivity.id > seen_map(db, user).get(project_id, 0)))
        top = min(top, answer - 1) if answer else top
    row = db.get(PortalActivityRead, (user.id, project_id))
    if row is None:
        db.add(PortalActivityRead(user_id=user.id, project_id=project_id, last_seen_id=top))
    elif top > row.last_seen_id:
        row.last_seen_id, row.updated_at = top, now()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        row = db.get(PortalActivityRead, (user.id, project_id))
        if row and top > row.last_seen_id:
            row.last_seen_id, row.updated_at = top, now()
            db.commit()
    return {'ok': True, 'last_seen_id': top}


# ------------------------------------------------------------------ client files (deliverables)

PACK = 'client_portal'
NOT_READY = 'Sharing files with clients is not switched on yet. Ask the owner to open Client portal on this project and press “Switch on file sharing”.'


def files_ready(db) -> bool:
    """Client files and records of what was agreed are kept as records of the client portal pack, which the owner switches on once."""
    kept = {rt.key: rt.status for rt in db.scalars(select(RecordType).where(RecordType.key.in_((DELIVERABLE_TYPE, 'conversation_record'))))}
    return len(kept) == 2 and set(kept.values()) == {'active'}


@router.post('/api/portal/{project_id}/files-on')
def staff_files_on(project_id: int, user=Depends(permit('admin')), db=Depends(get_db)):
    """Asks to switch on file sharing for the studio, as a change request like any other. The owner's screen approves it next."""
    from .graph_query import _pending_pack_tickets, available_packs
    _project(db, user, project_id)
    if files_ready(db):
        return {'ready': True}
    waiting = _pending_pack_tickets(db).get(PACK)
    if waiting:
        return {'ready': False, 'ticket_id': waiting}
    found = available_packs()[PACK]
    return {'ready': False, **_draft(db, user, 'metadata_pack_install', {'pack': PACK, 'version': found['pack']['version'], 'sha256': found['sha256']},
                                     'Switch on file sharing with clients')}


class DeliverableIn(BaseModel):
    title: str = Field(min_length=2, max_length=300)
    kind: KINDS
    file: int
    release: RELEASES = 'Draft'
    shared_with_client: bool = False
    needs_client_approval: bool = False
    note_for_client: str = Field(default='', max_length=4000)


class DeliverableEditIn(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    kind: KINDS | None = None
    file: int | None = None
    release: RELEASES | None = None
    shared_with_client: bool | None = None
    needs_client_approval: bool | None = None
    note_for_client: str | None = Field(default=None, max_length=4000)


@router.get('/api/portal/{project_id}/documents')
def staff_documents(project_id: int, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    """Files that can be shared with a client: approved uploads that belong to this project. ``others`` names the project's files that
    cannot be, because StudioOS only knows where they are and does not hold a copy to give the client."""
    _project(db, user, project_id)
    rows = db.scalars(select(Document).where(Document.project_id == project_id).order_by(Document.id.desc()).limit(500)).all()
    held = [d for d in rows if re.fullmatch(r'intake/[0-9a-f]{64}', d.relative_path or '')]
    ids = {d.id for d in held}
    return {'documents': [{'id': d.id, 'name': d.name, 'size_bytes': d.size_bytes} for d in held],
            'others': [d.name for d in rows if d.id not in ids][:50]}


@router.get('/api/portal/{project_id}/deliverables')
def staff_deliverables(project_id: int, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    _project(db, user, project_id)
    out = []
    for r in db.scalars(select(FlexibleRecord).where(FlexibleRecord.record_type == DELIVERABLE_TYPE, FlexibleRecord.project_id == project_id,
                                                     FlexibleRecord.deleted_at.is_(None)).order_by(FlexibleRecord.id.desc()).limit(500)):
        d, doc = r.data or {}, _document_for(db, r)
        out.append({'id': r.id, 'title': d.get('title', ''), 'kind': d.get('kind', ''), 'release': d.get('release', ''),
                    'shared_with_client': d.get('shared_with_client') is True, 'needs_client_approval': d.get('needs_client_approval') is True,
                    'note_for_client': d.get('note_for_client', ''), 'file': {'id': doc.id, 'name': doc.name} if doc else None,
                    'version': client_versions(db, r.id).get(current_version(db, r), 1), 'client_sees': bool(client_visible(r) and doc), 'approval': decision_state(db, r)})
    return {'deliverables': out}


def _draft(db, user, kind, data, evidence):
    from .main import _manual_draft
    try:
        return _manual_draft(db, user, kind, data, evidence=evidence)
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post('/api/portal/{project_id}/deliverables')
def staff_add_deliverable(project_id: int, v: DeliverableIn, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    _project(db, user, project_id)
    if not files_ready(db):
        raise HTTPException(422, NOT_READY)
    values = v.model_dump()
    if not values['note_for_client'].strip():
        values.pop('note_for_client')
    return _draft(db, user, 'metadata_record', {'type_key': DELIVERABLE_TYPE, 'project_id': project_id, 'values': values},
                  'New client file drafted from the portal screen')


@router.post('/api/portal/{project_id}/deliverables/{record_id}/edit')
def staff_edit_deliverable(project_id: int, record_id: int, v: DeliverableEditIn, user=Depends(permit(*PROPOSERS)), db=Depends(get_db)):
    _project(db, user, project_id)
    rec = db.get(FlexibleRecord, record_id)
    if rec is None or rec.record_type != DELIVERABLE_TYPE or rec.deleted_at or rec.project_id != project_id:
        raise HTTPException(404, 'Not found')
    changes = v.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(422, 'Nothing to change')
    values = {**(rec.data or {}), **changes}
    if not str(values.get('note_for_client', '')).strip():
        values.pop('note_for_client', None)
    return _draft(db, user, 'metadata_record_update', {'type_key': DELIVERABLE_TYPE, 'record_id': rec.id, 'project_id': project_id,
                                                      'expected_version': current_version(db, rec), 'values': values}, 'Client file edit from the portal screen')
