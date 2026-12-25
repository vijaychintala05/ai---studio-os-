"""Schedule screens: the plan with its links, critical path and baselines, what a move would shift, planned against actual,
who is busy each week, and reading a task list from a file. Nothing here changes a task: moves and imports are drafted through
/api/work/propose and saved by approving the ticket. Rules live in schedule_rules.py and schedule_import.py.
"""
from __future__ import annotations

import base64
import csv
import datetime as dt
from io import StringIO

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import schedule_import, schedule_rules as rules
from .access import can_access_project
from .client_portal_routes import PortalContext, portal_context
from .csv_safe import spreadsheet_cell
from .db import Project, SessionLocal, User
from .deps import get_db
from .roles import PEOPLE_INSIGHT_ROLES, PROJECT_MANAGE_ROLES, TASK_CREATE_ROLES, TASK_SCREEN_ROLES
from .security import current_user, permit

router = APIRouter(tags=['Schedules'])


def _project(db, user, project_id):
    project = db.get(Project, project_id)
    if project is None or project.deleted_at or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    return project


def _may_approve(db, user, kind):
    from .tickets import can_review
    return can_review(db, user.role, kind, user_id=user.id)


@router.get('/api/work/projects/{project_id}/schedule')
def project_schedule(project_id: int, baseline_id: int | None = Query(default=None, ge=1),
                     user: User = Depends(permit(*TASK_SCREEN_ROLES)), db: Session = Depends(get_db)):
    _project(db, user, project_id)
    try:
        plan = rules.schedule(db, project_id, baseline_id)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    # What this person's buttons may do. The server checks every one of them again.
    plan['can'] = {'move': user.role in TASK_CREATE_ROLES, 'plan': user.role in PROJECT_MANAGE_ROLES, 'hours': user.role in PEOPLE_INSIGHT_ROLES,
                   'approve': [k for k in ('work_reschedule', 'work_import', 'work_link', 'work_unlink', 'work_baseline', 'work_client_schedule')
                               if _may_approve(db, user, k)]}
    return plan


class MoveIn(BaseModel):
    id: int
    start: str = Field(default='', max_length=10)
    due: str = Field(default='', max_length=10)


class PreviewIn(BaseModel):
    changes: list[MoveIn] = Field(min_length=1, max_length=100)
    keep_gaps: bool = False


@router.post('/api/work/projects/{project_id}/reschedule/preview')
def reschedule_preview(project_id: int, v: PreviewIn, user: User = Depends(permit(*TASK_CREATE_ROLES)), db: Session = Depends(get_db)):
    """Everything that would move with these dates. Nothing is written."""
    _project(db, user, project_id)
    try:
        result = rules.preview(db, project_id, {c.id: {'start': c.start, 'due': c.due} for c in v.changes}, v.keep_gaps)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return {**result, 'can_approve': _may_approve(db, user, 'work_reschedule')}


@router.get('/api/work/projects/{project_id}/performance')
def project_performance(project_id: int, baseline_id: int | None = Query(default=None, ge=1),
                        user: User = Depends(permit(*PEOPLE_INSIGHT_ROLES)), db: Session = Depends(get_db)):
    _project(db, user, project_id)
    try:
        return rules.performance(db, project_id, baseline_id)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@router.get('/api/work/workload')
def workload(weeks: int = Query(default=6, ge=1, le=12), first: dt.date | None = None,
             user: User = Depends(permit(*PEOPLE_INSIGHT_ROLES)), db: Session = Depends(get_db)):
    return rules.workload(db, user, weeks, first)


class ImportIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    file_b64: str = Field(min_length=1, max_length=7_000_000)


@router.post('/api/work/projects/{project_id}/import/preview')
def import_preview(project_id: int, v: ImportIn, user: User = Depends(permit(*PROJECT_MANAGE_ROLES)), db: Session = Depends(get_db)):
    """The tasks in a file, to look over first. Nothing is written and the file is not kept."""
    _project(db, user, project_id)
    try:
        data = base64.b64decode(v.file_b64, validate=True)
    except ValueError as error:
        raise HTTPException(400, 'The uploaded file could not be read.') from error
    try:
        return {**schedule_import.read_file(db, project_id, v.filename, data), 'can_approve': _may_approve(db, user, 'work_import')}
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


def _csv(rows, name):
    buffer = StringIO()
    csv.writer(buffer).writerows([[spreadsheet_cell(c) for c in row] for row in rows])
    return Response(content='\ufeff' + buffer.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{name}"'})


@router.get('/api/work/projects/{project_id}/schedule.csv')
def export_schedule(project_id: int, user: User = Depends(permit(*TASK_SCREEN_ROLES)), db: Session = Depends(get_db)):
    """The plan as a spreadsheet that the import reads back."""
    _project(db, user, project_id)
    return _csv(schedule_import.export_rows(rules.schedule(db, project_id)), f'schedule-{project_id}.csv')


@router.get('/portal-api/schedule')
def portal_schedule(ctx: PortalContext = Depends(portal_context)):
    """The client's own project plan: only stages and tasks marked for the client, and only when a manager switched it on."""
    with SessionLocal() as db:
        stages = rules.client_schedule(db, ctx.project_id)
    return {'shown': stages is not None, 'stages': stages or []}
