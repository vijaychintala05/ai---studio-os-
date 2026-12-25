"""Studio task controls, reusable stage templates, per-task comments, and reminder helpers."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Audit, Config, Project, Task, TaskComment, TaskTemplate, User, now
from .work_rules_core import CLOSED_TASK_STATUSES

def _firm_today() -> date:
    """The firm's calendar day (STUDIOOS_TIMEZONE, default India), not the server's UTC day."""
    from . import chart_of_accounts
    return chart_of_accounts.local_today()


TASK_CONTROLS_KEY = 'task_controls_v1'
TASK_CONTROLS_TYPE = 'task_controls_update'
TASK_TEMPLATE_CREATE_TYPE = 'task_template_create'
TASK_TEMPLATE_DELETE_TYPE = 'task_template_delete'

VALID_VIEWS = ('list', 'kanban', 'card', 'timeline')
VALID_DAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
VALID_PERSONAL_POLICIES = ('all_staff', 'managers_architects', 'require_approval')

DEFAULT_TASK_CONTROLS = {
    'task_code_prefix': 'TSK',
    'default_view': 'list',
    'working_days': ['mon', 'tue', 'wed', 'thu', 'fri', 'sat'],
    'personal_task_auto_approve': 'all_staff',
    'evidence_required_for_review': True,
    'evidence_required_types': ['working_drawing', 'site_snag', 'site_inspection'],
    'allow_direct_progress_move': True,
    'default_checklists': {
        'working_drawing': ['Dimensions & levels verified', 'Material tags matched to BOQ', 'Title block & revision updated'],
        'site_inspection': ['Measurements verified on site', 'Photos uploaded', 'Snags logged if any'],
        'site_snag': ['Photo of defect attached', 'Responsible contractor notified', 'Rectification verified'],
    },
}

BUILTIN_STAGE_TEMPLATES = [
    {
        'stage': 'Enquiry',
        'name': 'Initial client brief & site visit',
        'task_type': 'site_inspection',
        'title': 'Conduct initial site visit and capture client brief',
        'description': 'Measure key areas, take site photos, and document client requirements.',
        'priority': 'High',
        'review_requirement': 'internal',
        'checklist': ['Site photos captured', 'Client brief notes saved', 'Site constraints noted'],
        'due_offset_days': 3,
    },
    {
        'stage': 'Design and planning',
        'name': 'Concept layout presentation',
        'task_type': 'design',
        'title': 'Prepare concept furniture layout and mood board',
        'description': 'Draft initial space planning options for internal review before client meeting.',
        'priority': 'High',
        'review_requirement': 'internal_and_client',
        'checklist': ['2 layout options prepared', 'Mood board & material palette ready', 'Internal review cleared'],
        'due_offset_days': 7,
    },
    {
        'stage': 'Design and planning',
        'name': 'GFC working drawings set',
        'task_type': 'working_drawing',
        'title': 'Issue GFC electrical, plumbing, and flooring drawings',
        'description': 'Complete coordinated Good-for-Construction drawings for site execution.',
        'priority': 'High',
        'review_requirement': 'internal_and_client',
        'checklist': ['Dimensions & levels verified', 'MEP coordination checked', 'Revision block signed off'],
        'due_offset_days': 14,
    },
    {
        'stage': 'Execution',
        'name': 'Weekly site supervision check',
        'task_type': 'site_inspection',
        'title': 'Weekly site progress inspection and quality check',
        'description': 'Check work against GFC drawings and record any snags.',
        'priority': 'Medium',
        'review_requirement': 'internal',
        'checklist': ['Work matches GFC drawings', 'Material quality verified', 'Progress photos uploaded'],
        'due_offset_days': 7,
    },
    {
        'stage': 'Handover and closure',
        'name': 'Final snag walk & handover',
        'task_type': 'site_snag',
        'title': 'Complete final snag walkthrough and handover checklist',
        'description': 'Walk site with client, close remaining snags, and hand over as-built drawings.',
        'priority': 'High',
        'review_requirement': 'client',
        'checklist': ['All snags rectified', 'As-built drawings shared', 'Client handover signed'],
        'due_offset_days': 5,
    },
]


def get_controls(db: Session) -> dict:
    row = db.get(Config, TASK_CONTROLS_KEY)
    out = dict(DEFAULT_TASK_CONTROLS)
    out['working_days'] = list(DEFAULT_TASK_CONTROLS['working_days'])
    out['evidence_required_types'] = list(DEFAULT_TASK_CONTROLS['evidence_required_types'])
    out['default_checklists'] = {k: list(v) for k, v in DEFAULT_TASK_CONTROLS['default_checklists'].items()}
    if row and row.value:
        try:
            saved = json.loads(row.value) if isinstance(row.value, str) else row.value
        except Exception:
            saved = {}
        if isinstance(saved, dict):
            for k, v in saved.items():
                if k in out and v is not None:
                    out[k] = v
    return out


def validate_controls(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError('Task controls payload must be an object')
    cleaned = {}
    if 'task_code_prefix' in data and data['task_code_prefix'] is not None:
        prefix = re.sub(r'[^A-Za-z0-9_-]', '', str(data['task_code_prefix']).strip().upper())[:12]
        if len(prefix) < 2:
            raise ValueError('Task code prefix must be 2 to 12 letters or numbers')
        cleaned['task_code_prefix'] = prefix
    if 'default_view' in data and data['default_view'] is not None:
        v = str(data['default_view']).strip().lower()
        if v not in VALID_VIEWS:
            raise ValueError(f'Default view must be one of {", ".join(VALID_VIEWS)}')
        cleaned['default_view'] = v
    if 'working_days' in data and data['working_days'] is not None:
        raw = data['working_days']
        if not isinstance(raw, list) or not raw:
            raise ValueError('Select at least one studio working day')
        days = []
        for d in raw:
            s = str(d).strip().lower()[:3]
            if s not in VALID_DAYS:
                raise ValueError(f'Unknown working day: {d}')
            if s not in days:
                days.append(s)
        cleaned['working_days'] = days
    if 'personal_task_auto_approve' in data and data['personal_task_auto_approve'] is not None:
        p = str(data['personal_task_auto_approve']).strip().lower()
        if p not in VALID_PERSONAL_POLICIES:
            raise ValueError('Invalid personal task approval policy')
        cleaned['personal_task_auto_approve'] = p
    for bkey in ('evidence_required_for_review', 'allow_direct_progress_move'):
        if bkey in data and data[bkey] is not None:
            cleaned[bkey] = bool(data[bkey])
    if 'evidence_required_types' in data and data['evidence_required_types'] is not None:
        if not isinstance(data['evidence_required_types'], list):
            raise ValueError('evidence_required_types must be a list')
        cleaned['evidence_required_types'] = [str(x).strip()[:40] for x in data['evidence_required_types'] if str(x).strip()][:20]
    if 'default_checklists' in data and data['default_checklists'] is not None:
        if not isinstance(data['default_checklists'], dict):
            raise ValueError('default_checklists must be a mapping')
        cl_map = {}
        for k, items in data['default_checklists'].items():
            if not isinstance(items, list):
                continue
            cl_map[str(k).strip()[:40]] = [str(x).strip()[:200] for x in items if str(x).strip()][:20]
        cleaned['default_checklists'] = cl_map
    return cleaned


def apply_controls(db: Session, data: dict, actor: str = '') -> dict:
    cleaned = validate_controls(data)
    current = get_controls(db)
    merged = {**current, **cleaned}
    raw_val = json.dumps(merged, sort_keys=True)
    row = db.get(Config, TASK_CONTROLS_KEY)
    if row is None:
        row = Config(key=TASK_CONTROLS_KEY, value=raw_val)
        db.add(row)
    else:
        row.value = raw_val
    db.flush()
    db.add(Audit(
        actor=actor or 'admin',
        action='task_controls_update',
        entity_type='config',
        entity_id=0,
        description=f'Updated studio task controls: {", ".join(sorted(cleaned.keys())) or "no changes"}',
    ))
    db.flush()
    return merged


def personal_task_can_self_approve(db: Session, role: str) -> bool:
    policy = get_controls(db).get('personal_task_auto_approve', 'all_staff')
    if policy == 'all_staff':
        return True
    if policy == 'managers_architects':
        return role in ('admin', 'manager', 'architect')
    return role == 'admin'


def validate_template(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError('Template data must be an object')
    name = str(data.get('name') or '').strip()[:200]
    title = str(data.get('title') or name).strip()[:400]
    if len(title) < 2:
        raise ValueError('Template title must be at least 2 characters')
    if not name:
        name = title[:200]
    stage = str(data.get('stage') or 'Design and planning').strip()[:80]
    task_type = str(data.get('task_type') or 'general').strip()[:40]
    priority = str(data.get('priority') or 'Medium').strip()[:20]
    from .project_budget import PROJECT_STAGES
    from .task_panel import TASK_TYPES
    if priority not in ('Low', 'Medium', 'High', 'Critical'):
        raise ValueError('Choose a valid priority: Low, Medium, High or Critical.')
    stage = next((s for s in PROJECT_STAGES if s.casefold() == stage.casefold()), None)
    if stage is None:
        raise ValueError(f'Choose a project stage: {", ".join(PROJECT_STAGES)}.')
    if task_type not in TASK_TYPES or task_type == 'personal':
        raise ValueError('Choose a valid task type for the template.')
    review_req = str(data.get('review_requirement') or 'none').strip()[:30]
    if review_req not in ('none', 'internal', 'client', 'internal_and_client'):
        raise ValueError('Choose a valid review: none, internal, client, or internal and client.')
    raw_cl = data.get('checklist') or []
    checklist = [str(x).strip()[:200] for x in raw_cl if str(x).strip()][:20] if isinstance(raw_cl, list) else []
    offset = data.get('due_offset_days')
    if offset is not None and offset != '':
        try:
            offset = max(0, min(365, int(offset)))
        except (TypeError, ValueError) as exc:
            raise ValueError('due_offset_days must be a whole number of days') from exc
    else:
        offset = None
    return {
        'name': name,
        'stage': stage,
        'task_type': task_type,
        'title': title,
        'description': str(data.get('description') or '').strip()[:2000] or None,
        'priority': priority,
        'review_requirement': review_req,
        'checklist': checklist,
        'due_offset_days': offset,
    }


def apply_template_create(db: Session, data: dict, user_id: int | None = None) -> TaskTemplate:
    cleaned = validate_template(data)
    tpl = TaskTemplate(
        name=cleaned['name'],
        stage=cleaned['stage'],
        task_type=cleaned['task_type'],
        title=cleaned['title'],
        description=cleaned['description'],
        priority=cleaned['priority'],
        review_requirement=cleaned['review_requirement'],
        checklist=cleaned['checklist'],
        due_offset_days=cleaned['due_offset_days'],
        active=True,
        created_by_id=user_id,
    )
    db.add(tpl)
    db.flush()
    return tpl


def apply_template_delete(db: Session, data: dict) -> TaskTemplate:
    tid = data.get('template_id') or data.get('id')
    if not isinstance(tid, int):
        raise ValueError('template_id is required')
    tpl = db.get(TaskTemplate, tid)
    if not tpl or tpl.deleted_at is not None:
        raise ValueError('Task template not found')
    tpl.active = False
    tpl.deleted_at = now()
    db.flush()
    return tpl


def template_dict(t: TaskTemplate) -> dict:
    return {
        'id': t.id,
        'name': t.name,
        'stage': t.stage,
        'task_type': t.task_type,
        'title': t.title,
        'description': t.description or '',
        'priority': t.priority,
        'review_requirement': t.review_requirement,
        'checklist': list(t.checklist or []),
        'due_offset_days': t.due_offset_days,
        'builtin': False,
    }


def list_templates(db: Session, stage: str | None = None) -> list[dict]:
    q = select(TaskTemplate).where(TaskTemplate.deleted_at.is_(None), TaskTemplate.active.is_(True)).order_by(TaskTemplate.stage, TaskTemplate.id)
    if stage:
        q = q.where(TaskTemplate.stage == stage)
    saved = [template_dict(t) for t in db.scalars(q).all()]
    if saved:
        return saved
    # Return built-in starter templates if the studio hasn't saved custom ones yet.
    return [
        {**tpl, 'id': -(i + 1), 'builtin': True}
        for i, tpl in enumerate(BUILTIN_STAGE_TEMPLATES)
        if not stage or tpl['stage'].casefold() == stage.casefold()
    ]


def find_template_to_delete(db: Session, template_id: int) -> TaskTemplate:
    from fastapi import HTTPException
    if template_id < 0:
        raise HTTPException(400, 'The starter templates that come with StudioOS cannot be deleted. Add your own and they take their place.')
    row = db.get(TaskTemplate, template_id)
    if row is None or row.deleted_at:
        raise HTTPException(404, 'Task template not found.')
    return row


def default_reviewer(db: Session, user, project_id: int) -> str:
    """Who reviews a task made from a template: the person loading it when they manage work, else a manager on the
    project, else the Admin."""
    from .access import can_access_project
    from .db import User
    from .roles import MANAGE_ROLES
    if user.role in MANAGE_ROLES:
        return user.display_name or user.username
    people = list(db.scalars(select(User).where(User.active.is_(True), User.role.in_(MANAGE_ROLES)).order_by(User.id)))
    people.sort(key=lambda p: p.role == 'admin')
    chosen = next((p for p in people if can_access_project(db, p, project_id)), None)
    return (chosen.display_name or chosen.username) if chosen else ''


def _extract_mentions(body: str, people=()) -> list[str]:
    """Who a comment names. A full name after @ is matched first, longest name first, and kept as that person's username."""
    text, found = body or '', []
    for name, username in sorted(people, key=lambda p: -len(p[0])):
        pattern = r'@' + re.escape(name) + r'(?![A-Za-z0-9_])'
        if name and re.search(pattern, text, re.I):
            found.append(username)
            text = re.sub(pattern, ' ', text, flags=re.I)
    found += [m.rstrip('.-') for m in re.findall(r'@([A-Za-z0-9_.-]{2,40})', text)]
    return list(dict.fromkeys(found))[:20]


