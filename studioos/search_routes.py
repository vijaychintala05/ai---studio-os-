"""Search (App Flows overlay): find a project, task, snag, site report, file or contact by name. Narrowed to one project when asked
(project_id), and always limited to what the person may see: projects they are on, files and records of those projects, and contacts only
for roles that may see contacts and only the ones their projects relate to. A project you cannot see is never confirmed (404)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .access import can_access_project, task_visible, visible_project_ids
from .db import Document, FlexibleRecord, Party, Project, SiteReport, Task, User
from .deps import get_db
from .mywork_core import ROLE_LABELS
from .work_mgmt_models import BoqItem, DrawingRevision, ProjectRfi
from .security import current_user

router = APIRouter(prefix='/api/search', tags=['Search'])

PER_GROUP = 8
from .roles import PARTY_READ_ROLES as PARTY_ROLES, PEOPLE_DIRECTORY_ROLES


def _like(q):
    return '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


@router.get('')
def search(q: str = Query(min_length=2, max_length=80), project_id: int | None = None, mention: bool = False,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = q.strip()
    if len(q) < 2:
        raise HTTPException(422, 'Type at least 2 characters')
    if project_id is not None and not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    allowed = visible_project_ids(db, user)
    pat = _like(q)
    names = {p.id: p.name for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)))}

    def in_scope(stmt, col):
        if project_id is not None:
            return stmt.where(col == project_id)
        return stmt if allowed is None else stmt.where(col.in_(allowed or {-1}))

    groups = {}
    if project_id is None:
        stmt = select(Project).where(Project.deleted_at.is_(None), or_(Project.name.ilike(pat, escape='\\'), Project.client.ilike(pat, escape='\\'), Project.project_code.ilike(pat, escape='\\')))
        if allowed is not None:
            stmt = stmt.where(Project.id.in_(allowed or {-1}))
        groups['projects'] = [{'type': 'project', 'id': p.id, 'title': p.name, 'detail': p.client or p.stage, 'project_id': p.id}
                              for p in db.scalars(stmt.order_by(Project.name).limit(PER_GROUP))]
    stmt = select(Task).where(Task.deleted_at.is_(None), or_(Task.title.ilike(pat, escape='\\'), Task.assignee.ilike(pat, escape='\\')))
    if project_id is not None:
        stmt = stmt.where(Task.project_id == project_id)
    elif allowed is not None:
        stmt = stmt.where(or_(Task.project_id.in_(allowed or {-1}), (Task.project_id.is_(None) & (Task.created_by_id == user.id))))
    found_tasks = [t for t in db.scalars(stmt.order_by(Task.id.desc()).limit(PER_GROUP * 4)) if task_visible(user, allowed, t)][:PER_GROUP]
    groups['tasks'] = [{'type': 'task', 'id': t.id, 'title': t.title, 'detail': f"{names.get(t.project_id, 'Personal') if t.project_id else 'Personal'} · {str(t.status or '').replace('_', ' ')}", 'project_id': t.project_id}
                       for t in found_tasks]
    # Snags and site reports of a deleted project are not found, the same as the project itself.
    live = select(Project.id).where(Project.deleted_at.is_(None))
    stmt = in_scope(select(FlexibleRecord).where(FlexibleRecord.record_type == 'work_issue', FlexibleRecord.deleted_at.is_(None),
                                                 FlexibleRecord.project_id.in_(live)), FlexibleRecord.project_id)
    snags = [r for r in db.scalars(stmt.order_by(FlexibleRecord.id.desc()).limit(200)) if q.casefold() in str((r.data or {}).get('title', '')).casefold()]
    groups['snags'] = [{'type': 'snag', 'id': r.id, 'title': (r.data or {}).get('title', 'Snag'), 'detail': names.get(r.project_id, ''), 'project_id': r.project_id}
                       for r in snags[:PER_GROUP]]
    stmt = in_scope(select(SiteReport).where(SiteReport.deleted_at.is_(None), SiteReport.project_id.in_(live), SiteReport.note.ilike(pat, escape='\\')), SiteReport.project_id)
    groups['site'] = [{'type': 'site_report', 'id': r.id, 'title': r.note[:80], 'detail': names.get(r.project_id, ''), 'project_id': r.project_id}
                      for r in db.scalars(stmt.order_by(SiteReport.id.desc()).limit(PER_GROUP))]
    stmt = in_scope(select(Document).where(or_(Document.name.ilike(pat, escape='\\'), Document.relative_path.ilike(pat, escape='\\'))), Document.project_id)
    groups['files'] = [{'type': 'document', 'id': d.id, 'title': d.name, 'detail': names.get(d.project_id, ''), 'project_id': d.project_id}
                       for d in db.scalars(stmt.order_by(Document.id.desc()).limit(PER_GROUP))]
    if project_id is None and user.role in PARTY_ROLES:
        from .party_access import visible_party_ids
        permitted = visible_party_ids(db, user, allowed)
        found = [Party.name.ilike(pat, escape='\\')]
        digits = ''.join(ch for ch in q if ch.isdigit())
        if len(digits) >= 4 and not any(ch.isalpha() for ch in q):      # a phone number, however it was typed (+91 98765 43210)
            found.append(Party.phone.like('%' + digits[-10:] + '%'))
        stmt = select(Party).where(Party.deleted_at.is_(None), or_(*found))
        if permitted is not None:
            stmt = stmt.where(Party.id.in_(permitted or [-1]))
        groups['contacts'] = [{'type': 'party', 'id': x.id, 'title': x.name, 'detail': ' · '.join(filter(None, [{'client': 'Client', 'vendor': 'Supplier'}.get(x.kind, x.kind), x.phone if len(found) > 1 else ''])), 'project_id': None} for x in db.scalars(stmt.order_by(Party.name).limit(PER_GROUP))]
    # Drawings, questions and BOQ items, by number or by name.
    for name, kind, model, number, words in (('drawings', 'drawing', DrawingRevision, 'drawing_no', 'title'), ('questions', 'rfi', ProjectRfi, 'rfi_no', 'title'),
                                             ('BOQ items', 'boq', BoqItem, 'item_code', 'description')):
        col, said = getattr(model, number), getattr(model, words)
        stmt = in_scope(select(model).where(model.project_id.in_(live), or_(col.ilike(pat, escape='\\'), said.ilike(pat, escape='\\'))), model.project_id)
        found_rows = {}
        for r in db.scalars(stmt.order_by(model.id.desc()).limit(PER_GROUP * 4)):
            found_rows.setdefault((r.project_id, getattr(r, number)), r)          # the newest revision stands for the drawing
        groups[name] = [{'type': kind, 'id': r.id, 'title': f'{getattr(r, number)} {getattr(r, words)}'.strip()[:120], 'detail': names.get(r.project_id, ''), 'project_id': r.project_id}
                        for r in list(found_rows.values())[:PER_GROUP]]
    if project_id is None and user.role in PEOPLE_DIRECTORY_ROLES:
        groups['people'] = [{'type': 'person', 'id': u.id, 'title': u.display_name or u.username, 'detail': ROLE_LABELS.get(u.role, u.role), 'project_id': None}
                            for u in db.scalars(select(User).where(User.active.is_(True), or_(User.display_name.ilike(pat, escape='\\'), User.username.ilike(pat, escape='\\')))
                                                .order_by(User.display_name).limit(PER_GROUP))]
    if project_id is None:
        from .bookkeeping_find import find_money
        groups['invoices and bills'] = find_money(db, user, q, by_name=mention)   # finance roles only; a number or an exact amount (a name too, for @ in chat)
    first = ('people', 'projects')                # a name typed in full is most often the person or the project itself
    groups = {k: groups[k] for k in (*first, *(k for k in groups if k not in first)) if groups.get(k)}
    return {'query': q, 'project_id': project_id, 'groups': groups, 'total': sum(len(v) for v in groups.values())}
