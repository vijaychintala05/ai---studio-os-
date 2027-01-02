"""Work Management Suite routes: milestones/schedule, team capacity, drawing revision register
(with send-for-revision person selector), RFIs & submittals, BOQ quantity progress, task due-date filter & CSV export,
and leave/holiday requests.

All queries respect visible_project_ids / can_access_project. Money is integer paise.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .access import can_access_project, visible_project_ids
from .db import Document, Project, Task, User, add_audit
from .deps import get_db
from .po_rules import boq_ordered
from .security import current_user, permit
from .work_rules_core import CLOSED_TASK_STATUSES
from .work_mgmt_models import BoqItem, DrawingRevision, LeaveRequest, ProjectMilestone, ProjectRfi


router = APIRouter(prefix='/api/work-mgmt', tags=['work-management'])

# The governed lists live with the models (one source: tests/test_single_source.py); imported here for the checks.
from .work_mgmt_models import (  # noqa: E402
    BOQ_UNITS, DRAWING_DISCIPLINES, MILESTONE_PHASES, DRAWING_STATUSES, LEAVE_KINDS, LEAVE_STATUSES, MILESTONE_STATUSES, RFI_KINDS,
    RFI_STATUSES,
)

from .roles import WORK_ROLES as WORK_WRITE_ROLES
from .roles import APPROVER_ROLES
from .validators import day_or_none


def _firm_today() -> date:
    """The firm's calendar day (STUDIOOS_TIMEZONE, default India), not the server's UTC day."""
    from . import chart_of_accounts
    return chart_of_accounts.local_today()


def _require_project(db: Session, user: User, project_id: int) -> Project:
    proj = db.get(Project, project_id)
    if proj is None or proj.deleted_at is not None or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found or not assigned to your account.')
    return proj


def _iso(value: str | None, label: str) -> str | None:
    """A date typed as YYYY-MM-DD, or empty."""
    if not value:
        return None
    day = day_or_none(value)
    if day is None:
        raise HTTPException(422, f'{label} must be a date like 2026-04-30.')
    if not 2000 <= day.year <= 2100:
        raise HTTPException(422, f'Check the year of the {label.lower()}.')
    return day.isoformat()


def _check_revision_file(db: Session, user: User, project_id: int, document_id: int | None, file_link: str | None) -> tuple[int | None, str | None]:
    """A revision needs the file it is about: a document of the same project (that the person may see), or a web link to it."""
    link = (file_link or '').strip()
    if document_id is None and not link:
        raise HTTPException(422, 'Tag the drawing file for the revision: pick a project document or paste a link to the file.')
    if document_id is not None:
        doc = db.get(Document, document_id)
        allowed = visible_project_ids(db, user)
        if doc is None or doc.project_id != project_id or (allowed is not None and doc.project_id not in allowed):
            raise HTTPException(422, 'The tagged document must be a file of this project.')
    if link:
        from urllib.parse import urlsplit
        parts = urlsplit(link)
        if parts.scheme not in ('http', 'https') or not parts.netloc or len(link) > 500 or any(c.isspace() for c in link):
            raise HTTPException(422, 'The file link must be a web address starting with https://.')
    return document_id, link or None


def _gone_project_ids(db: Session) -> set[int]:
    """Projects that were deleted: their milestones, drawings, RFIs, quantities and tasks leave these lists with them."""
    return set(db.scalars(select(Project.id).where(Project.deleted_at.is_not(None))))


def _check_milestone_dates(start: str | None, target: str | None) -> None:
    if start and target and target < start:
        raise HTTPException(422, 'The target date cannot be before the start date.')


def _user_names(db: Session) -> dict[int, str]:
    return {u.id: (u.display_name or u.username) for u in db.scalars(select(User))}


# ---- Options (projects, active team members for revision dropdown, governed taxonomies) ----------------------

@router.get('/options')
def work_mgmt_options(user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    pq = select(Project).where(Project.deleted_at.is_(None))
    if allowed is not None:
        pq = pq.where(Project.id.in_(allowed or {-1}))
    projects = [{'id': p.id, 'name': p.name, 'stage': p.stage} for p in db.scalars(pq.order_by(Project.name))]
    # The people list feeds the "send for revision" dropdown, so only people who can use that form get it.
    people = [
        {'id': u.id, 'name': u.display_name or u.username, 'role': u.role}
        for u in db.scalars(select(User).where(User.active == True).order_by(User.display_name, User.username))  # noqa: E712
    ] if user.role in WORK_WRITE_ROLES else []
    gone = _gone_project_ids(db)
    docs = [{'id': x.id, 'name': x.name, 'project_id': x.project_id, 'category': x.category or ''}
            for x in db.scalars(select(Document).where(Document.project_id.is_not(None)).order_by(Document.id.desc()).limit(500))
            if (allowed is None or x.project_id in allowed) and x.project_id not in gone]
    return {
        'projects': projects,
        'documents': docs,
        'people': people,
        'taxonomy': {
            'milestone_statuses': list(MILESTONE_STATUSES),
            'drawing_disciplines': list(DRAWING_DISCIPLINES),
            'milestone_phases': list(MILESTONE_PHASES),
            'drawing_statuses': list(DRAWING_STATUSES),
            'rfi_kinds': list(RFI_KINDS),
            'rfi_statuses': list(RFI_STATUSES),
            'boq_units': list(BOQ_UNITS),
            'leave_kinds': list(LEAVE_KINDS),
            'leave_statuses': list(LEAVE_STATUSES),
        },
    }


# ---- 1. Project Milestones & Schedule ------------------------------------------------------------------------

class MilestoneIn(BaseModel):
    project_id: int
    title: str = Field(min_length=1, max_length=200)
    phase: str = Field(default='Design', max_length=80)
    start_date: str | None = Field(default=None, max_length=10)
    target_date: str | None = Field(default=None, max_length=10)
    status: str = Field(default='planned')
    progress_pct: int = Field(default=0, ge=0, le=100)
    depends_on_id: int | None = None
    stage_id: int | None = None      # follow a project stage: progress and expected finish then come from its tasks


class MilestonePatch(BaseModel):
    """Every field the Add milestone form asks for can be changed, except the project. A date sent as "" is cleared."""
    status: str | None = None
    progress_pct: int | None = Field(default=None, ge=0, le=100)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    phase: str | None = Field(default=None, max_length=80)
    start_date: str | None = Field(default=None, max_length=10)
    target_date: str | None = Field(default=None, max_length=10)
    stage_id: int | None = None      # 0 stops following a stage


def _milestone_stage(db, project_id, stage_id):
    from .work_models import ProjectStage
    if not stage_id:
        return None
    stage = db.get(ProjectStage, stage_id)
    if stage is None or stage.deleted_at or stage.project_id != project_id:
        raise HTTPException(422, 'Choose a stage from this project.')
    return stage_id


def _with_stages(db, rows: list[dict]) -> list[dict]:
    """A milestone that follows a stage shows that stage's real progress and expected finish instead of typed ones."""
    from .schedule_core import day
    from .schedule_rules import stage_progress
    from .work_models import ProjectStage
    wanted = {r['stage_id'] for r in rows if r['stage_id']}
    names = dict(db.execute(select(ProjectStage.id, ProjectStage.name).where(ProjectStage.id.in_(wanted or {-1}), ProjectStage.deleted_at.is_(None))).all())
    found = {pid: stage_progress(db, pid) for pid in {r['project_id'] for r in rows if r['stage_id'] in names}}
    for r in rows:
        r['stage_name'], r['expected_finish'], r['days_late'] = names.get(r['stage_id'], ''), '', None
        live = found.get(r['project_id'], {}).get(r['stage_id']) if r['stage_name'] else None
        if live is None:
            continue
        r.update(progress_pct=live['progress_pct'], expected_finish=live['expected_finish'])
        if r['status'] != 'delayed' or live['status'] == 'done':
            r['status'] = live['status']
        target, expected = day(r['target_date']), day(live['expected_finish'])
        if target and expected:
            r['days_late'] = max(0, (expected - target).days)
    return rows


