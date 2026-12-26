"""Chat action handlers for Packages 5 (Projects & work) and 6a/6b/6c (Approvals, records, views, portal).

All reads respect visible_project_ids / can_access_project and role rules.
All writes propose drafts for approval (never direct business-row writes; approvals only via card confirm button).
"""
from __future__ import annotations

from sqlalchemy import select

from .access import visible_project_ids
from .money_format import inr_with_paise as _rs
from .db import ApprovalTicket, Project, RecordType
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


def _count_line(what: str, total: int, most: int) -> str:
    return f'{what} ({total}):' if total <= most else f'{what} (the first {most} of {total}):'


def _day(value) -> str:
    from .approval_facts import day_words
    return day_words(value)


def handle_projects_and_tasks(db, user, kind: str = 'projects') -> dict:
    if user is None:
        return _no('viewing projects and tasks')
    from .main import get_projects, get_tasks

    if kind in ('tasks', 'my_tasks'):
        link = [{'label': 'Open Tasks', 'view': 'tasks', 'kind': 'screen'}]
        everyone = tasks = [task for task in get_tasks(user=user, db=db) if task['status'] not in CLOSED_TASK_STATUSES]
        if kind == 'my_tasks':      # "my open tasks" means the ones given to me, soonest due first
            from .access import person_keys
            keys = person_keys(user)
            tasks = sorted((t for t in tasks if (t.get('assignee') or '').strip().lower() in keys), key=lambda t: t.get('due_date') or '9999')
        if not tasks:
            others = f' {len(everyone)} open {"task is" if len(everyone) == 1 else "tasks are"} given to other people or nobody yet.' if everyone else ''
            return _reply(('No open task is given to you.' if kind == 'my_tasks' else 'You have no open tasks you can see.') + others, link)
        lines = [_count_line('Your open tasks' if kind == 'my_tasks' else 'Open tasks', len(tasks), 10)]
        for task in tasks[:10]:
            more = [x for x in (task.get('project') or '', f"due {_day(task['due_date'])}" if task.get('due_date') else '') if x]
            lines.append(f"- {task['title']}" + (f" ({', '.join(more)})" if more else ''))
        return _reply('\n'.join(lines), link)
    everything = get_projects(user=user, db=db)
    projects = everything[:10]
    if not projects:
        return _reply('No projects are assigned to your account yet.', [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}])
    lines = [_count_line('Projects you can access', len(everything), 10)] + [f"- {project['name']} ({project['stage']})" for project in projects]
    return _reply('\n'.join(lines), [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}])