def comment_dict(c: TaskComment) -> dict:
    return {
        'id': c.id,
        'task_id': c.task_id,
        'author_id': c.author_id,
        'author_name': c.author_name or '',
        'body': c.body or c.note or '',
        'mentions': list(c.mentions or []),
        'created_at': c.created_at.isoformat() if c.created_at else '',
    }


def list_comments(db: Session, task_id: int) -> list[dict]:
    rows = db.scalars(
        select(TaskComment).where(TaskComment.task_id == task_id).order_by(TaskComment.id.asc())
    ).all()
    return [comment_dict(r) for r in rows]


def add_comment(db: Session, task: Task, user: User, body: str) -> TaskComment:
    text_body = str(body or '').strip()
    if not text_body:
        raise ValueError('Comment cannot be empty')
    if len(text_body) > 4000:
        raise ValueError('Comment is too long (maximum 4,000 characters)')
    prev = db.scalar(
        select(TaskComment.chain_hash)
        .where(TaskComment.task_id == task.id)
        .order_by(TaskComment.id.desc())
        .limit(1)
    ) or ''
    people = [(u.display_name or u.username, u.username) for u in db.scalars(select(User).where(User.active.is_(True)))] if '@' in text_body else []
    mentions = _extract_mentions(text_body, people)
    ts = now()
    author_name = (user.display_name or user.username or '').strip()
    payload = json.dumps(
        {'prev': prev, 'task_id': task.id, 'author_id': user.id, 'body': text_body, 'at': ts.isoformat()},
        sort_keys=True,
        separators=(',', ':'),
    )
    digest = hashlib.sha256(payload.encode('utf-8')).hexdigest()
    row = TaskComment(
        task_id=task.id,
        author_id=user.id,
        author_name=author_name,
        note=text_body,
        body=text_body,
        mentions=mentions,
        chain_hash=digest,
        created_at=ts,
    )
    db.add(row)
    db.flush()
    return row


