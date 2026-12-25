"""Bounded V2 work tools using the Work hub readers and the normal task ticket path."""
from sqlalchemy import select

from . import chat_sources

REGISTER = 'project_work_register'
BULK_REASSIGN = 'propose_bulk_task_reassignment'
MAX_ROWS = 8
MAX_ALL_ROWS = 20           # a register read across every project
MAX_ALL_PROJECTS = 25
# Only screen fields needed for a summary. Do not send URLs, evidence, or BOQ rates to the model.
REGISTERS = {
    'milestones': ('Milestones', 'list_milestones', (
        ('Title', 'title'), ('Phase', 'phase'), ('Target date', 'target_date'),
        ('Status', 'status'), ('Progress (%)', 'progress_pct'))),
    'drawings': ('Drawings', 'list_drawings', (
        ('Drawing', 'drawing_no'), ('Title', 'title'), ('Revision', 'revision'),
        ('Status', 'status'), ('Revision assignee', 'revision_assignee_name'))),
    'rfis': ('RFIs and submittals', 'list_rfis', (
        ('Reference', 'rfi_no'), ('Type', 'kind'), ('Subject', 'title'),
        ('Status', 'status'), ('Due date', 'due_date'))),
    'boq': ('BOQ progress', 'list_boq', (
        ('Code', 'item_code'), ('Description', 'description'), ('Unit', 'unit'),
        ('Planned', 'planned_qty'), ('Completed', 'completed_qty'), ('Complete (%)', 'pct'))),
}

REGISTER_TOOL = {
    'name': REGISTER,
    'description': 'Read the Work hub register for one project, or for every project when none is named. Covers milestones, drawing revisions, RFIs, and BOQ progress. No writes or rates.',
    'parameters': {'type': 'object', 'required': ['register'], 'properties': {
        'register': {'type': 'string', 'enum': list(REGISTERS)},
        'project': {'type': 'string', 'description': 'Project name or number, only when the person named one.'},
    }},
}


def bulk_tool(user):
    from .agent_drafts import MAX_PROPOSALS, _action_allowed
    from .chat_structured_drafts import kind_allowed

    if user is None or not kind_allowed('update_task', user) or not _action_allowed('timer_and_work_propose', user):
        return None
    return {
        'name': BULK_REASSIGN,
        'description': 'Draft reassignment of explicitly identified open tasks within one project to one named person. '
                       'Does not change collaborators, schedules, or review status. One approval ticket, no saves.',
        'parameters': {'type': 'object', 'required': ['project_id', 'task_ids', 'assignee'], 'properties': {
            'project_id': {'type': 'integer'},
            'task_ids': {'type': 'array', 'minItems': 2, 'maxItems': MAX_PROPOSALS, 'items': {'type': 'integer'}},
            'assignee': {'type': 'string', 'description': 'Exact name or username selected by the person.'},
        }},
    }


def read_register(db, user, args, sink):
    from fastapi import HTTPException
    from . import work_mgmt_routes as work
    from .access import visible_project_ids
    from .agent_pilot import _pick, ask
    from .db import Project

    args = args if isinstance(args, dict) else {}
    register = args.get('register')
    if not isinstance(register, str) or register not in REGISTERS:
        return {'error': 'Choose milestones, drawings, RFIs, or BOQ progress.'}
    requested = args.get('project', '')
    if not isinstance(requested, str) or len(requested) > 200:
        return {'error': 'Enter one project name or number.'}
    allowed = visible_project_ids(db, user)
    stmt = select(Project.id, Project.name).where(Project.deleted_at.is_(None)).order_by(Project.name, Project.id)
    if allowed is not None:
        stmt = stmt.where(Project.id.in_(allowed))
    if not requested.strip():
        projects = db.execute(stmt).all()
        if len(projects) > MAX_ALL_PROJECTS:
            return ask(sink, 'Which project should I look up?')
        return _register_everywhere(db, user, projects, register, sink)
    project, matches = _pick(db.execute(stmt).all(), requested)
    if project is None:
        if matches:
            choices = [f'{name} (project #{ident})' for ident, name in matches[:MAX_ROWS]]
            return ask(sink, 'Which project do you mean? ' + ', '.join(choices), choices)
        return {'error': 'I could not find that project among the ones you can see.'}
    ident, name = project
    title, reader, fields = REGISTERS[register]
    try:
        all_rows = getattr(work, reader)(ident, user, db)[register]
    except HTTPException:
        return {'error': 'I could not open that project register.'}
    chat_sources.note(sink, 'project', ident)
    link = {'kind': 'screen', 'view': 'workmgmt', 'label': 'Open Work hub'}
    links = sink.setdefault('report_links', [])
    if link not in links:
        links.append(link)
    return {'title': title + ' · ' + name, 'project_id': ident,
            'record_ids': [row['id'] for row in all_rows[:MAX_ROWS]],
            'columns': [label for label, key in fields],
            'rows': [[row[key] for label, key in fields] for row in all_rows[:MAX_ROWS]],
            'truncated': len(all_rows) > MAX_ROWS,
            'note': 'Only the listed fields are verified. Record IDs follow row order. For rates or evidence, open the Work hub.'}