def _milestone_dict(m: ProjectMilestone, pnames: dict[int, str]) -> dict:
    return {
        'id': m.id, 'project_id': m.project_id, 'project_name': pnames.get(m.project_id, ''),
        'title': m.title, 'phase': m.phase, 'start_date': m.start_date, 'target_date': m.target_date,
        'status': m.status, 'progress_pct': m.progress_pct, 'depends_on_id': m.depends_on_id,
        'stage_id': m.stage_id,
    }


@router.get('/milestones')
def list_milestones(project_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    q = select(ProjectMilestone)
    if project_id is not None:
        _require_project(db, user, project_id)
        q = q.where(ProjectMilestone.project_id == project_id)
    elif allowed is not None:
        q = q.where(ProjectMilestone.project_id.in_(allowed or {-1}))
    gone = _gone_project_ids(db)
    if gone:
        q = q.where(ProjectMilestone.project_id.not_in(gone))
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    rows = list(db.scalars(q.order_by(ProjectMilestone.target_date, ProjectMilestone.id)))
    from .work_models import ProjectStage
    stages = select(ProjectStage).where(ProjectStage.deleted_at.is_(None)).order_by(ProjectStage.position, ProjectStage.id)
    if project_id is not None or allowed is not None:
        stages = stages.where(ProjectStage.project_id.in_({project_id} if project_id is not None else allowed or {-1}))
    return {'milestones': _with_stages(db, [_milestone_dict(m, pnames) for m in rows]),
            'stages': [{'id': s.id, 'name': s.name, 'project_id': s.project_id} for s in db.scalars(stages)]}


def build_milestone(db, user, v):
    _require_project(db, user, v.project_id)
    if v.status not in MILESTONE_STATUSES:
        raise HTTPException(422, f'Status must be one of: {", ".join(MILESTONE_STATUSES)}')
    if v.depends_on_id is not None:
        dep = db.get(ProjectMilestone, v.depends_on_id)
        if dep is None or dep.project_id != v.project_id:
            raise HTTPException(422, 'The milestone this depends on must be on the same project.')
    phase = next((p for p in MILESTONE_PHASES if p.casefold() == (v.phase or 'Design').strip().casefold()), None)
    if phase is None:
        raise HTTPException(422, f'Phase must be one of: {", ".join(MILESTONE_PHASES)}')
    start, target = _iso(v.start_date, 'Start date'), _iso(v.target_date, 'Target date')
    _check_milestone_dates(start, target)
    named = ' '.join((v.title or '').split()).casefold()
    if any(' '.join(t.split()).casefold() == named and due == target for t, due in db.execute(
            select(ProjectMilestone.title, ProjectMilestone.target_date).where(ProjectMilestone.project_id == v.project_id))):
        raise HTTPException(422, f'This project already has a milestone called {v.title.strip()} for the same date.')
    m = ProjectMilestone(
        project_id=v.project_id, title=v.title.strip(), phase=phase,
        start_date=start, target_date=target,
        status=v.status, progress_pct=v.progress_pct, depends_on_id=v.depends_on_id, created_by=user.id,
        stage_id=_milestone_stage(db, v.project_id, v.stage_id),
    )
    return m


@router.post('/milestones')
def create_milestone(v: MilestoneIn, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    m = build_milestone(db, user, v)
    db.add(m)
    db.flush()
    add_audit(db, 'create', 'milestone', m.id, 'Added milestone', actor=user.username)
    db.commit()
    db.refresh(m)
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    return {'milestone': _with_stages(db, [_milestone_dict(m, pnames)])[0]}


def patch_milestone(db, user, m, v):
    _require_project(db, user, m.project_id)
    if v.status is not None:
        if v.status not in MILESTONE_STATUSES:
            raise HTTPException(422, f'Status must be one of: {", ".join(MILESTONE_STATUSES)}')
        m.status = v.status
    if v.progress_pct is not None:
        m.progress_pct = v.progress_pct
    if v.title is not None:
        if not v.title.strip():
            raise HTTPException(422, 'Give the milestone a name.')
        m.title = v.title.strip()
    if v.phase is not None:
        phase = next((p for p in MILESTONE_PHASES if p.casefold() == v.phase.strip().casefold()), None)
        if phase is None:
            raise HTTPException(422, f'Phase must be one of: {", ".join(MILESTONE_PHASES)}')
        m.phase = phase
    start = _iso(v.start_date, 'Start date') if v.start_date is not None else m.start_date
    target = _iso(v.target_date, 'Target date') if v.target_date is not None else m.target_date
    if v.start_date is not None or v.target_date is not None:
        _check_milestone_dates(start, target)
        m.start_date, m.target_date = start, target
    if v.stage_id is not None:
        m.stage_id = _milestone_stage(db, m.project_id, v.stage_id)
    return m


@router.patch('/milestones/{milestone_id}')
def update_milestone(milestone_id: int, v: MilestonePatch, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    m = db.get(ProjectMilestone, milestone_id)
    if m is None:
        raise HTTPException(404, 'Milestone not found.')
    m = patch_milestone(db, user, m, v)
    db.flush()
    add_audit(db, 'update', 'milestone', m.id, 'Updated milestone', actor=user.username)
    db.commit()
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    return {'milestone': _with_stages(db, [_milestone_dict(m, pnames)])[0]}


@router.get('/other-review')
def other_review_month(month: str | None = None, user: User = Depends(permit(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    """Records filed under "Other" this month, grouped by the words used (owner decision D6). Manager and Admin only."""
    from .other_review import review
    try:
        return review(db, user, month)
    except ValueError as error:
        raise HTTPException(422, str(error))


# ---- 2. Team Capacity Board ----------------------------------------------------------------------------------

@router.get('/capacity')
def team_capacity(user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    tq = select(Task).where(Task.deleted_at.is_(None))
    if allowed is not None:
        tq = tq.where(Task.project_id.in_(allowed or {-1}))
    all_tasks = list(db.scalars(tq))
    open_tasks = [t for t in all_tasks if t.status not in CLOSED_TASK_STATUSES]
    closed_tasks = [t for t in all_tasks if t.status in CLOSED_TASK_STATUSES]
    today_iso = _firm_today().isoformat()
    people = list(db.scalars(select(User).where(User.active == True).order_by(User.display_name, User.username)))  # noqa: E712
    # How busy each person is comes from the weekly workload, so this board and that screen always say the same.
    from .schedule_rules import workload
    loads = {p['id']: p for p in workload(db, user, weeks_ahead=1)['people']}
    board = []
    for u in people:
        name = u.display_name or u.username
        keys = (name.casefold(), u.username.casefold())
        mine = [t for t in open_tasks if (t.assignee or '').strip().casefold() in keys]
        done = sum(1 for t in closed_tasks if (t.assignee or '').strip().casefold() in keys)
        overdue = sum(1 for t in mine if t.due_date and str(t.due_date) < today_iso)
        load = loads.get(u.id)
        week = load['weeks'][0] if load else {}
        board.append({
            'user_id': u.id, 'name': name, 'role': u.role,
            'open_tasks': len(mine), 'completed_tasks': done, 'overdue_tasks': overdue,
            'overloaded': week.get('load') in ('over', 'away_work'), 'overload_basis': 'hours' if week.get('load') != 'unknown' else 'not known, the tasks have no hours',
            'load': week.get('load', ''), 'load_words': week.get('words', ''), 'planned_minutes': week.get('planned', 0), 'capacity_minutes': week.get('capacity', 0),
        })
    return {'capacity': board}


# ---- 3. Drawing Revision Register (with Send for Revision + Assignee Dropdown) -------------------------------

class DrawingIn(BaseModel):
    project_id: int
    drawing_no: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=240)
    discipline: str = Field(default='Architecture')
    revision: str = Field(default='R0', max_length=30)
    status: str = Field(default='draft')
    send_for_revision: bool = False
    revision_assignee_id: int | None = None
    document_id: int | None = None
    file_link: str | None = Field(default=None, max_length=500)
    notes: str = Field(default='', max_length=2000)


class DrawingPatch(BaseModel):
    drawing_no: str | None = Field(default=None, min_length=1, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=240)
    discipline: str | None = None
    revision: str | None = Field(default=None, max_length=30)
    status: str | None = None
    send_for_revision: bool | None = None
    revision_assignee_id: int | None = None
    document_id: int | None = None
    file_link: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=2000)


def _drawing_dict(d: DrawingRevision, pnames: dict[int, str], unames: dict[int, str]) -> dict:
    return {
        'id': d.id, 'project_id': d.project_id, 'project_name': pnames.get(d.project_id, ''),
        'drawing_no': d.drawing_no, 'title': d.title, 'discipline': d.discipline,
        'revision': d.revision, 'status': d.status,
        'send_for_revision': bool(d.send_for_revision),
        'revision_assignee_id': d.revision_assignee_id,
        'revision_assignee_name': unames.get(d.revision_assignee_id, '') if d.revision_assignee_id else '',
        'document_id': d.document_id, 'file_link': d.file_link or '',
        'file_href': f'/api/documents/{d.document_id}/file' if d.document_id else (d.file_link or ''),
        'notes': d.notes or '',
    }


@router.get('/drawings')
def list_drawings(project_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    q = select(DrawingRevision)
    if project_id is not None:
        _require_project(db, user, project_id)
        q = q.where(DrawingRevision.project_id == project_id)
    elif allowed is not None:
        q = q.where(DrawingRevision.project_id.in_(allowed or {-1}))
    gone = _gone_project_ids(db)
    if gone:
        q = q.where(DrawingRevision.project_id.not_in(gone))
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    unames = _user_names(db)
    rows = list(db.scalars(q.order_by(DrawingRevision.id.desc())))
    return {'drawings': [_drawing_dict(d, pnames, unames) for d in rows]}


def _site_use_guard(db, before_status, d, changed):
    from .sitework_rules import guard_drawing_edit
    reason = guard_drawing_edit(db, before_status, d, changed)
    if reason:
        raise HTTPException(409, reason + '.')


def build_drawing(db, user, v):
    _require_project(db, user, v.project_id)
    if v.discipline not in DRAWING_DISCIPLINES:
        raise HTTPException(422, f'Discipline must be one of: {", ".join(DRAWING_DISCIPLINES)}')
    if v.status not in DRAWING_STATUSES:
        raise HTTPException(422, f'Status must be one of: {", ".join(DRAWING_STATUSES)}')
    status = v.status
    assignee_id = v.revision_assignee_id
    if v.send_for_revision:
        if not assignee_id:
            raise HTTPException(422, 'Please select a person when "Send for revision" is ticked.')
        target = db.get(User, assignee_id)
        if target is None or not target.active:
            raise HTTPException(422, 'Selected person for revision is not an active user.')
        status = 'revision_requested'
    else:
        assignee_id = None
    doc_id, link = (None, None)
    if v.send_for_revision or v.document_id is not None or (v.file_link or '').strip():
        doc_id, link = _check_revision_file(db, user, v.project_id, v.document_id, v.file_link)
    d = DrawingRevision(
        project_id=v.project_id, drawing_no=v.drawing_no.strip(), title=v.title.strip(),
        discipline=v.discipline, revision=v.revision.strip() or 'R0', status=status,
        send_for_revision=bool(v.send_for_revision), revision_assignee_id=assignee_id,
        document_id=doc_id, file_link=link, notes=v.notes.strip(), created_by=user.id,
    )
    _site_use_guard(db, 'draft', d, set())
    return d


@router.post('/drawings')
def create_drawing(v: DrawingIn, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    d = build_drawing(db, user, v)
    db.add(d)
    db.flush()
    add_audit(db, 'create', 'drawing', d.id, 'Added drawing', actor=user.username)
    db.commit()
    db.refresh(d)
    return {'drawing': _drawing_dict(d, {p.id: p.name for p in db.scalars(select(Project))}, _user_names(db))}


def patch_drawing(db, user, d, v):
    _require_project(db, user, d.project_id)
    kept = {k: getattr(d, k) for k in ('drawing_no', 'revision', 'status', 'document_id', 'file_link', 'send_for_revision')}
    if v.drawing_no is not None:
        if not v.drawing_no.strip():
            raise HTTPException(422, 'Give the drawing number, like A-101.')
        d.drawing_no = v.drawing_no.strip()
    if v.title is not None:
        if not v.title.strip():
            raise HTTPException(422, 'Give the drawing a title.')
        d.title = v.title.strip()
    if v.discipline is not None:
        if v.discipline not in DRAWING_DISCIPLINES:
            raise HTTPException(422, f'Discipline must be one of: {", ".join(DRAWING_DISCIPLINES)}')
        d.discipline = v.discipline
    if v.revision is not None:
        d.revision = v.revision.strip() or d.revision
    if v.status is not None:
        if v.status not in DRAWING_STATUSES:
            raise HTTPException(422, f'Status must be one of: {", ".join(DRAWING_STATUSES)}')
        d.status = v.status
        if v.status != 'revision_requested' and v.send_for_revision is None:   # the revision is over: nobody is asked for it any more
            d.send_for_revision, d.revision_assignee_id = False, None
    if v.document_id is not None or v.file_link is not None:
        d.document_id, d.file_link = (None, None) if (v.document_id is None and not (v.file_link or '').strip()) \
            else _check_revision_file(db, user, d.project_id, v.document_id, v.file_link)
    if v.send_for_revision is not None:
        d.send_for_revision = bool(v.send_for_revision)
        if d.send_for_revision:
            if not d.document_id and not d.file_link:
                raise HTTPException(422, 'Tag the drawing file for the revision: pick a project document or paste a link to the file.')
            aid = v.revision_assignee_id if v.revision_assignee_id is not None else d.revision_assignee_id
            if not aid:
                raise HTTPException(422, 'Please select a person when "Send for revision" is ticked.')
            target = db.get(User, aid)
            if target is None or not target.active:
                raise HTTPException(422, 'Selected person for revision is not an active user.')
            d.revision_assignee_id = aid
            d.status = 'revision_requested'
        else:
            d.revision_assignee_id = None
    elif v.revision_assignee_id is not None and d.send_for_revision:
        target = db.get(User, v.revision_assignee_id)
        if target is None or not target.active:
            raise HTTPException(422, 'Selected person for revision is not an active user.')
        d.revision_assignee_id = v.revision_assignee_id
    if v.notes is not None:
        d.notes = v.notes.strip()
    _site_use_guard(db, kept['status'], d, {k for k, old in kept.items() if (getattr(d, k) or None) != (old or None)})
    return d


@router.patch('/drawings/{drawing_id}')
def update_drawing(drawing_id: int, v: DrawingPatch, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    d = db.get(DrawingRevision, drawing_id)
    if d is None:
        raise HTTPException(404, 'Drawing not found.')
    d = patch_drawing(db, user, d, v)
    db.flush()
    add_audit(db, 'update', 'drawing', d.id, 'Updated drawing', actor=user.username)
    db.commit()
    return {'drawing': _drawing_dict(d, {p.id: p.name for p in db.scalars(select(Project))}, _user_names(db))}


# ---- 4. RFIs & Submittals ------------------------------------------------------------------------------------

class RfiIn(BaseModel):
    project_id: int
    rfi_no: str = Field(min_length=1, max_length=80)
    kind: str = Field(default='rfi')
    title: str = Field(min_length=1, max_length=240)
    question: str = Field(default='', max_length=4000)
    answer_by_id: int | None = None          # the person who must answer
    due_date: str | None = Field(default=None, max_length=10)
    response: str = Field(default='', max_length=2000)


class RfiPatch(BaseModel):
    """Every field the Log RFI form asks for can be changed, except the project. A due date sent as "" is cleared."""
    status: str | None = None
    response: str | None = Field(default=None, max_length=2000)
    rfi_no: str | None = Field(default=None, min_length=1, max_length=80)
    kind: str | None = None
    title: str | None = Field(default=None, min_length=1, max_length=240)
    question: str | None = Field(default=None, max_length=4000)
    answer_by_id: int | None = None          # 0 takes the person off
    due_date: str | None = Field(default=None, max_length=10)


def _answerer(db, project_id, user_id):
    """Somebody active who can open the project, or nobody."""
    if not user_id:
        return None
    person = db.get(User, user_id)
    if person is None or not person.active or not can_access_project(db, person, project_id):
        raise HTTPException(422, 'Choose someone who works on this project to answer.')
    return person.id


def rfi_out(db, r) -> dict:
    person = db.get(User, r.answer_by_id) if r.answer_by_id else None
    return {'id': r.id, 'project_id': r.project_id, 'rfi_no': r.rfi_no, 'kind': r.kind, 'title': r.title, 'question': r.question or '',
            'answer_by_id': r.answer_by_id, 'answer_by': (person.display_name or person.username) if person else '',
            'status': r.status, 'due_date': r.due_date, 'response': r.response or ''}


@router.get('/rfis')
def list_rfis(project_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    q = select(ProjectRfi)
    if project_id is not None:
        _require_project(db, user, project_id)
        q = q.where(ProjectRfi.project_id == project_id)
    elif allowed is not None:
        q = q.where(ProjectRfi.project_id.in_(allowed or {-1}))
    gone = _gone_project_ids(db)
    if gone:
        q = q.where(ProjectRfi.project_id.not_in(gone))
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    rows = list(db.scalars(q.order_by(ProjectRfi.id.desc())))
    return {'rfis': [
        {**rfi_out(db, r), 'project_name': pnames.get(r.project_id, '')}
        for r in rows
    ]}


def build_rfi(db, user, v):
    _require_project(db, user, v.project_id)
    if v.kind not in RFI_KINDS:
        raise HTTPException(422, f'Kind must be one of: {", ".join(RFI_KINDS)}')
    r = ProjectRfi(
        project_id=v.project_id, rfi_no=v.rfi_no.strip(), kind=v.kind,
        title=v.title.strip(), status='open', due_date=_iso(v.due_date, 'Due date'),
        question=v.question.strip() or None, answer_by_id=_answerer(db, v.project_id, v.answer_by_id),
        response=v.response.strip(), created_by=user.id,
    )
    return r


def _ask(db, r, user):
    """Tell the person who must answer, once, unless they chose themselves."""
    if r.answer_by_id and r.answer_by_id != user.id:
        from . import notifications
        notifications.send(db, [r.answer_by_id], kind='rfi_asked', urgency='normal', title='A question needs your answer',
                           body=f'{r.rfi_no}: {r.title}', link='/#/rfiboq', created_by_id=user.id)


@router.post('/rfis')
def create_rfi(v: RfiIn, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    r = build_rfi(db, user, v)
    db.add(r)
    db.flush()
    add_audit(db, 'create', 'rfi', r.id, 'Added RFI or submittal', actor=user.username)
    _ask(db, r, user)
    db.commit()
    db.refresh(r)
    return {'rfi': rfi_out(db, r)}


def patch_rfi(db, user, r, v):
    _require_project(db, user, r.project_id)
    if v.status is not None:
        if v.status not in RFI_STATUSES:
            raise HTTPException(422, f'Status must be one of: {", ".join(RFI_STATUSES)}')
        r.status = v.status
    if v.response is not None:
        r.response = v.response.strip()
    if v.rfi_no is not None:
        if not v.rfi_no.strip():
            raise HTTPException(422, 'Give the reference number, like RFI-001.')
        r.rfi_no = v.rfi_no.strip()
    if v.kind is not None:
        if v.kind not in RFI_KINDS:
            raise HTTPException(422, f'Kind must be one of: {", ".join(RFI_KINDS)}')
        r.kind = v.kind
    if v.title is not None:
        if not v.title.strip():
            raise HTTPException(422, 'Give the subject.')
        r.title = v.title.strip()
    if v.question is not None:
        r.question = v.question.strip() or None
    if v.answer_by_id is not None:
        r.answer_by_id = _answerer(db, r.project_id, v.answer_by_id)
    if v.due_date is not None:
        r.due_date = _iso(v.due_date, 'Due date')
    return r


@router.patch('/rfis/{rfi_id}')
def update_rfi(rfi_id: int, v: RfiPatch, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    r = db.get(ProjectRfi, rfi_id)
    if r is None:
        raise HTTPException(404, 'RFI/Submittal not found.')
    before = r.answer_by_id
    r = patch_rfi(db, user, r, v)
    db.flush()
    if r.answer_by_id != before:
        _ask(db, r, user)
    add_audit(db, 'update', 'rfi', r.id, 'Updated RFI or submittal', actor=user.username)
    db.commit()
    return {'rfi': rfi_out(db, r)}


# ---- 5. BOQ & Quantity Progress (integer paise) --------------------------------------------------------------

MAX_BOQ_QTY = 1_000_000_000            # more than any building holds, in any unit
MAX_BOQ_RATE_PAISE = 10 ** 12          # ₹1,000 crore for one unit


class BoqIn(BaseModel):
    project_id: int
    item_code: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=240)
    unit: str = Field(default='sqft')
    planned_qty: float = Field(gt=0, le=MAX_BOQ_QTY)
    completed_qty: float = Field(default=0.0, ge=0, le=MAX_BOQ_QTY)
    rate_paise: int = Field(default=0, ge=0, le=MAX_BOQ_RATE_PAISE)


class BoqPatch(BaseModel):
    """Every field the Add BOQ form asks for can be changed, except the project."""
    completed_qty: float | None = Field(default=None, ge=0, le=MAX_BOQ_QTY)
    item_code: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, min_length=1, max_length=240)
    unit: str | None = None
    planned_qty: float | None = Field(default=None, gt=0, le=MAX_BOQ_QTY)
    rate_paise: int | None = Field(default=None, ge=0, le=MAX_BOQ_RATE_PAISE)


@router.get('/boq')
def list_boq(project_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    q = select(BoqItem)
    if project_id is not None:
        _require_project(db, user, project_id)
        q = q.where(BoqItem.project_id == project_id)
    elif allowed is not None:
        q = q.where(BoqItem.project_id.in_(allowed or {-1}))
    gone = _gone_project_ids(db)
    if gone:
        q = q.where(BoqItem.project_id.not_in(gone))
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    rows = list(db.scalars(q.order_by(BoqItem.id.desc())))
    ordered = boq_ordered(db, [b.id for b in rows])
    return {'boq': [
        {'id': b.id, 'project_id': b.project_id, 'project_name': pnames.get(b.project_id, ''),
         'item_code': b.item_code, 'description': b.description, 'unit': b.unit,
         'planned_qty': b.planned_qty, 'completed_qty': b.completed_qty,
         'pct': round(b.completed_qty / b.planned_qty * 100.0, 1) if b.planned_qty else 0.0,
         'rate_paise': int(b.rate_paise or 0), 'ordered_qty': ordered.get(b.id, 0)}
        for b in rows
    ]}


def build_boq(db, user, v):
    _require_project(db, user, v.project_id)
    if v.unit not in BOQ_UNITS:
        raise HTTPException(422, f'Unit must be one of: {", ".join(BOQ_UNITS)}')
    b = BoqItem(
        project_id=v.project_id, item_code=v.item_code.strip(), description=v.description.strip(),
        unit=v.unit, planned_qty=v.planned_qty, completed_qty=v.completed_qty,
        rate_paise=int(v.rate_paise), created_by=user.id,
    )
    return b


@router.post('/boq')
def create_boq(v: BoqIn, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    b = build_boq(db, user, v)
    db.add(b)
    db.flush()
    add_audit(db, 'create', 'boq_item', b.id, 'Added BOQ item', actor=user.username)
    db.commit()
    db.refresh(b)
    return {'boq_item': {'id': b.id, 'item_code': b.item_code, 'planned_qty': b.planned_qty, 'completed_qty': b.completed_qty, 'rate_paise': b.rate_paise}}


def patch_boq(db, user, b, v):
    _require_project(db, user, b.project_id)
    for key in ('item_code', 'description'):
        value = getattr(v, key)
        if value is not None:
            if not value.strip():
                raise HTTPException(422, 'Give the BOQ code and description.')
            setattr(b, key, value.strip())
    if v.unit is not None:
        if v.unit not in BOQ_UNITS:
            raise HTTPException(422, f'Unit must be one of: {", ".join(BOQ_UNITS)}')
        b.unit = v.unit
    if v.planned_qty is not None:
        b.planned_qty = v.planned_qty
    if v.rate_paise is not None:
        b.rate_paise = int(v.rate_paise)
    if v.completed_qty is not None:
        b.completed_qty = v.completed_qty
    return b


@router.patch('/boq/{item_id}')
def update_boq(item_id: int, v: BoqPatch, user: User = Depends(permit(*WORK_WRITE_ROLES)), db: Session = Depends(get_db)):
    b = db.get(BoqItem, item_id)
    if b is None:
        raise HTTPException(404, 'BOQ item not found.')
    b = patch_boq(db, user, b, v)
    db.flush()
    add_audit(db, 'update', 'boq_item', b.id, 'Updated BOQ item', actor=user.username)
    db.commit()
    return {'boq_item': {'id': b.id, 'item_code': b.item_code, 'description': b.description, 'unit': b.unit,
                         'planned_qty': b.planned_qty, 'completed_qty': b.completed_qty, 'rate_paise': b.rate_paise}}


# ---- 6. Tasks Due-Date Filter & CSV Export -------------------------------------------------------------------

@router.get('/tasks')
def list_filtered_tasks(due_within_days: int | None = Query(default=None, ge=0, le=365), project_id: int | None = None,
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    allowed = visible_project_ids(db, user)
    q = select(Task).where(Task.deleted_at.is_(None))
    if project_id is not None:
        q = q.where(Task.project_id == project_id)
    if allowed is not None:
        q = q.where(Task.project_id.in_(allowed or {-1}))
    gone = _gone_project_ids(db)
    if gone:
        q = q.where(or_(Task.project_id.is_(None), Task.project_id.not_in(gone)))
    rows = list(db.scalars(q.order_by(Task.due_date, Task.id)))
    if due_within_days is not None:
        today = _firm_today()
        cutoff = (today + timedelta(days=due_within_days)).isoformat()
        rows = [t for t in rows if t.due_date and str(t.due_date) <= cutoff and t.status not in CLOSED_TASK_STATUSES]
    rows.sort(key=lambda t: t.status in CLOSED_TASK_STATUSES)     # open work first; finished tasks keep their date order at the end
    pnames = {p.id: p.name for p in db.scalars(select(Project))}
    return {'tasks': [
        {'id': t.id, 'project_id': t.project_id, 'project_name': pnames.get(t.project_id, ''),
         'title': t.title, 'assignee': t.assignee or '', 'due_date': str(t.due_date or ''),
         'status': t.status, 'progress_pct': getattr(t, 'progress_pct', 0)}
        for t in rows
    ]}


from .csv_safe import spreadsheet_cell   # noqa: E402  (one guard for every spreadsheet)



@router.get('/tasks/export.csv')
def export_tasks_csv(due_within_days: int | None = Query(default=None, ge=0, le=365), project_id: int | None = None,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = list_filtered_tasks(project_id=project_id, due_within_days=due_within_days, user=user, db=db)['tasks']
    buf = StringIO()
    w = csv.writer(buf)
    w.writerow(['ID', 'Project', 'Title', 'Assignee', 'Due Date', 'Status'])
    for t in data:
        w.writerow([t['id']] + [spreadsheet_cell(t[k]) for k in ('project_name', 'title', 'assignee', 'due_date', 'status')])
    return Response(
        content=buf.getvalue(),
        media_type='text/csv; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="studioos-tasks.csv"'},
    )


# ---- 7. Leave & Holiday Requests -----------------------------------------------------------------------------

class LeaveIn(BaseModel):
    kind: str = Field(default='leave')
    from_date: str = Field(min_length=10, max_length=10)
    to_date: str = Field(min_length=10, max_length=10)
    reason: str = Field(default='', max_length=500)


class LeaveReviewIn(BaseModel):
    status: str


@router.get('/leave')
def list_leave(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(LeaveRequest)
    if user.role not in APPROVER_ROLES:
        q = q.where(LeaveRequest.user_id == user.id)
    unames = _user_names(db)
    rows = list(db.scalars(q.order_by(LeaveRequest.id.desc())))
    return {'leave': [
        {'id': r.id, 'user_id': r.user_id, 'user_name': unames.get(r.user_id, ''),
         'kind': r.kind, 'from_date': r.from_date, 'to_date': r.to_date,
         'reason': r.reason or '', 'status': r.status}
        for r in rows
    ]}


@router.post('/leave')
def create_leave(v: LeaveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if v.kind not in LEAVE_KINDS:
        raise HTTPException(422, f'Kind must be one of: {", ".join(LEAVE_KINDS)}')
    first, last = _iso(v.from_date, 'Start date'), _iso(v.to_date, 'End date')
    if last < first:
        raise HTTPException(422, 'End date must be on or after start date.')
    r = LeaveRequest(
        user_id=user.id, kind=v.kind, from_date=first, to_date=last,
        reason=v.reason.strip(), status='pending',
    )
    db.add(r)
    db.flush()
    add_audit(db, 'create', 'leave_request', r.id, 'Requested leave or holiday', actor=user.username)
    db.commit()
    db.refresh(r)
    return {'leave': {'id': r.id, 'kind': r.kind, 'from_date': r.from_date, 'to_date': r.to_date, 'status': r.status}}


@router.patch('/leave/{leave_id}')
def review_leave(leave_id: int, v: LeaveReviewIn, user: User = Depends(permit(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    r = db.get(LeaveRequest, leave_id)
    if r is None:
        raise HTTPException(404, 'Leave request not found.')
    if v.status not in ('approved', 'rejected'):
        raise HTTPException(422, 'Status must be approved or rejected.')
    if r.status != 'pending':
        raise HTTPException(409, 'This leave request has already been decided or cancelled, so there is nothing to decide.')
    if r.user_id == user.id and user.role != 'admin':
        raise HTTPException(403, 'Someone else must review your own leave request.')
    r.status = v.status
    r.reviewed_by = user.id
    db.flush()
    add_audit(db, 'update', 'leave_request', r.id, 'Reviewed leave request', actor=user.username)
    db.commit()
    return {'leave': {'id': r.id, 'status': r.status}}
