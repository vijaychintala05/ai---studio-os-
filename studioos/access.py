"""Per-project access (v0.6.3).

Admin, manager and accounts roles work across the whole firm and see every
project. Every other role (architect, site engineer, viewer) sees only the
projects the Admin has assigned them to. Enforced in the backend for every
read and write that names a project, including what the AI is shown.
"""
from __future__ import annotations
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import ProjectMember, Project

from .roles import ALL_PROJECTS_ROLES as ALL_PROJECT_ROLES


def sees_all_projects(user) -> bool:
    return getattr(user, 'role', None) in ALL_PROJECT_ROLES


def visible_project_ids(db: Session, user) -> set[int] | None:
    """None means every project; otherwise the set of assigned project ids."""
    if sees_all_projects(user):
        return None
    return set(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)).all())


def can_access_project(db: Session, user, project_id) -> bool:
    if project_id is None:
        return sees_all_projects(user)
    allowed = visible_project_ids(db, user)
    return allowed is None or int(project_id) in allowed


def require_project_access(db: Session, user, project_id) -> None:
    if not can_access_project(db, user, project_id):
        # 404, not 403: do not confirm that a project you cannot see exists.
        raise HTTPException(404, 'Project not found')


def filter_projects(projects: list[dict], allowed: set[int] | None) -> list[dict]:
    return projects if allowed is None else [p for p in projects if p['id'] in allowed]


def project_names_for(db: Session, user) -> set[str]:
    allowed = visible_project_ids(db, user)
    rows = db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()
    return {p.name.casefold() for p in rows if allowed is None or p.id in allowed}


def task_visible(user, allowed: set[int] | None, task) -> bool:
    """Whether `user` may see `task` (handles both project tasks and personal/non-project tasks)."""
    if task is None or getattr(task, 'deleted_at', None):
        return False
    project_id = getattr(task, 'project_id', None)
    if project_id is not None:
        return allowed is None or int(project_id) in allowed
    # Personal / non-project task: never visible to external viewers/clients.
    role = getattr(user, 'role', None)
    if role == 'viewer':
        return False
    visibility = (getattr(task, 'visibility', None) or 'private').strip().lower()
    if visibility == 'team':
        return True
    uid = getattr(user, 'id', None)
    if uid is not None and getattr(task, 'created_by_id', None) == uid:
        return True
    names = {str(n).casefold() for n in (getattr(user, 'display_name', None), getattr(user, 'username', None)) if n}
    assignee = str(getattr(task, 'assignee', '') or '').strip().casefold()
    if assignee and assignee in names:
        return True
    collabs = getattr(task, 'collaborators', None) or []
    return any(str(c or '').strip().casefold() in names for c in collabs)


def can_access_task(db: Session, user, task) -> bool:
    return task_visible(user, visible_project_ids(db, user), task)