def _register_everywhere(db, user, projects, register, sink):
    """The same screen reader for each project the person may see, so a question need not name one first."""
    from fastapi import HTTPException
    from . import work_mgmt_routes as work
    title, reader, fields = REGISTERS[register]
    found = []
    for ident, name in projects:
        try:
            found += [(ident, name, row) for row in getattr(work, reader)(ident, user, db)[register]]
        except HTTPException:
            continue
    shown = found[:MAX_ALL_ROWS]
    for ident in {ident for ident, _, _ in shown}:
        chat_sources.note(sink, 'project', ident)
    chat_sources.note(sink, 'project', 0, 'scope')
    link = {'kind': 'screen', 'view': 'workmgmt', 'label': 'Open Work hub'}
    if link not in sink.setdefault('report_links', []):
        sink['report_links'].append(link)
    return {'title': title + ' · all projects', 'record_ids': [row['id'] for _, _, row in shown],
            'columns': ['Project', *(label for label, _ in fields)],
            'rows': [[name, *(row[key] for _, key in fields)] for _, name, row in shown],
            'truncated': len(found) > MAX_ALL_ROWS,
            'note': f'{len(found)} found in {len(projects)} projects. Only the listed fields are verified.'}


def draft_bulk(db, user, args, source_id, sink, *, individual=False):
    """Validate the complete selection before staging a single proposal. The domain write is still a ticket commit."""
    from . import chat_structured_drafts as structured, task_panel
    from .access import can_access_project
    from .agent_drafts import MAX_PROPOSALS
    from .agent_pilot import ask
    from .db import Project, Task
    from .work_rules_core import CLOSED_TASK_STATUSES

    if not structured.enabled() or not bulk_tool(user):
        return {'error': 'That task change is not available to you.'}
    args = args if isinstance(args, dict) else {}
    ident, ids, chosen = args.get('project_id'), args.get('task_ids'), args.get('assignee')
    if type(ident) is not int or ident < 1:
        return ask(sink, 'Which project are these tasks in?')
    if (not isinstance(ids, list) or not (1 if individual else 2) <= len(ids) <= MAX_PROPOSALS
            or any(type(key) is not int or key < 1 for key in ids) or len(set(ids)) != len(ids)):
        return {'error': f'Choose between 2 and {MAX_PROPOSALS} different existing tasks from one project.'}
    if not isinstance(chosen, str) or not chosen.strip() or len(chosen) > 120:
        return ask(sink, 'Who should take these tasks?')
    project = db.get(Project, ident)
    if not project or project.deleted_at is not None or not can_access_project(db, user, ident):
        return {'error': 'I could not find that project among the ones you can see.'}
    tasks = {task.id: task for task in db.scalars(
        select(Task).where(Task.id.in_(ids), Task.project_id == ident, Task.deleted_at.is_(None),
                           Task.status.not_in(CLOSED_TASK_STATUSES)))}
    if len(tasks) != len(ids):
        return {'error': 'One or more tasks are unavailable or closed. No reassignment was drafted.'}
    key = chosen.strip().casefold()
    people = task_panel.task_form_options(db, user, ident)['project_context']['members']
    matches = [p for p in people if key in (p['username'].strip().casefold(), p['display_name'].strip().casefold())]
    if len(matches) != 1:
        question = ('Which person should take these tasks? ' + ', '.join(p['username'] for p in matches[:MAX_ROWS])
                    if matches else 'Choose someone listed in the task form for this project.')
        return ask(sink, question, [p['username'] for p in matches[:MAX_ROWS]])
    assignee = matches[0]['username']
    proposals = sink.setdefault('proposals', [])
    if any(p['kind'] == 'update_task' and p['payload'].get('id') in tasks for p in proposals):
        return {'error': 'One of these tasks already has a proposal in this turn. No reassignment was added.'}
    batch = []
    for task_id in ids:
        task = tasks[task_id]
        if str(task.assignee or '').strip().casefold() in {key, assignee.casefold(), matches[0]['display_name'].casefold()}:
            continue
        try:
            kind, data, _, _ = structured.prepare('timer_and_work_propose',
                {'operation': 'update_task', 'id': task_id, 'assignee': assignee}, source_id, agent=True)
            data.update(project=ident, title=task.title)
            task_panel.validate_task_data(db, data, is_update=True, existing_task=task)
        except ValueError as error:
            return {'error': str(error)}
        batch.append({'key': 'timer_and_work_propose', 'kind': kind, 'payload': data})
    if not batch:
        return {'status': 'These tasks are already assigned to that person. No draft was made.'}
    if len(proposals) + len(batch) > MAX_PROPOSALS:
        return {'error': f'This would exceed {MAX_PROPOSALS} proposals in one message. No reassignment was added.'}
    proposals.extend(batch)
    sink.setdefault('bulk_task_ids', set()).update(tasks)
    chat_sources.note(sink, 'project', ident)
    return {'status': 'Draft ready for review. Nothing has been posted or saved.',
            'assignee': assignee, 'task_ids': [p['payload']['id'] for p in batch],
            'unchanged': len(ids) - len(batch)}