def next_occurrence_dates(task: Task, working_days: list[str] | None = None) -> tuple[str | None, str | None] | None:
    """Calculate the next (start_date, due_date) for a recurring task when completed."""
    rec = task.recurrence if isinstance(task.recurrence, dict) else None
    if not rec:
        return None
    freq = str(rec.get('frequency') or 'weekly').lower()
    interval = max(1, min(365, int(rec.get('interval') or 1)))
    until_s = str(rec.get('until') or '').strip()
    until_d = date.fromisoformat(until_s) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', until_s) else None

    base_due = date.fromisoformat(task.due_date) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(task.due_date or '')) else _firm_today()
    base_start = date.fromisoformat(task.start_date) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(task.start_date or '')) else None
    span_days = (base_due - base_start).days if base_start else None

    if freq == 'daily':
        next_due = base_due + timedelta(days=interval)
    elif freq in ('monthly', 'quarterly'):
        m = base_due.month - 1 + interval * (3 if freq == 'quarterly' else 1)
        y = base_due.year + m // 12
        m = m % 12 + 1
        d = min(base_due.day, 28)
        next_due = date(y, m, d)
    else:
        next_due = base_due + timedelta(days=(14 if freq == 'biweekly' else 7) * interval)

    # Snap forward to a studio working day if needed.
    wd_set = set(working_days or DEFAULT_TASK_CONTROLS['working_days'])
    day_names = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
    for _ in range(7):
        if day_names[next_due.weekday()] in wd_set:
            break
        next_due += timedelta(days=1)

    if until_d and next_due > until_d:
        return None
    next_start = (next_due - timedelta(days=span_days)).isoformat() if span_days is not None else None
    return next_start, next_due.isoformat()


