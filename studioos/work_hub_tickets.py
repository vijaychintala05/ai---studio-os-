"""Work Hub proposals. Preview uses transient objects; only ticket commit attaches them."""
import math

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from .roles import WORK_ROLES

TYPE = 'work_hub_change'
TOOL = 'propose_work_hub_change'
IDENTITY = {'register', 'operation', 'project_id', 'record_id'}
# Financial rates and external file links stay on their governed screens.
FIELDS = IDENTITY | {
    'title', 'phase', 'start_date', 'target_date', 'status', 'progress_pct', 'depends_on_id',
    'drawing_no', 'discipline', 'revision', 'send_for_revision', 'revision_assignee_id',
    'document_id', 'notes', 'rfi_no', 'kind', 'due_date', 'response',
    'item_code', 'description', 'unit', 'planned_qty', 'completed_qty',
}


def registers():
    from . import work_mgmt_routes as w
    return {
        'milestones': (w.ProjectMilestone, w.MilestoneIn, w.MilestonePatch, w.build_milestone, w.patch_milestone, 'milestone'),
        'drawings': (w.DrawingRevision, w.DrawingIn, w.DrawingPatch, w.build_drawing, w.patch_drawing, 'drawing'),
        'rfis': (w.ProjectRfi, w.RfiIn, w.RfiPatch, w.build_rfi, w.patch_rfi, 'rfi'),
        'boq': (w.BoqItem, w.BoqIn, w.BoqPatch, w.build_boq, w.patch_boq, 'boq_item'),
    }


def tool(user):
    if not user or not user.active or user.role not in WORK_ROLES:
        return None
    props = {}
    for _, create, patch, *_ in registers().values():
        for form in (create, patch):
            for key, spec in form.model_json_schema()['properties'].items():
                if key in FIELDS and key not in props:
                    props[key] = {'type': spec.get('type') or spec['anyOf'][0]['type']}
    props.update(register={'type': 'string', 'enum': list(registers())},
                 operation={'type': 'string', 'enum': ['create', 'update']}, record_id={'type': 'integer'})
    return {'name': TOOL, 'description': (
        'Draft one Work Hub change for human approval. For updates use the exact record_id from project_work_register. '
        'Ask when multiple records match. Supply only requested changes. Create: milestone needs title; drawing needs '
        'drawing_no and title; RFI needs rfi_no and title; BOQ needs item_code, description and planned_qty. '
        'Use YYYY-MM-DD. Do not invent document IDs, evidence or assignees. Rates and external links stay in Work Hub.'),
        'parameters': {'type': 'object', 'properties': props, 'additionalProperties': False,
                       'required': ['register', 'operation', 'project_id']}}


def _prepare(db, user, data, *, lock=False):
    from . import work_mgmt_routes as w
    if not user or not user.active or user.role not in WORK_ROLES:
        raise ValueError('Work Hub access is required.')
    if not isinstance(data, dict) or set(data) - FIELDS:
        raise ValueError('Use only supported Work Hub fields. Set rates and external links on the screen.')
    key, op, pid = data.get('register'), data.get('operation'), data.get('project_id')
    if not isinstance(key, str) or key not in registers() or op not in ('create', 'update'):
        raise ValueError('Choose a register and whether to create or update.')
    if type(pid) is not int or pid < 1:
        raise ValueError('Choose one project first.')
    model, create, patch, build, change, entity = registers()[key]
    values = {k: v for k, v in data.items() if k not in IDENTITY and v is not None}
    form = create if op == 'create' else patch
    if any(isinstance(v, float) and not math.isfinite(v) for v in values.values()):
        raise ValueError('Enter finite quantities.')
    if key == 'drawings' and values.get('status') == 'revision_requested' and not values.get('send_for_revision'):
        raise ValueError('Select Send for revision and provide a drawing and an assignee.')
    if not values or set(values) - set(form.model_fields):
        raise ValueError('Choose fields from the matching Work Hub form.')
    if any(isinstance(v, str) and not v.strip() for k, v in values.items()
           if k in ('title', 'drawing_no', 'rfi_no', 'description', 'item_code')):
        raise ValueError('Enter a non-empty name or reference.')
    before = {k: data[k] for k in IDENTITY if k in data}
    try:
        w._require_project(db, user, pid)
        if op == 'create':
            if 'record_id' in data:
                raise ValueError('Do not supply a record ID for a new entry.')
            candidate = build(db, user, create.model_validate(dict(values, project_id=pid), strict=True))
            return before, candidate, None, entity
        ident = data.get('record_id')
        if type(ident) is not int or ident < 1:
            raise ValueError('Select the exact Work Hub row to change.')
        query = select(model).where(model.id == ident, model.project_id == pid)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        current = db.scalar(query)
        if current is None:
            raise ValueError('This row is unavailable in the selected project.')
        if key == 'drawings' and current.file_link and ('document_id' in values or values.get('send_for_revision')):
            raise ValueError('Review the external drawing link on the Work Hub screen before changing evidence.')
        original = {col.key: getattr(current, col.key) for col in model.__table__.columns}
        before.update({k: original[k] for k in patch.model_fields if k in FIELDS})
        candidate = change(db, user, model(**original), patch.model_validate(values, strict=True))
        if key == 'drawings' and candidate.send_for_revision and candidate.document_id is not None:
            w._check_revision_file(db, user, pid, candidate.document_id, None)
        if not any(getattr(candidate, k) != original[k] for k in patch.model_fields):
            raise ValueError('The selected row already has those values.')
        return before, candidate, current, entity
    except HTTPException as exc:
        raise ValueError(str(exc.detail)) from None
    except ValidationError as exc:
        raise ValueError('Check these Work Hub fields: ' + ', '.join(str(e['loc'][0]) for e in exc.errors())) from None