CAPACITY = 'project_team_capacity'
CAPACITY_TOOL = {
    'name': CAPACITY, 'description': 'Compare eligible project members before proposing a reassignment. '
        'Use the Work hub overload check. Never assume that low task count means availability.',
    'parameters': {'type': 'object', 'required': ['project_id'], 'properties': {'project_id': {'type': 'integer'}}},
}


def capacity(db, user, args, sink):
    from .access import can_access_project
    from .roles import APPROVER_ROLES, WORK_ROLES
    from .task_panel import task_form_options
    from .work_mgmt_routes import team_capacity

    if user is None or user.role not in APPROVER_ROLES or user.role not in WORK_ROLES:
        return {'error': 'Team planning is unavailable for this role.'}
    ident = args.get('project_id')
    if type(ident) is not int or ident <= 0 or not can_access_project(db, user, ident):
        return {'error': 'Choose a project you can open.'}
    context = task_form_options(db, user, ident)['project_context']
    if not context:
        return {'error': 'Choose an active project.'}
    members = {p['id']: p['username'] for p in context['members']}
    board = [r for r in team_capacity(user, db)['capacity'] if r['user_id'] in members]
    board.sort(key=lambda r: (r['overloaded'], r['overdue_tasks'], r['open_tasks'], r['user_id']))
    chat_sources.note(sink, 'project', ident)
    chat_sources.note(sink, 'scope', user.id, 'team_capacity')
    return {'title': 'Current workload · ' + context['project_name'],
            'columns': ['Person', 'Open', 'Overdue', 'Overloaded', 'Basis'],
            'rows': [[members[r['user_id']], r['open_tasks'], r['overdue_tasks'],
                      'Yes' if r['overloaded'] else 'No', r['overload_basis']] for r in board[:MAX_ROWS]],
            'truncated': len(board) > MAX_ROWS,
            'note': 'Current workload only. Confirm the person and tasks before drafting a change.'}


PERFORMANCE = 'books_performance'
PERFORMANCE_TOOL = {
    'name': PERFORMANCE,
    'description': 'Read monthly company account budget variance or one project’s recorded profitability. Not a forecast.',
    'parameters': {'type': 'object', 'required': ['report', 'month'], 'properties': {
        'report': {'type': 'string', 'enum': ['budget_variance', 'project_profitability']},
        'month': {'type': 'string', 'description': 'YYYY-MM'},
        'company': {'type': 'string'}, 'project_id': {'type': 'integer'}}},
}


