"""v0.17 work rules on the ticket path. Nothing here is called by a route directly: every change to stages, links,
workflows, templates, baselines, transitions and deleted work is a ticket item that a person approves, so the AI
can propose the same changes a person types and neither can skip a rule.

validate(db, item) raises ValueError in plain English and writes nothing; apply(db, item, actor) re-validates, then writes.
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from . import work_rules_core as core
from .db import (Config, FlexibleRecord, Project, Task, TicketRecordEvent, UniversalRecordRevision, User,
                 add_audit, now)
from .work_models import (ProjectBaseline, ProjectStage, TaskLink, TaskStructure, WorkDeletion, WorkTemplate,
                          WorkTransitionLog, WorkWorkflow)

PROJECT_COMMANDS = {'work_service','work_match','work_upgrade','work_accept','work_bulk','work_rule','work_weights'}
WORK_TYPES = PROJECT_COMMANDS | {'work_variation', 'work_handover', 'work_area', 'work_classify', 'work_stage', 'work_task_structure', 'work_link', 'work_unlink', 'work_workflow_publish',
              'work_workflow_retire', 'work_template_publish', 'work_apply_template', 'work_baseline',
              'work_transition', 'work_task_delete', 'work_task_restore', 'work_reschedule', 'work_import', 'work_client_schedule'}

WORK_FIELDS = {
    'work_service': {'project_id','task_id','stage','note','revision'},
    'work_match': {'project_id','task_id','reference','line','revision'},
    'work_upgrade': {'task_id','revision','version','step'},
    'work_accept': {'project_id','version','anchor','kind','references'},
    'work_bulk': {'project_id','records','room_id','trade_id'},
    'work_weights': {'project_id','revision','weights'},
    'work_rule': {'project_id','action','id','revision','title','days','automatic','tasks','milestones','drawings','decisions'},
    'work_variation': {'project_id', 'task_id', 'revision', 'delta_paise', 'cost_paise', 'base_paise', 'reference'},
    'work_handover': {'project_id', 'revision', 'documents'},
    'work_area': {'project_id', 'kind', 'name', 'zone', 'id', 'revision', 'archived'},
    'work_classify': {'project_id', 'source', 'source_id', 'revision', 'rooms', 'trade_id', 'whole_project'},
    'work_stage': {'project_id', 'name', 'client_visible', 'position'},
    'work_task_structure': {'task_id', 'stage_id', 'parent_task_id', 'client_visible', 'start_date'},
    'work_link': {'predecessor_id', 'successor_id', 'kind', 'link_type', 'lag_days'},
    'work_reschedule': {'project_id', 'moves', 'keep_gaps', 'reason'},
    'work_import': {'project_id', 'source', 'rows'},
    'work_client_schedule': {'project_id', 'shown'},
    'work_unlink': {'link_id'},
    'work_workflow_publish': {'key', 'name', 'applies_to', 'definition'},
    'work_workflow_retire': {'key'},
    'work_template_publish': {'key', 'name', 'definition'},
    'work_apply_template': {'template_key', 'template_version', 'project_id', 'start_date', 'owners'},
    'work_baseline': {'project_id', 'label'},
    'work_transition': {'expected_revision', 'workflow_key', 'target', 'target_id', 'transition', 'evidence'},
    'work_task_delete': {'task_id', 'reason'},
    'work_task_restore': {'task_id'},
}

RESTORE_DAYS_KEY = 'work_restore_days'
DEFAULT_RESTORE_DAYS = 30   # a proposed default: the owner decides the real window (see HELD_FOR_OWNER.md)


def restore_days(db):
    row = db.get(Config, RESTORE_DAYS_KEY)
    try:
        days = int(row.value) if row else DEFAULT_RESTORE_DAYS
    except (TypeError, ValueError):
        days = DEFAULT_RESTORE_DAYS
    return days if 1 <= days <= 3650 else DEFAULT_RESTORE_DAYS


def _roles():
    from .security import ROLES
    return ROLES


def _int(d, key):
    if type(d.get(key)) is not int or d[key] <= 0:
        raise ValueError(f'{key} must be a record number')
    return d[key]


def _text(d, key, low=1, high=200):
    v = d.get(key)
    if not isinstance(v, str) or not low <= len(v.strip()) <= high:
        raise ValueError(f'{key} is required ({low} to {high} characters)')
    return v.strip()


def _live_task(db, task_id):
    t = db.get(Task, task_id)
    if not t or t.deleted_at:
        raise ValueError(f'Task #{task_id} does not exist')
    return t


def _live_project(db, project_id):
    p = db.get(Project, project_id)
    if not p or p.deleted_at:
        raise ValueError(f'Project #{project_id} does not exist')
    return p


def active_links(db, task_ids=None):
    from sqlalchemy import or_
    q = select(TaskLink).where(TaskLink.retired_at.is_(None))
    if task_ids is not None:
        ids = list(task_ids)
        if not ids:
            return []
        q = q.where(or_(TaskLink.predecessor_id.in_(ids), TaskLink.successor_id.in_(ids)))
    rows = db.scalars(q).all()
    return [{'id': r.id, 'predecessor_id': r.predecessor_id, 'successor_id': r.successor_id, 'kind': r.kind,
             'link_type': r.link_type or core.LINK_TYPES[0], 'lag_days': r.lag_days or 0} for r in rows]


def _status_due_maps(db, ids):
    status, due = {}, {}
    for t in db.scalars(select(Task).where(Task.id.in_(list(ids)))).all():
        status[t.id] = 'deleted' if t.deleted_at else t.status
        due[t.id] = t.due_date or ''
    return status, due


def check_task_update(db, data):
    """Called by tickets.validate_item for update_task: closing is refused while a hard predecessor is open."""
    if not isinstance(data, dict) or type(data.get('id')) is not int:
        return
    new_status = data.get('status')
    links = active_links(db, {data['id']})
    if not links:
        return
    ids = {data['id']} | {l['predecessor_id'] for l in links} | {l['successor_id'] for l in links}
    status, due = _status_due_maps(db, ids)
    if new_status in core.CLOSED_TASK_STATUSES:
        titles = {t.id: t.title for t in db.scalars(select(Task).where(Task.id.in_(list(ids))))}
        core.check_can_close(data['id'], links, status, titles)
    if 'due_date' in data and data.get('due_date'):
        s = db.get(TaskStructure, data['id'])
        if s and s.start_date and s.start_date > data['due_date']:
            raise ValueError('The due date cannot be before the start date')


def workflow_definition(db, key, target_kind=None):
    row = db.scalar(select(WorkWorkflow).where(WorkWorkflow.key == key, WorkWorkflow.status == 'live')
                    .order_by(WorkWorkflow.version.desc()))
    if not row:
        raise ValueError(f'No live workflow called {key}')
    return row


# ------------------------------------------------------------------ validate

def validate(db, item):
    kind, d = item.item_type, item.after_data
    if kind not in WORK_TYPES:
        raise ValueError('Unsupported item type')
    if not isinstance(d, dict) or set(d) - WORK_FIELDS[kind]:
        raise ValueError('Unrecognized ticket data')
    db.info['work_item'] = item
    try:
        if kind in PROJECT_COMMANDS | {'work_classify', 'work_area', 'work_variation', 'work_handover', 'work_apply_template'}:
            from .roles import APPROVER_ROLES
            role, uid = _actor_role(db, d)
            if role not in APPROVER_ROLES or not db.get(User, uid).active:
                raise ValueError('An active project manager or owner must propose this change.')
        return globals()['_validate_' + kind[5:]](db, d)
    finally:
        db.info.pop('work_item', None)


def _validate_stage(db, d):
    _live_project(db, _int(d, 'project_id'))
    _text(d, 'name')
    if 'client_visible' in d and not isinstance(d['client_visible'], bool):
        raise ValueError('client_visible must be true or false')
    if 'position' in d and (type(d['position']) is not int or not 0 <= d['position'] <= 1000):
        raise ValueError('position must be a whole number')
    existing = db.scalar(select(ProjectStage).where(ProjectStage.project_id == d['project_id'],
                                                    func.lower(ProjectStage.name) == d['name'].strip().lower(),
                                                    ProjectStage.deleted_at.is_(None)))
    if existing:
        raise ValueError('This project already has a milestone with that name')


def _validate_task_structure(db, d):
    task = _live_task(db, _int(d, 'task_id'))
    if d.get('stage_id') is not None:
        stage = db.get(ProjectStage, d['stage_id']) if type(d['stage_id']) is int else None
        if not stage or stage.deleted_at or stage.project_id != task.project_id:
            raise ValueError('That stage does not belong to the task\'s project')
    parent = d.get('parent_task_id')
    if parent is not None:
        if type(parent) is not int or parent == task.id:
            raise ValueError('A task cannot be its own parent')
        p = _live_task(db, parent)
        if p.project_id != task.project_id:
            raise ValueError('A subtask must be in the same project as its parent')
        node, seen = parent, {task.id}
        while node is not None:
            if node in seen:
                raise ValueError('Subtasks cannot be their own ancestors')
            seen.add(node)
            s = db.get(TaskStructure, node)
            node = s.parent_task_id if s else None
    if d.get('start_date'):
        start = d['start_date']
        core._date(start, 'Start date')
        if task.due_date and start > task.due_date:
            raise ValueError('The start date cannot be after the due date')
        links = active_links(db, {task.id})
        ids = {task.id} | {l['predecessor_id'] for l in links}
        status, due = _status_due_maps(db, ids)
        from .schedule_rules import calendar
        core.check_can_start(task.id, start, links, due, status, calendar(db).add)
    if 'client_visible' in d and not isinstance(d['client_visible'], bool):
        raise ValueError('client_visible must be true or false')


def _validate_link(db, d):
    a, b = _int(d, 'predecessor_id'), _int(d, 'successor_id')
    ta, tb = _live_task(db, a), _live_task(db, b)
    core.validate_new_link(active_links(db), a, b, d.get('kind'))
    core.check_link_terms(d.get('link_type', core.LINK_TYPES[0]), d.get('lag_days', 0))
    if d.get('kind') == 'hard' and ta.project_id != tb.project_id:
        raise ValueError('A hard link must join two tasks in the same project')


def _validate_unlink(db, d):
    link = db.get(TaskLink, _int(d, 'link_id'))
    if not link or link.retired_at:
        raise ValueError('That link does not exist or was already removed')


def _validate_workflow_publish(db, d):
    key = core._key(d.get('key'), 'Workflow key')
    _text(d, 'name')
    at = d.get('applies_to')
    if at == {'target': 'task'}:
        pass
    elif isinstance(at, dict) and set(at) == {'target', 'type', 'status_field'} and at['target'] == 'record' \
            and isinstance(at['type'], str) and isinstance(at['status_field'], str):
        from .db import RecordType
        if not db.get(RecordType, at['type']):
            raise ValueError('That record type does not exist')
    else:
        raise ValueError('A workflow applies to tasks, or to one record type and its status field')
    core.validate_workflow_definition(d.get('definition'), _roles())
    return key


def _validate_workflow_retire(db, d):
    workflow_definition(db, core._key(d.get('key'), 'Workflow key'))


def template_flows(db, definition):
    flows = {}
    for task in definition['tasks']:
        if 'workflow_key' not in task:
            continue
        key = task['workflow_key']
        if key not in flows:
            flows[key] = workflow_definition(db, key)
        wf = flows[key]
        if wf.applies_to.get('target') != 'task' or wf.version != task['workflow_version']:
            raise ValueError('A task automation changed. Review the project template before applying it.')
    return flows


def _validate_template_publish(db, d):
    core._key(d.get('key'), 'Template key')
    _text(d, 'name')
    core.validate_template_definition(d.get('definition'))
    template_flows(db, d['definition'])


def _project_owner(db, pid, uid):
    from .access import can_access_project
    from .roles import WORK_ROLES
    user = db.get(User, uid) if type(uid) is int and uid > 0 else None
    if not user or not user.active or user.role not in WORK_ROLES or not can_access_project(db, user, pid):
        raise ValueError('Choose an active person with access to this project.')
    return user.display_name or user.username


def new_project_milestones(raw):
    """The milestones typed on the New project form: names in the order they happen, each once."""
    if not isinstance(raw, list) or len(raw) > 30:
        raise ValueError('Add up to 30 milestones to a new project.')
    names = []
    for name in raw:
        name = name.strip() if isinstance(name, str) else ''
        if not 2 <= len(name) <= 200:
            raise ValueError('Give each milestone a name of 2 to 200 characters.')
        if name.casefold() in {n.casefold() for n in names}:
            raise ValueError(f'The milestone "{name}" is listed twice.')
        names.append(name)
    return names


def apply_new_project_milestones(db, project_id, raw):
    rows = db.scalars(select(ProjectStage).where(ProjectStage.project_id == project_id)).all()   # the template's come first
    have = {row.name.casefold() for row in rows}
    place = max((row.position for row in rows), default=0)
    for name in new_project_milestones(raw):
        if name.casefold() not in have:
            place += 1
            db.add(ProjectStage(project_id=project_id, name=name, position=place, client_visible=False))
    db.flush()


def new_project_plan(db, item):
    from .roles import APPROVER_ROLES
    from .db import ApprovalTicket
    ticket = db.get(ApprovalTicket, item.ticket_id)
    proposer = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
    if not proposer or not proposer.active or proposer.role not in APPROVER_ROLES:
        raise ValueError('An active project manager or owner must propose this plan.')
    plan = item.after_data['project_plan']
    if not isinstance(plan, dict) or set(plan) - {'template_key', 'template_version', 'owners'}:
        raise ValueError('Choose a published project template.')
    _int(plan, 'template_version')
    _template_plan(db, {**plan, 'start_date': item.after_data.get('start_date')})


def project_plan_review(db, data, *, saved):
    plan = data['project_plan']
    try:
        if not isinstance(plan, dict):
            raise ValueError('Choose a published project template.')
        if saved:
            # A retired version still describes the project that was approved.
            tpl = db.scalar(select(WorkTemplate).where(WorkTemplate.key == plan['template_key'],
                                                       WorkTemplate.version == plan['template_version']))
            if not tpl:
                return 'The original template is unavailable.'
            rows = core.expand_template(tpl.definition, data['start_date'])
        else:
            tpl, rows = _template_plan(db, {**plan, 'start_date': data.get('start_date')})
    except ValueError as exc:
        return f'Plan needs review. {exc}'
    owners = plan.get('owners', {})
    names = {t['key']: t['title'] for t in rows}
    stages = {s['key']: s for s in tpl.definition['stages']}
    steps = {t['key']: t for t in tpl.definition['tasks']}
    people = {u.id: u.display_name or u.username for u in db.scalars(
        select(User).where(User.id.in_(set(owners.values()))))} if owners else {}
    counts = [f"{len(group)} {word}{'s' if len(group) != 1 else ''}" for group, word in
              ((stages, 'stage'), (rows, 'task'))]
    parts = [f"{tpl.name} v{tpl.version}", *counts]
    if data.get('end_date') and max(t['due_date'] for t in rows) > data['end_date']:
        parts.append('The plan finishes after the target completion date.')
    for task in rows:
        step = steps[task['key']]
        stage = stages[task['stage']]
        uid = owners.get(task['key'])
        owner = people.get(uid, 'Former team member') if uid else 'Unassigned'
        details = [f"{task['start_date']} – {task['due_date']}", owner]
        if stage.get('client_visible'):
            details.append('Stage visible to client')
        if task['client_visible']:
            details.append('Task visible to client')
        if 'workflow_key' in step:
            details.append(f"Workflow {step['workflow_key']} v{step['workflow_version']}")
        if 'followup' in step:
            details.append(f"Follow-up {step['followup']['title']} after {step['followup']['days']} days")
        parts.append(f"{stage['name']} / {task['title']} ({', '.join(details)})")
    for link in tpl.definition.get('links', []):
        rule = 'must follow' if link['kind'] == 'hard' else 'should follow'
        parts.append(f"{names[link['succ']]} {rule} {names[link['pred']]}")
    return ' · '.join(parts)


def apply_new_project_plan(db, item, project_id, actor):
    data = item.after_data
    command = {**data['project_plan'], 'start_date': data['start_date'], 'project_id': project_id}
    _validate_apply_template(db, command)
    _apply_apply_template(db, command, actor, item)


def _template_plan(db, d):
    core._key(d.get('template_key'), 'Template key')
    row = db.scalar(select(WorkTemplate).where(WorkTemplate.key == d['template_key'], WorkTemplate.status == 'live')
                    .order_by(WorkTemplate.version.desc()))
    if not row:
        raise ValueError('No live template with that key')
    if d.get('template_version', row.version) != row.version:
        raise ValueError('The project automation changed. Refresh and preview it again.')
    owners = d.get('owners', {})
    if not isinstance(owners, dict) or set(owners) - {t['key'] for t in row.definition['tasks']}:
        raise ValueError('Choose owners for tasks in this template only.')
    for uid in owners.values():
        _project_owner(db, d.get('project_id'), uid)
    template_flows(db, row.definition)
    try:
        return row, core.expand_template(row.definition, d.get('start_date'))
    except OverflowError as exc:
        raise ValueError('Choose an earlier project start date.') from exc


def _validate_apply_template(db, d):
    _live_project(db, _int(d, 'project_id'))
    _template_plan(db, d)
    if db.scalar(select(func.count()).select_from(TaskStructure).join(Task, Task.id == TaskStructure.task_id)
                 .where(Task.project_id == d['project_id'], TaskStructure.template_key == d['template_key'],
                        Task.deleted_at.is_(None))):
        raise ValueError('This template was already applied to this project')


def _validate_baseline(db, d):
    _live_project(db, _int(d, 'project_id'))
    if 'label' in d:
        _text(d, 'label', 1, 120)


def _validate_transition(db, d):
    target, tid = d.get('target'), _int(d, 'target_id')
    task = db.scalar(select(Task).where(Task.id == tid).with_for_update()
                     .execution_options(populate_existing=True)) if target == 'task' else None
    if task and task.workflow_id:
        if type(d.get('expected_revision')) is not int or task.revision_no != d['expected_revision']:
            raise ValueError('This task changed. Reopen it and review the current step.')
        wf = db.get(WorkWorkflow, task.workflow_id)
        if wf.key != d.get('workflow_key'):
            raise ValueError('Use the automation assigned to this task.')
    else:
        wf = workflow_definition(db, d.get('workflow_key'))
    if target != wf.applies_to.get('target'):
        raise ValueError('This workflow is for a different kind of item')
    current, _ = _current_status(db, wf, tid)
    role, actor_id = _actor_role(db, d)
    from .main import check_proposal_access
    check_proposal_access(db, db.get(User, actor_id), 'work_transition', d)
    evidence = d.get('evidence') or {}
    if not isinstance(evidence, dict):
        raise ValueError('Evidence must be a set of named facts')
    previous = [r.actor_id for r in db.scalars(
        select(WorkTransitionLog).where(WorkTransitionLog.workflow_key == wf.key, WorkTransitionLog.target == target,
                                        WorkTransitionLog.target_id == tid).order_by(WorkTransitionLog.id.desc()).limit(1))]
    to = core.check_transition(wf.definition, current, d.get('transition'), role, evidence, actor_id, previous)
    if task and task.workflow_id:
        from .db import Document
        requirements = next(a for a in wf.definition['transitions'] if a['from'] == current and a['name'] == d['transition']).get('requires', [])
        if 'photo' in requirements:
            doc_id = evidence.get('photo_document_id')
            doc = db.get(Document, doc_id) if type(doc_id) is int else None
            if not doc or doc.project_id != task.project_id or not doc.name.lower().endswith(('.jpg', '.jpeg', '.png', '.webp')):
                raise ValueError('Choose a photo from this project.')
        for key in ('measurement', 'comment', 'signoff_by'):
            if key in evidence and (not isinstance(evidence[key], str) or not evidence[key].strip()):
                raise ValueError('Enter the required proof as text.')
    closing = core.status_class(wf.definition, to) == 'closed'
    if target == 'task' and (closing or task.workflow_id):
        if closing and task.workflow_id:
            from .task_panel import require_completed_work
            require_completed_work(db, task)
        links = active_links(db, {tid})
        ids = {tid} | {l['predecessor_id'] for l in links}
        status, _ = _status_due_maps(db, ids)
        if task.workflow_id:
            for link in links:
                before = status.get(link['predecessor_id'], 'open')
                begun = before not in core.NOT_WAITING and not core.still_holds(link, before)      # a link from its start is met
                if link['kind'] == 'hard' and link['successor_id'] == tid and before not in core.SUCCESSFUL_TASK_STATUSES and not begun:
                    raise ValueError('Complete the required predecessor first. Cancelled work cannot release this step.')
        core.check_can_close(tid, links, status)
    return wf, current, to


def _actor_role(db, d):
    """The person making a status change is the one who proposed it (a site engineer proposes "fixed"; an owner approves
    the ticket). Their role decides which transitions are open to them."""
    from .db import ApprovalTicket
    item = db.info.get('work_item')
    ticket = db.get(ApprovalTicket, item.ticket_id) if item is not None and item.ticket_id else None
    user = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
    if not user:
        raise ValueError('The person making this change is not known')
    return user.role, user.id


def _current_status(db, wf, tid):
    if wf.applies_to['target'] == 'task':
        t = _live_task(db, tid)
        return t.workflow_step or t.status, t
    rec = db.get(FlexibleRecord, tid)
    if not rec or rec.deleted_at or rec.record_type != wf.applies_to['type']:
        raise ValueError('That record does not exist')
    start = next(s['key'] for s in wf.definition['statuses'] if s.get('start'))
    return (rec.data or {}).get(wf.applies_to['status_field']) or start, rec


def _validate_task_delete(db, d):
    t = _live_task(db, _int(d, 'task_id'))
    if t.project_id is not None:
        from .period_rules import check_project_may_change
        check_project_may_change(db, t.project_id)   # v0.20: a legal hold freezes deletion
    _text(d, 'reason', 3, 500)
    return t


def _validate_task_restore(db, d):
    tid = _int(d, 'task_id')
    row = db.scalar(select(WorkDeletion).where(WorkDeletion.task_id == tid, WorkDeletion.restored_at.is_(None))
                    .order_by(WorkDeletion.id.desc()))
    if not row:
        raise ValueError('That task is not in the recycle list')
    if not core.within_restore_window(_aware(row.restore_until), _aware(now())):
        raise ValueError('The restore window for this task has passed')


def _aware(v):
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


# ------------------------------------------------------------------ apply

def apply(db, item, actor):
    validate(db, item)
    d, kind = item.after_data, item.item_type
    db.info['work_item'] = item
    try:
        entity, entity_id = globals()['_apply_' + kind[5:]](db, d, actor, item)
    finally:
        db.info.pop('work_item', None)
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type=entity, entity_id=entity_id,
                             operation='update' if kind in ('work_upgrade','work_bulk','work_reschedule','work_client_schedule','work_transition', 'work_task_structure', 'work_task_restore',
                                                            'work_unlink', 'work_workflow_retire') or
                             (kind in ('work_area', 'work_classify') and d.get('revision')) else 'create'))
    add_audit(db, 'ticket_commit', entity, entity_id, f'Ticket #{item.ticket_id}, item #{item.id}: {kind}', actor=actor)
    db.flush()
    return {'type': entity, 'id': entity_id, 'item_id': item.id}


def _apply_stage(db, d, actor, item):
    pos = d.get('position')
    if pos is None:
        pos = (db.scalar(select(func.max(ProjectStage.position)).where(ProjectStage.project_id == d['project_id'])) or 0) + 1
    row = ProjectStage(project_id=d['project_id'], name=d['name'].strip(), position=pos,
                       client_visible=bool(d.get('client_visible', False)))
    db.add(row)
    db.flush()
    return 'project_stage', row.id


def _apply_task_structure(db, d, actor, item):
    row = db.get(TaskStructure, d['task_id']) or TaskStructure(task_id=d['task_id'])
    for k in ('stage_id', 'parent_task_id', 'client_visible', 'start_date'):
        if k in d:
            setattr(row, k, d[k] if d[k] is not None or k in ('stage_id', 'parent_task_id') else '')
    if 'start_date' in d:
        task = db.get(Task, d['task_id'])
        if task is not None:
            task.start_date = d['start_date'] or None   # one start date: the task panel and calendar read this one
    db.add(row)
    db.flush()
    return 'task', d['task_id']


def _apply_link(db, d, actor, item):
    row = TaskLink(predecessor_id=d['predecessor_id'], successor_id=d['successor_id'], kind=d['kind'], created_by=actor,
                   link_type=d.get('link_type', core.LINK_TYPES[0]), lag_days=d.get('lag_days', 0))
    db.add(row)
    db.flush()
    return 'task_link', row.id


def _apply_unlink(db, d, actor, item):
    row = db.get(TaskLink, d['link_id'])
    row.retired_at, row.retired_by = now(), actor
    return 'task_link', row.id


def _apply_workflow_publish(db, d, actor, item):
    last = db.scalar(select(func.max(WorkWorkflow.version)).where(WorkWorkflow.key == d['key'])) or 0
    for old in db.scalars(select(WorkWorkflow).where(WorkWorkflow.key == d['key'], WorkWorkflow.status == 'live')):
        old.status, old.retired_at = 'retired', now()
    row = WorkWorkflow(key=d['key'], version=last + 1, name=d['name'].strip(), applies_to=d['applies_to'],
                       definition=d['definition'], created_by=actor)
    db.add(row)
    db.flush()
    return 'work_workflow', row.id


def _apply_workflow_retire(db, d, actor, item):
    row = workflow_definition(db, d['key'])
    row.status, row.retired_at = 'retired', now()
    return 'work_workflow', row.id


def _apply_template_publish(db, d, actor, item):
    last = db.scalar(select(func.max(WorkTemplate.version)).where(WorkTemplate.key == d['key'])) or 0
    for old in db.scalars(select(WorkTemplate).where(WorkTemplate.key == d['key'], WorkTemplate.status == 'live')):
        old.status, old.retired_at = 'retired', now()
    row = WorkTemplate(key=d['key'], version=last + 1, name=d['name'].strip(), definition=d['definition'], created_by=actor)
    db.add(row)
    db.flush()
    return 'work_template', row.id


def _apply_apply_template(db, d, actor, item):
    tpl = db.scalar(select(WorkTemplate).where(WorkTemplate.key == d['template_key'], WorkTemplate.status == 'live')
                    .order_by(WorkTemplate.version.desc()))
    if not tpl or d.get('template_version', tpl.version) != tpl.version:
        raise ValueError('The project automation changed. Refresh and preview it again.')
    plan = core.expand_template(tpl.definition, d['start_date'])
    flows = template_flows(db, tpl.definition)
    bindings = {step['key']: flows[step['workflow_key']] for step in tpl.definition['tasks'] if 'workflow_key' in step}
    stage_rows = {}
    for pos, s in enumerate(tpl.definition['stages']):
        row = ProjectStage(project_id=d['project_id'], name=s['name'].strip(), position=pos,
                           client_visible=bool(s.get('client_visible', False)), template_key=tpl.key)
        db.add(row)
        db.flush()
        stage_rows[s['key']] = row.id
    task_ids = {}
    rules = {step['key']: step['followup'] for step in tpl.definition['tasks'] if 'followup' in step}
    for p in plan:
        t = Task(project_id=d['project_id'], title=p['title'], due_date=p['due_date'], start_date=p['start_date'] or None)
        if p['key'] in d.get('owners', {}):
            t.assignee = _project_owner(db, t.project_id, d['owners'][p['key']])
        db.add(t)
        db.flush()
        if p['key'] in rules:
            from .project_delivery import save_version
            save_version(db, item, dict(project_id=t.project_id, kind='followup', anchor=t.id,
                                        version=1, snapshot=rules[p['key']]))
        if p['key'] in bindings:
            wf = bindings[p['key']]
            t.workflow_id = wf.id
            t.workflow_step = next(s['key'] for s in wf.definition['statuses'] if s.get('start'))
        task_ids[p['key']] = t.id
        db.add(TaskStructure(task_id=t.id, stage_id=stage_rows[p['stage']],
                             parent_task_id=task_ids.get(p['parent']) if p['parent'] else None,
                             client_visible=p['client_visible'], start_date=p['start_date'],
                             template_key=tpl.key, template_task_key=p['key']))
    for link in tpl.definition.get('links', []):
        db.add(TaskLink(predecessor_id=task_ids[link['pred']], successor_id=task_ids[link['succ']],
                        kind=link['kind'], created_by=actor, link_type=link.get('link_type', core.LINK_TYPES[0]),
                        lag_days=link.get('lag_days', 0)))
    db.flush()
    return 'project', d['project_id']


def _apply_baseline(db, d, actor, item):
    rows = db.execute(select(Task, TaskStructure).outerjoin(TaskStructure, TaskStructure.task_id == Task.id)
                      .where(Task.project_id == d['project_id'], Task.deleted_at.is_(None))).all()
    data = {str(t.id): {'title': t.title, 'due_date': t.due_date, 'start_date': t.start_date or (s.start_date if s else ''),
                        'minutes': t.estimated_minutes or 0} for t, s in rows}
    from .budget_models import WorkBudget   # v0.21: the baseline also freezes the budgets, so later changes show as variance
    data['_budgets'] = {f'{b.scope}:{b.ref_id}': b.amount_paise for b in db.scalars(
        select(WorkBudget).where(WorkBudget.project_id == d['project_id'], WorkBudget.retired_at.is_(None)))}
    row = ProjectBaseline(project_id=d['project_id'], label=(d.get('label') or '').strip(), data=data, frozen_by=actor)
    db.add(row)
    db.flush()
    return 'project_baseline', row.id


def _first_close(db, task, item):
    """Frozen plan and receipt share a transaction with the approved transition."""
    from .project_delivery import save_version
    from .task_panel import _firm_today
    from .work_models import ProjectDeliveryVersion as V
    records = {v.kind: v.snapshot for v in db.scalars(select(V).where(
        V.project_id == task.project_id, V.anchor == task.id, V.kind.in_(['followup', 'spawned'])))}
    if 'followup' not in records or 'spawned' in records:
        return
    rule = records['followup']
    due = _firm_today() + dt.timedelta(days=rule['days'])
    child = Task(project_id=task.project_id, title=rule['title'].strip(), due_date=due.isoformat())
    db.add(child)
    db.flush()
    save_version(db, item, dict(project_id=task.project_id, kind='spawned', anchor=task.id,
                                version=1, snapshot={'task_id': child.id}))
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type='task',
                             entity_id=child.id, operation='create'))


def _apply_transition(db, d, actor, item):
    wf, current, to = _validate_transition(db, d)
    tid = d['target_id']
    if wf.applies_to['target'] == 'task':
        t = db.get(Task, tid)
        closed = core.status_class(wf.definition, to) == 'closed'
        if t.workflow_id:
            t.workflow_step = to
            t.status = 'done' if closed else 'in_progress'
            t.completed_at = now() if closed else None
            if closed:
                from .time_rules import stop_timers_on
                stop_timers_on(db, t, item, actor)
            t.updated_at = now()
            t.revision_no += 1
            t.progress = 100 if closed else 0
            if closed:
                _first_close(db, t, item)
                from .project_rules import on_completion
                on_completion(db,t,item)
        else:
            t.status = to
            if closed:
                t.progress = 100
    else:
        rec = db.get(FlexibleRecord, tid)
        before = dict(rec.data or {})
        after = {**before, wf.applies_to['status_field']: to}
        version = (db.scalar(select(func.max(UniversalRecordRevision.version)).where(UniversalRecordRevision.record_id == tid)) or 0) + 1
        rec.data = after
        db.add(UniversalRecordRevision(record_id=tid, version=version, before_data=before, after_data=after,
                                       ticket_id=item.ticket_id, actor=actor))
    role, actor_id = _actor_role(db, d)
    who = db.get(User, actor_id).username
    db.add(WorkTransitionLog(workflow_key=wf.key, workflow_version=wf.version, target=wf.applies_to['target'], target_id=tid,
                             transition=d['transition'], from_status=current, to_status=to, actor=who, actor_id=actor_id,
                             evidence=d.get('evidence') or {}, ticket_id=item.ticket_id))
    return wf.applies_to['target'], tid


def _validate_reschedule(db, d):
    from .schedule_rules import validate_reschedule
    validate_reschedule(db, d)


def _apply_reschedule(db, d, actor, item):
    from .schedule_rules import apply_reschedule
    return apply_reschedule(db, d, item)


def _validate_import(db, d):
    from .schedule_import import validate_import
    validate_import(db, d)


def _apply_import(db, d, actor, item):
    from .schedule_import import apply_import
    return apply_import(db, d, actor, item)


def _validate_client_schedule(db, d):
    _live_project(db, _int(d, 'project_id'))
    if type(d.get('shown')) is not bool:
        raise ValueError('Choose whether the client sees the schedule.')


def _apply_client_schedule(db, d, actor, item):
    from .work_models import ProjectScheduleSetting
    row = db.get(ProjectScheduleSetting, d['project_id'])
    if row is None:
        row = ProjectScheduleSetting(project_id=d['project_id'])
        db.add(row)
    row.client_schedule, row.updated_by, row.updated_at = d['shown'], actor, now()
    return 'project', d['project_id']


def _children_map(db, project_id):
    cond = Task.project_id.is_(None) if project_id is None else (Task.project_id == project_id)
    rows = db.execute(select(TaskStructure.task_id, TaskStructure.parent_task_id).join(Task, Task.id == TaskStructure.task_id)
                      .where(cond, TaskStructure.parent_task_id.is_not(None))).all()
    out = {}
    for child, parent in rows:
        out.setdefault(parent, []).append(child)
    return out


def _apply_task_delete(db, d, actor, item):
    task = db.get(Task, d['task_id'])
    until = now() + dt.timedelta(days=restore_days(db))
    for tid in core.delete_set(task.id, _children_map(db, task.project_id)):
        t = db.get(Task, tid)
        if t and not t.deleted_at:
            t.deleted_at = now()
            db.add(WorkDeletion(task_id=tid, deleted_by=actor, restore_until=until, reason=d['reason'].strip()))
    return 'task', task.id


def _apply_task_restore(db, d, actor, item):
    task = db.get(Task, d['task_id'])
    parents = {s.task_id: s.parent_task_id for s in db.scalars(select(TaskStructure).where(TaskStructure.parent_task_id.is_not(None)))}
    deleted = {t for t in db.scalars(select(Task.id).where(Task.deleted_at.is_not(None)))}
    for tid in core.restore_set(task.id, parents, deleted):
        t = db.get(Task, tid)
        t.deleted_at = None
        for row in db.scalars(select(WorkDeletion).where(WorkDeletion.task_id == tid, WorkDeletion.restored_at.is_(None))):
            row.restored_at, row.restored_by = now(), actor
    return 'task', task.id


def _validate_area(db, d):
    from .project_delivery import validate_area
    return validate_area(db, d)


def _apply_area(db, d, actor, item):
    from .project_delivery import ProjectArea, persist
    return 'project_area', persist(db, ProjectArea, _validate_area(db, d))


def _validate_classify(db, d):
    from .project_delivery import validate_classify
    return validate_classify(db, d)


def _apply_classify(db, d, actor, item):
    from .project_delivery import ProjectClassification, persist
    return 'project_classification', persist(db, ProjectClassification, _validate_classify(db, d))


def _validate_variation(db, d):
    from .project_delivery import variation
    return variation(db, d)


def _apply_variation(db, d, actor, item):
    from .project_delivery import save_version
    return save_version(db, item, _validate_variation(db, d))


def _validate_handover(db, d):
    from .project_delivery import manifest
    return manifest(db, d)


def _apply_handover(db, d, actor, item):
    from .project_delivery import save_version
    return save_version(db, item, _validate_handover(db, d))


def _validate_bulk(db,d):
    from .project_rules import bulk
    return bulk(db,d)


def _apply_bulk(db,d,actor,item):
    from .project_rules import apply_bulk
    return apply_bulk(db,d,item)


def _validate_weights(db,d):
    from .project_rules import weights
    return weights(db,d)


def _apply_weights(db,d,actor,item):
    from .project_delivery import save_version
    return save_version(db,item,_validate_weights(db,d))


def _validate_rule(db,d):
    from .project_rules import rule
    return rule(db,d)


def _apply_rule(db,d,actor,item):
    from .project_rules import rule
    return rule(db,d,item)


def _validate_accept(db,d):
    from .project_rules import acceptance
    return acceptance(db,d)


def _apply_accept(db,d,actor,item):
    from .project_delivery import save_version
    return save_version(db,item,_validate_accept(db,d))


def _validate_upgrade(db,d):
    task=db.scalar(select(Task).where(Task.id==_int(d,'task_id')).with_for_update().execution_options(populate_existing=True))
    if not task or task.deleted_at or not task.workflow_id or task.revision_no!=_int(d,'revision') or task.workflow_step!=d.get('step'):
        raise ValueError('The task changed. Review its step again.')
    previous=db.get(WorkWorkflow,task.workflow_id)
    latest=workflow_definition(db,previous.key)
    if (latest.version!=_int(d,'version') or latest.version<=previous.version or latest.applies_to!={'target':'task'}
            or task.status in core.CLOSED_TASK_STATUSES or not any(s['key']==task.workflow_step and s['class']=='open'
            for s in latest.definition['statuses'])):
        raise ValueError('Only an unchanged open step can move to the latest task workflow.')
    return task,latest


def _apply_upgrade(db,d,actor,item):
    task,wf=_validate_upgrade(db,d)
    task.workflow_id=wf.id
    task.revision_no+=1
    task.updated_at=now()
    return 'task',task.id


def _validate_match(db,d):
    from .project_rules import match_order
    return match_order(db,d)


def _apply_match(db,d,actor,item):
    from .project_delivery import save_version
    return save_version(db,item,_validate_match(db,d))


def _validate_service(db,d):
    from .project_rules import service
    return service(db,d)


def _apply_service(db,d,actor,item):
    from .project_delivery import save_version
    return save_version(db,item,_validate_service(db,d))