def add_next_occurrence(db: Session, task: Task) -> Task | None:
    """The next copy of a repeating task that was just finished, in the same room, trade, stage and parent task.
    Called only while an approved ticket is being saved. Returns None when the task does not repeat again."""
    from .reminder_core import moved
    from .time_models import TaskEstimate
    from .validators import day_or_none
    from .work_models import ProjectClassification, TaskStructure
    dates = next_occurrence_dates(task, get_controls(db).get('working_days'))
    if not dates:
        return None
    start, due = dates
    before = day_or_none(task.due_date) or _firm_today()
    copy = Task(
        project_id=task.project_id,
        title=task.title,
        description=task.description,
        assignee=task.assignee,
        start_date=start,
        due_date=due or '',
        status='open',
        progress=0,
        priority=task.priority,
        task_type=task.task_type,
        room=task.room,
        trade=task.trade,
        visibility=task.visibility,
        created_by_id=task.created_by_id,
        collaborators=list(task.collaborators or []),
        estimated_minutes=task.estimated_minutes,
        checklist=[{'text': (c.get('text') if isinstance(c, dict) else str(c)), 'done': False} for c in (task.checklist or [])],
        review_requirement=task.review_requirement,
        reviewer=task.reviewer,
        client_reviewer=task.client_reviewer,
        tags=list(task.tags or []),
        recurrence=dict(task.recurrence),
        reminders=moved(task.reminders, (day_or_none(due) - before).days),
        type_fields=dict(task.type_fields or {}),
        branch=task.branch or '',
        revision_no=1,
        updated_at=now(),
    )
    db.add(copy)
    db.flush()
    place = db.get(TaskStructure, task.id)
    if place is not None or start:
        db.add(TaskStructure(task_id=copy.id, stage_id=place.stage_id if place else None,
                             parent_task_id=place.parent_task_id if place else None,
                             client_visible=bool(place and place.client_visible), start_date=start or ''))
    estimate = db.get(TaskEstimate, task.id)
    if estimate is not None:
        db.add(TaskEstimate(task_id=copy.id, minutes=estimate.minutes, updated_by=estimate.updated_by))
    tag = db.scalar(select(ProjectClassification).where(ProjectClassification.source == 'task',
                                                        ProjectClassification.source_id == task.id))
    if tag is not None:
        db.add(ProjectClassification(project_id=tag.project_id, source='task', source_id=copy.id, whole_project=tag.whole_project,
                                     trade_id=tag.trade_id, room_ids=list(tag.room_ids or [])))
    db.flush()
    return copy


def task_reminders_summary(db: Session, tasks: list[Task]) -> dict:
    """Return counts and short items for overdue and due-soon tasks."""
    today = _firm_today()
    soon_cutoff = today + timedelta(days=2)
    overdue = []
    due_soon = []
    waiting_review = []
    for t in tasks:
        if t.deleted_at is not None or str(t.status or '').lower() in CLOSED_TASK_STATUSES:
            continue
        if str(t.status or '').lower() == 'in_review':
            waiting_review.append({'id': t.id, 'title': t.title, 'due_date': t.due_date or ''})
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(t.due_date or '')):
            d = date.fromisoformat(t.due_date)
            if d < today:
                overdue.append({'id': t.id, 'title': t.title, 'due_date': t.due_date})
            elif d <= soon_cutoff:
                due_soon.append({'id': t.id, 'title': t.title, 'due_date': t.due_date})
    return {
        'overdue_count': len(overdue),
        'due_soon_count': len(due_soon),
        'waiting_review_count': len(waiting_review),
        'overdue': overdue[:10],
        'due_soon': due_soon[:10],
        'waiting_review': waiting_review[:10],
    }