def performance(db, user, args, sink, message):
    from calendar import monthrange
    from fastapi import HTTPException
    from . import books_routes, entity_resolution as er
    from .access import can_access_project
    from .agent_pilot import _company_question, ask
    from .db import Project
    from .money_format import inr
    from .roles import BOOKS_ROLES
    from .validators import day_or_none

    if user is None or user.role not in BOOKS_ROLES:
        return {'error': 'Your role does not include this Books report.'}
    report, month = args.get('report'), args.get('month')
    if report not in ('budget_variance', 'project_profitability'):
        return {'error': 'Choose budget variance or project profitability.'}
    start = day_or_none(f'{month}-01')
    if start is None or start.isoformat()[:7] != month:
        return ask(sink, 'Which month should I use? Enter YYYY-MM.')
    pid = args.get('project_id')
    if report == 'budget_variance' and pid is not None:
        return {'error': 'This report covers company accounts, not a single project.'}
    project = None
    if report == 'project_profitability':
        if type(pid) is not int or pid <= 0 or not can_access_project(db, user, pid):
            return ask(sink, 'Which project should I use for profitability?')
        project = db.get(Project, pid)
        if not project or project.deleted_at is not None:
            return {'error': 'Choose an active project.'}
    hint = args.get('company')
    if hint is not None and (not isinstance(hint, str) or not hint.strip()
                             or hint.strip().casefold() not in message.casefold()):
        return ask(sink, 'Which company should I use for this report?')
    choice = er.resolve_entity(db, user, hint=hint, project_id=pid)
    if choice.reason == er.AMBIGUOUS_ENTITY:
        return _company_question(sink, choice)
    if not choice.resolved or (project and project.company_id and project.company_id != choice.entity_id):
        return {'error': 'Choose an available company matching the project.'}
    company = dict(choice.candidates)[choice.entity_id]
    try:
        if project:
            end = start.replace(day=monthrange(start.year, start.month)[1])
            data = books_routes.report_project_profitability(choice.entity_id, start.isoformat(), end.isoformat(), user, db)
            row = next((r for r in data['rows'] if r['project_id'] == pid), None)
            if row is None:
                return {'error': 'No recorded project activity for this company and month. Do not assume zero profit.'}
            chat_sources.note(sink, 'project', pid)
            title = 'Recorded profitability · ' + project.name
            columns = ['Measure', 'Amount']
            rows = [[label, inr(row[field])] for label, field in (
                ('Revenue', 'income_paise'), ('Direct costs', 'cogs_paise'), ('Gross profit', 'gross_profit_paise'),
                ('Operating expenses', 'operating_expense_paise'), ('Approved staff time', 'staff_time_paise'),
                ('Net profit', 'net_profit_paise'))]
        else:
            data = books_routes.report_budget_vs_actual(choice.entity_id, month, user, db)
            if not data['rows']:
                return {'error': 'No account budgets were recorded for this month. No variance is available.'}
            title = 'Budget vs actual'
            columns = ['Account', 'Budget', 'Actual', 'Variance', 'Status']
            rows = [[r['name'], inr(r['budget_paise']), inr(r['actual_paise']), inr(r['variance_paise']), r['status']]
                    for r in data['rows']]
    except (HTTPException, ValueError):
        return {'error': 'Books could not verify this report. Open Reports and check the chosen period.'}
    chat_sources.note(sink, 'finance', choice.entity_id, PERFORMANCE)
    link = {'kind': 'screen', 'view': 'reports', 'label': 'Open Books reports'}
    if link not in sink.setdefault('report_links', []):
        sink['report_links'].append(link)
    return {'title': f'{title} · {company} · {month}', 'columns': columns, 'rows': rows[:MAX_ROWS],
            'truncated': len(rows) > MAX_ROWS,
            'note': 'Recorded amounts only. Missing costs are not estimated. Not a completion forecast.'}


DISTRIBUTE = 'propose_task_distribution'