def handle_tickets_and_approvals(db, user) -> dict:
    if user is None:
        return _no('viewing change requests')
    from .db import ApprovalTicketItem
    from .tickets import visible_ticket_query, waiting_for

    waiting = waiting_for(db, user)[::-1]       # the same requests as Home and Approvals count, newest first
    if not waiting:                             # someone who approves nothing sees where their own requests stand
        undecided = select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id == ApprovalTicket.id, ApprovalTicketItem.status == 'pending').exists()
        waiting = list(db.scalars(visible_ticket_query(user).where(ApprovalTicket.status.notin_(('committed', 'reversed')), undecided)
                                  .order_by(ApprovalTicket.id.desc())))
    pending = waiting[:10]
    if not pending:
        return _reply('There are no open change requests waiting right now.', [{'label': 'Open Inbox', 'view': 'inbox', 'kind': 'screen'}])
    from .approval_facts import request_words
    items: dict[int, list] = {}
    for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id.in_([t.id for t in pending])).order_by(ApprovalTicketItem.id)):
        items.setdefault(item.ticket_id, []).append(item)
    lines = [_count_line('Requests waiting for approval', len(waiting), 10)]
    for t in pending:
        said = request_words(db, t, items.get(t.id, []))
        who = f", from {said['requested_by']}" if said.get('requested_by') else ''
        lines.append(f"- #{t.id}: {said['headline']}{who}")
    lines.append('Open one to approve or send it back. Typing "yes" here approves nothing.')
    # Each opens the full review screen, where the person sees every detail and warning before deciding.
    review = [{'label': f'Review #{t.id}', 'kind': 'ticket', 'id': t.id} for t in pending]
    return _reply('\n'.join(lines), [*review, {'label': 'Open Inbox', 'view': 'inbox', 'kind': 'screen'}])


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
    result = _reply(
        'Client portal status, deliverables, and client messages are available per project. Open Projects to review or propose client-visible updates.',
        [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}],
    )
    result['gap'] = {'reason': 'page_only', 'action': 'portal_staff_actions'}
    return result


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
        from . import budget_routes, time_routes
        values = fields or {}
        link = [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}]
        if str(values.get('report') or '').strip().casefold() == 'rates':
            rows = time_routes.rates(user=user, db=db)
            if not rows:
                return _reply('No time rates are set up yet.', link)
            lines = ['Time rates (first 20 shown):']
            lines.extend(f"- Person #{row['user_id']}: {_rs(int(row['rate_paise_per_hour']))} per hour from {row['effective_from']}" for row in rows[:20])
            if len(rows) > 20:
                lines.append('The list is shortened.')
            return _reply('\n'.join(lines), link)
        project = values.get('project') or values.get('project_id')
        if not project:
            result = _reply('Which project should I check the budget for?', link, ['project'])
            result['clarify_ops'] = {'action': 'project_budget_and_rates', 'missing': 'project', 'fields': {}}
            return result
        allowed = visible_project_ids(db, user)
        query = select(Project).where(Project.deleted_at.is_(None))
        if allowed is not None:
            query = query.where(Project.id.in_(allowed or {-1}))
        projects = list(db.scalars(query))
        matches = [p for p in projects if str(p.id) == str(project) or p.name.casefold() == str(project).strip().casefold()]
        if len(matches) != 1:
            result = _reply('I could not find that project. Which project?', link, ['project'])
            result['clarify_ops'] = {'action': 'project_budget_and_rates', 'missing': 'project', 'fields': {}}
            return result
        data = budget_routes.money_view(project_id=matches[0].id, user=user, db=db)
        return _reply(f"Project money for {matches[0].name}: contract value {_rs(int(data['contract_value_paise']))}; "
                      f"cost to date {_rs(int(data['cost_to_date_paise']))}; approved time {_rs(int(data['approved_time_paise']))}. "
                      f"Cost basis: {data['expense_basis']}. Invoiced and received amounts are not available in this view.", link)
    if action_key == 'purchase_and_boq_read':
        if user is None or user.role not in FINANCE_WRITE:
            return _no('viewing purchase rates and orders')
        from . import purchase_reads
        return purchase_reads.answer(db, user, fields)
    if action_key == 'time_workload_read':
        if user is None or user.role not in PORTAL_STAFF_ROLES:
            return _no('checking team workload')
        from fastapi import HTTPException
        from . import time_routes
        values = fields or {}
        link = [{'label': 'Open Tasks', 'view': 'tasks', 'kind': 'screen'}]
        assignee = values.get('assignee')
        due_date = values.get('due_date')
        if not isinstance(assignee, str) or not assignee.strip():
            result = _reply('Who should I check?', link, ['assignee'])
            result['clarify_ops'] = {'action': 'time_workload_read', 'missing': 'assignee',
                                     'fields': {'due_date': due_date} if isinstance(due_date, str) and len(due_date) <= 20 else {}}
            return result
        if not isinstance(due_date, str) or not due_date.strip():
            result = _reply('What is the due date? Use YYYY-MM-DD.', link, ['due_date'])
            result['clarify_ops'] = {'action': 'time_workload_read', 'missing': 'due_date', 'fields': {'assignee': assignee[:200]}}
            return result
        try:
            data = time_routes.workload(assignee=assignee.strip(), due_date=due_date.strip(), start_date='', estimate_minutes=0, task_id=0, user=user, db=db)
        except HTTPException:
            result = _reply('I could not check that workload. Enter a valid due date as YYYY-MM-DD.', link, ['due_date'])
            result['clarify_ops'] = {'action': 'time_workload_read', 'missing': 'due_date', 'fields': {'assignee': assignee[:200]}}
            return result
        if not data.get('person_known'):
            return _reply('I could not find that person.', link)
        lines = [f"Workload for {assignee.strip()} through {due_date.strip()}: peak {int(data.get('peak_minutes') or 0)} minutes per day."]
        lines.extend(str(warning) for warning in data.get('warnings') or [])
        days = data.get('overloaded_days') or []
        if days:
            lines.append('Overloaded days: ' + ', '.join(days[:20]))
        return _reply('\n'.join(lines), link)
    return None
