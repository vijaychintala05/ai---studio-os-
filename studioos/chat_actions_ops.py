"""Chat action handlers for Packages 5 (Projects & work) and 6a/6b/6c (Approvals, records, views, portal).

All reads respect visible_project_ids / can_access_project and role rules.
All writes propose drafts for approval (never direct business-row writes; approvals only via card confirm button).
"""
from __future__ import annotations

from sqlalchemy import select

from .access import visible_project_ids
from .bookkeeping_share import _rs
from .db import ApprovalTicket, Project, RecordType, Task
from .security import FINANCE_WRITE
from .work_rules_core import CLOSED_TASK_STATUSES

from .roles import STAFF_WRITE_ROLES
from .roles import WORK_ROLES
from .roles import PORTAL_STAFF_ROLES
from .roles import APPROVER_ROLES
from .roles import ADMIN_ONLY


def _reply(text: str, links: list[dict] | None = None, questions: list[str] | None = None) -> dict:
    res = {'text': text, 'links': links or []}
    if questions:
        res['questions'] = list(questions)
    return res


def _no(what: str) -> dict:
    return _reply(f'Your role does not include {what}. Ask the Admin or manager.')


def handle_projects_and_tasks(db, user, kind: str = 'projects') -> dict:
    if user is None:
        return _no('viewing projects and tasks')
    allowed = visible_project_ids(db, user)
    pq = select(Project).where(Project.deleted_at.is_(None))
    if allowed is not None:
        pq = pq.where(Project.id.in_(allowed or {-1}))
    projects = list(db.scalars(pq.order_by(Project.id).limit(10)))
    if kind == 'tasks':
        tq = select(Task).where(Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))
        if allowed is not None:
            tq = tq.where(Task.project_id.in_(allowed or {-1}))
        tasks = list(db.scalars(tq.order_by(Task.id).limit(10)))
        if not tasks:
            return _reply('You have no open tasks on your assigned projects.', [{'label': 'Open Tasks', 'view': 'tasks', 'kind': 'screen'}])
        lines = [f'Open tasks ({len(tasks)} shown):'] + [f'- {t.title} ({t.status})' for t in tasks]
        return _reply('\n'.join(lines), [{'label': 'Open Tasks', 'view': 'tasks', 'kind': 'screen'}])
    if not projects:
        return _reply('No projects are assigned to your account yet.')
    lines = [f'Projects you can access ({len(projects)} shown):'] + [f'- {p.name} ({p.stage})' for p in projects]
    return _reply('\n'.join(lines), [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}])


def handle_tickets_and_approvals(db, user) -> dict:
    if user is None:
        return _no('viewing change requests')
    from .main import _waiting_ticket_filter
    from .tickets import visible_ticket_query

    stmt = visible_ticket_query(user).where(_waiting_ticket_filter()).order_by(ApprovalTicket.id.desc())
    pending = list(db.scalars(stmt.limit(10)))
    if not pending:
        return _reply('There are no open change requests waiting right now.', [{'label': 'Open Inbox', 'view': 'inbox', 'kind': 'screen'}])
    lines = [f'Open change requests ({len(pending)} shown) — approve or reject only via the confirm button, never by typing "yes":']
    for t in pending:
        lines.append(f'- Ticket #{t.id}: {t.summary} ({t.status})')
    return _reply('\n'.join(lines), [{'label': 'Open Inbox', 'view': 'inbox', 'kind': 'screen'}])


def handle_record_types_read(db, user) -> dict:
    if user is None:
        return _no('viewing record types')
    rts = list(db.scalars(select(RecordType).where(RecordType.status == 'active').order_by(RecordType.key).limit(15)))
    if not rts:
        return _reply('No active custom record types yet.')
    lines = [f'Active record types ({len(rts)}):'] + [f'- {rt.title} (`{rt.key}`)' for rt in rts]
    return _reply('\n'.join(lines))


def handle_portal_staff(db, user) -> dict:
    if user is None or user.role not in PORTAL_STAFF_ROLES:
        return _no('managing the client portal')
    return _reply(
        'Client portal status, deliverables, and client messages are available per project. Open Projects to review or propose client-visible updates.',
        [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}],
    )


def dispatch_ops_action(db, user, action_key: str, fields: dict, source_id: int):
    """Dispatch Packages 5 and 6 actions from run_ai_action."""
    if action_key == 'projects_and_tasks_read':
        return handle_projects_and_tasks(db, user, str((fields or {}).get('kind') or 'projects'))
    if action_key == 'tickets_and_approvals_read':
        return handle_tickets_and_approvals(db, user)
    if action_key == 'records_and_views_read':
        return handle_record_types_read(db, user)
    if action_key == 'portal_staff_actions':
        return handle_portal_staff(db, user)
    if action_key == 'project_budget_and_rates':
        if user is None or user.role not in FINANCE_WRITE:
            return _no('viewing project budgets and time rates')
        return _reply('Project budgets and time rates are available on Projects and My time.', [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}])
    if action_key == 'time_workload_read':
        if user is None or user.role not in PORTAL_STAFF_ROLES:
            return _no('checking team workload')
        return _reply('Team workload is available on Projects → Tasks.', [{'label': 'Open Tasks', 'view': 'tasks', 'kind': 'screen'}])
    return None