def distribution_tool(user):
    from .roles import APPROVER_ROLES, WORK_ROLES
    from .agent_drafts import MAX_PROPOSALS

    if not bulk_tool(user) or user.role not in APPROVER_ROLES or user.role not in WORK_ROLES:
        return None
    return {'name': DISTRIBUTE,
            'description': 'Only when asked to distribute specific open tasks among named project members. '
                           'Propose a workload-based split for review. Do not choose the candidate pool yourself.',
            'parameters': {'type': 'object', 'required': ['project_id', 'task_ids', 'candidates'], 'properties': {
                'project_id': {'type': 'integer'},
                'task_ids': {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 2, 'maxItems': MAX_PROPOSALS},
                'candidates': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 2, 'maxItems': MAX_ROWS},
            }}}


def _distribution(ids, people):
    """Stable suggestion only. An unestimated task is one task, never an invented number of hours."""
    load = {r['user_id']: r['open_tasks'] for r in people if not r['overloaded']}
    available = [r for r in people if r['user_id'] in load]
    if len(available) < 2:
        return []
    plan = []
    for ident in sorted(ids):
        person = min(available, key=lambda r: (load[r['user_id']], r['overdue_tasks'], r['user_id']))
        load[person['user_id']] += 1
        plan.append((ident, person['username']))
    return plan


def distribute(db, user, args, source_id, sink):
    from .agent_drafts import MAX_PROPOSALS
    from .agent_pilot import ask
    from .access import can_access_project
    from .task_panel import task_form_options
    from .work_mgmt_routes import team_capacity

    if not distribution_tool(user):
        return {'error': 'Team planning is unavailable for this role.'}
    ident, ids, names = args.get('project_id'), args.get('task_ids'), args.get('candidates')
    if type(ident) is not int or ident <= 0 or not can_access_project(db, user, ident):
        return ask(sink, 'Which project are these tasks in?')
    if (not isinstance(ids, list) or not 2 <= len(ids) <= MAX_PROPOSALS
            or any(type(i) is not int or i <= 0 for i in ids) or len(set(ids)) != len(ids)):
        return ask(sink, f'Which 2 to {MAX_PROPOSALS} distinct tasks should I distribute?')
    if (not isinstance(names, list) or not 2 <= len(names) <= MAX_ROWS
            or any(not isinstance(n, str) or not n.strip() or len(n) > 120 for n in names)):
        return ask(sink, 'Which team members should share these tasks?')
    context = task_form_options(db, user, ident)['project_context']
    if not context:
        return {'error': 'Choose an active project.'}
    selected = {}
    for name in names:
        matches = [p for p in context['members'] if name.strip().casefold() in
                   (p['username'].casefold(), p['display_name'].strip().casefold())]
        if len(matches) != 1 or matches[0]['id'] in selected:
            return ask(sink, 'Choose different project members by their exact usernames.')
        selected[matches[0]['id']] = matches[0]['username']
    board = [dict(r, username=selected[r['user_id']]) for r in team_capacity(user, db)['capacity']
             if r['user_id'] in selected]
    plan = _distribution(ids, board)
    if len(board) != len(selected) or not plan:
        return ask(sink, 'Choose at least two project members who are not marked overloaded on the Work hub.')
    # Keep incomplete batches out of the real turn, including the original proposal list.
    stage = {'proposals': list(sink.get('proposals', []))}
    before = len(stage['proposals'])
    for task_id, username in plan:
        result = draft_bulk(db, user, {'project_id': ident, 'task_ids': [task_id], 'assignee': username},
                            source_id, stage, individual=True)
        if 'question' in result:
            return ask(sink, result['question'], result.get('choices', []))
        if 'error' in result:
            return result
    if len(stage['proposals']) == before:
        return {'status': 'No assignee changes needed. Nothing drafted.'}
    sink['proposals'] = stage['proposals']
    sink.setdefault('bulk_task_ids', set()).update(ids)
    chat_sources.note(sink, 'project', ident)
    chat_sources.note(sink, 'scope', user.id, 'team_capacity')
    return {'status': 'Review the proposed assignees in Tickets. No tasks have changed.',
            'changes': [{'task_id': p['payload']['id'], 'assignee': p['payload']['assignee']}
                        for p in stage['proposals'][before:]],
            'basis': 'Current open task counts with overdue counts as a tie-breaker. Not a guarantee of availability.'}