def snapshot(db, submitter_id, data):
    from .db import User
    return _prepare(db, db.get(User, submitter_id), data)[0]


def validate(db, item, *, lock=False, after=None):
    from .db import ApprovalTicket, User
    ticket = db.get(ApprovalTicket, item.ticket_id)
    if not ticket:
        raise ValueError('Missing Work Hub ticket.')
    user = db.get(User, ticket.submitter_id, populate_existing=True)
    data = item.after_data if after is None else after
    if any(data.get(k) != (item.before_data or {}).get(k) for k in IDENTITY):
        raise ValueError('Keep the original project, action and record.')
    before, candidate, current, entity = _prepare(db, user, data, lock=lock)
    if before != item.before_data:
        raise ValueError('Work Hub changed since this draft. Reopen the register and prepare a new proposal.')
    return candidate, current, entity


def apply(db, item, actor):
    from .db import TicketRecordEvent, TicketRecordLink, add_audit
    if (item.status != 'approved' or not db.info.get('ticket_commit')
            or db.info.get('ticket_item_id') != item.id or db.info.get('ticket_id') != item.ticket_id):
        raise ValueError('An approved Work Hub ticket is required.')
    candidate, current, entity = validate(db, item, lock=True)
    if current is None:
        db.add(candidate)
        db.flush()
        current = candidate
    else:
        for field in registers()[item.after_data['register']][2].model_fields:
            if field in FIELDS:
                setattr(current, field, getattr(candidate, field))
        db.flush()
    ref = dict(ticket_id=item.ticket_id, item_id=item.id, entity_type=entity, entity_id=current.id)
    operation = item.after_data['operation']
    if operation == 'create':
        db.add(TicketRecordLink(**ref))
    db.add(TicketRecordEvent(**ref, operation=operation))
    add_audit(db, 'ticket_commit', entity, current.id, f'Work Hub {operation}: ticket #{item.ticket_id}, item #{item.id}', actor=actor)
    db.flush()
    return {'type': entity, 'id': current.id, 'item_id': item.id}


def propose(db, user, args, sink):
    from . import chat_sources
    from .agent_drafts import MAX_PROPOSALS
    from .agent_pilot import ask
    if not tool(user):
        return {'error': 'Work Hub access is required.'}
    if not isinstance(args, dict) or not args.get('project_id'):
        return ask(sink, 'Which project should I use for this change?')
    if args.get('operation') == 'update' and not args.get('record_id'):
        return ask(sink, 'Which Work Hub row should I change? Choose its reference or record number.')
    proposals = sink.setdefault('proposals', [])
    if len(proposals) >= MAX_PROPOSALS:
        return {'error': 'Review the current proposals before adding another.'}
    try:
        before = _prepare(db, user, args)[0]
    except ValueError as exc:
        return {'error': str(exc)}
    for existing in proposals:
        if existing['kind'] == TYPE and (existing['payload'] == args or (
                args.get('record_id') and existing['payload'].get('register') == args['register']
                and existing['payload'].get('record_id') == args['record_id'])):
            return {'error': 'Already drafted. Review the existing proposal.'}
    proposals.append({'key': TOOL, 'kind': TYPE, 'payload': dict(args), 'hub_before': before})
    chat_sources.note(sink, 'project', args['project_id'])
    return {'status': 'Proposed only. Review and approve the ticket before saving.'}


def preview(db, item, viewer):
    """Read-only projection of the same transient candidate the ticket commit validates."""
    from . import work_mgmt_routes as w
    from .tickets import review_fingerprint

    data = item.after_data
    project = w._require_project(db, viewer, data['project_id'])
    candidate, current, _ = validate(db, item)
    register = data['register']
    _, create, patch, *_ = registers()[register]
    keys = (set(create.model_fields) | set(patch.model_fields)) & (FIELDS - IDENTITY)
    if register == 'milestones':
        keys.add('depends_on_id')

    def row(record):
        if record is None:
            return None
        return {key: getattr(record, key) for key in sorted(keys)}

    result = {'item_id': item.id, 'fingerprint': review_fingerprint(item), 'register': register,
              'project': project.name, 'record_id': data.get('record_id'),
              'saved': row(current), 'proposed': row(candidate)}
    if register == 'milestones':
        # Only direct, recorded dependencies. A proposal never reschedules adjacent milestones.
        milestone = w.ProjectMilestone
        related = []
        if candidate.depends_on_id:
            related.append(milestone.id == candidate.depends_on_id)
        if current:
            related.append(milestone.depends_on_id == current.id)
        result['dependencies'] = []
        if related:
            from sqlalchemy import or_
            query = select(milestone).where(milestone.project_id == project.id, or_(*related)).order_by(milestone.id)
            result['dependencies'] = [
                {'id': m.id, 'title': m.title, 'target_date': m.target_date,
                 'relation': 'predecessor' if m.id == candidate.depends_on_id else 'successor'}
                for m in db.scalars(query)]
    return result
