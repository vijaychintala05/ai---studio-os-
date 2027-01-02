"""Task creation panel metadata, validation, review workflow, and system-generated task details.

Keeps core task rules deterministic while exposing dynamic task-type-specific fields for
architecture and interior design workflows as well as personal (non-project) tasks.
"""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .trade_list import check as check_trade, listed
from .access import can_access_project, can_access_task, visible_project_ids
from .client_portal_models import ClientContact
from .db import (
    Audit,
    Document,
    Project,
    ProjectMember,
    Task,
    User,
    now,
)
from .time_models import TaskEstimate, TimeEntry
from .work_models import ProjectStage, TaskLink, TaskStructure
from . import reminder_core
from .work_rules import active_links
from .work_rules_core import CLOSED_TASK_STATUSES, LINK_TYPES, still_holds, validate_new_link

def _firm_today() -> dt.date:
    """The firm's calendar day (STUDIOOS_TIMEZONE, default India), not the server's UTC day."""
    from . import chart_of_accounts
    return chart_of_accounts.local_today()


from .work_rules_core import ACCEPTED_PRIORITIES, TASK_PRIORITIES as PRIORITIES   # the one list, shared with the create form
from .validators import day_or_none

TASK_STATUSES = (
    ('open', 'Not started'),
    ('in_progress', 'In progress'),
    ('in_review', 'In review'),
    ('blocked', 'Blocked'),
    ('done', 'Done'),
)
VALID_STATUSES = {key for key, _ in TASK_STATUSES} | {'closed', 'cancelled'}

REVIEW_REQUIREMENTS = (
    ('none', 'No review required'),
    ('internal', 'Internal review'),
    ('client', 'Client approval'),
    ('internal_and_client', 'Internal review + Client approval'),
)
VALID_REVIEW_REQUIREMENTS = {key for key, _ in REVIEW_REQUIREMENTS}

VISIBILITY_OPTIONS = (
    ('project', 'Project team'),
    ('private', 'Only me (private)'),
    ('team', 'Whole team'),
)
VALID_VISIBILITIES = {key for key, _ in VISIBILITY_OPTIONS}

RECURRENCE_FREQUENCIES = ('daily', 'weekly', 'biweekly', 'monthly', 'quarterly')

def _project_task(label, hint, fields):
    return {'label': label, 'requires_project': True, 'due_date_hint': hint, 'default_tags': [],
            'fields': [{'key': k, 'label': title, 'type': kind} for k, title, kind in fields]}


# What a project operation cannot be saved without. The form marks the same fields with a star.
_OPERATION_REQUIRED = {'selection': ['material'], 'drawing_pin': ['revision_id', 'page', 'x', 'y'], 'scope_change': ['reason'],
                       'handover': ['check'], 'warranty': ['product'], 'service_case': ['warranty_id', 'reported', 'symptom']}
PROJECT_OPERATIONS = {
    'selection': _project_task('Material selection', 'Record client decisions in the portal', [
        ('material', 'Material or finish', 'text'), ('reference', 'Sample or product reference', 'text'),
        ('manufacturer', 'Manufacturer', 'text'), ('model', 'Model', 'text'),
        ('shade', 'Shade and finish', 'text'), ('dimensions', 'Size and unit', 'text'),
        ('release_key', 'Client file version', 'delivery'), ('alternatives', 'Options for review', 'textarea'), ('chosen', 'Which one was chosen', 'text')]),
    'drawing_pin': _project_task('Drawing pin', 'Measure from the top left of this revision', [
        ('original_pin', 'Original pin', 'hidden'), ('revision_id', 'Drawing revision', 'drawing'), ('document_id', 'Tagged file', 'hidden'), ('page', 'Page (starts at 1)', 'number'),
        ('issue', 'Link snag or question', 'delivery'), ('x', 'From left (%)', 'number'), ('y', 'From top (%)', 'number')]),
    'scope_change': _project_task('Scope change', 'What the client asked for. Add its price on the project page after saving', [
        ('reason', 'Requested change', 'textarea'), ('impact', 'Schedule impact (days, signed)', 'number'),
        ('reference', 'Quote or instruction reference', 'text')]),
    'handover': _project_task('Handover check', 'A check does not close the project', [
        ('check', 'Acceptance criterion', 'text'), ('exception', 'Resolution or deferral request', 'textarea'), ('reference', 'Document or inspection reference', 'text')]),
    'service_case': _project_task('Warranty service case', 'Set a follow-up date. Cover must be verified.', [
        ('warranty_id', 'Covered item', 'delivery'), ('reported', 'Reported on', 'date'),
        ('symptom', 'Problem reported', 'textarea'), ('channel', 'Contact channel', 'text'),
        ('severity', 'Severity', 'select'), ('decision', 'Coverage decision and evidence', 'textarea'),
        ('visit', 'Visit and work performed', 'textarea'), ('confirmation', 'Client confirmation reference', 'text')]),
    'warranty': _project_task('Warranty', 'Use the due date for follow-up', [
        ('product', 'Covered item', 'text'), ('supplier', 'Service contact', 'text'),
        ('basis', 'Cover basis or terms', 'text'), ('begins', 'Cover starts', 'date'), ('expires', 'Cover ends', 'date'),
        ('reference', 'Certificate or case reference', 'text')]),
}
for _kind, _keys in _OPERATION_REQUIRED.items():
    for _field in PROJECT_OPERATIONS[_kind]['fields']:
        if _field['key'] in _keys:
            _field['required'] = True


SERVICE_SEVERITIES = ['Routine', 'Urgent', 'Safety issue']
next(f for f in PROJECT_OPERATIONS['service_case']['fields'] if f['key'] == 'severity')['options'] = SERVICE_SEVERITIES

TASK_TYPES: dict[str, dict] = {
    **PROJECT_OPERATIONS,
    'general': {
        'label': 'General',
        'requires_project': True,
        'due_date_hint': 'Optional target date',
        'default_tags': [],
        'fields': [],
    },
    'design': {
        'label': 'Design',
        'requires_project': True,
        'due_date_hint': 'Recommended for design deliverables',
        'default_tags': [],
        'fields': [
            {'key': 'space', 'label': 'Space', 'type': 'text', 'placeholder': 'e.g. Living room, Lobby'},
            {'key': 'design_stage', 'label': 'Design stage', 'type': 'select',
             'options': ['Concept', 'Schematic', 'Design development', 'Final design']},
            {'key': 'deliverable', 'label': 'Deliverable', 'type': 'text', 'placeholder': 'e.g. Mood board, Layout options'},
        ],
    },
    'working_drawing': {
        'label': 'Working drawing',
        'requires_project': True,
        'due_date_hint': 'Recommended before site issue',
        'default_tags': [],
        'fields': [
            {'key': 'drawing_category', 'label': 'Drawing category', 'type': 'select',
             'options': ['Architectural', 'Interior', 'Electrical', 'Plumbing', 'HVAC', 'Joinery', 'Structural']},
            {'key': 'drawing_number', 'label': 'Drawing number', 'type': 'text', 'placeholder': 'e.g. A-102'},
            {'key': 'revision', 'label': 'Revision', 'type': 'text', 'placeholder': 'e.g. R0, R1'},
        ],
    },
    'visualization_3d': {
        'label': '3D visualization',
        'requires_project': True,
        'due_date_hint': 'Recommended for client presentation',
        'default_tags': [],
        'fields': [
            {'key': 'space', 'label': 'Space', 'type': 'text', 'placeholder': 'e.g. Master bedroom, Facade'},
            {'key': 'views_required', 'label': 'Views required', 'type': 'text', 'placeholder': 'e.g. 3 camera angles + dusk view'},
        ],
    },
    'site_execution': {
        'label': 'Site execution',
        'requires_project': True,
        'due_date_hint': 'Target completion on site',
        'default_tags': [],
        'fields': [
            {'key': 'location', 'label': 'Location', 'type': 'text', 'placeholder': 'e.g. 2nd floor, North wing'},
            {'key': 'contractor', 'label': 'Contractor', 'type': 'text', 'placeholder': 'e.g. Apex Civil Works'},
            {'key': 'trade', 'label': 'Trade', 'type': 'text', 'placeholder': 'e.g. Flooring, False ceiling, Electrical'},
        ],
    },
    'site_inspection': {
        'label': 'Site inspection',
        'requires_project': True,
        'due_date_hint': 'Inspection date',
        'default_tags': [],
        'fields': [
            {'key': 'inspection_checklist', 'label': 'Inspection checklist', 'type': 'textarea',
             'placeholder': 'Key items to verify on site'},
            {'key': 'evidence', 'label': 'Evidence reference', 'type': 'text',
             'placeholder': 'Photo link or inspection sheet reference'},
        ],
    },
    'procurement': {
        'label': 'Procurement',
        'requires_project': True,
        'due_date_hint': 'Order or delivery deadline',
        'default_tags': [],
        'fields': [
            {'key': 'material', 'label': 'Material', 'type': 'text', 'placeholder': 'e.g. Italian marble, Acoustic panels'},
            {'key': 'vendor', 'label': 'Vendor', 'type': 'text', 'placeholder': 'Supplier name'},
            {'key': 'quantity', 'label': 'Quantity', 'type': 'text', 'placeholder': 'e.g. 450 sq ft'},
        ],
    },
    'client_coordination': {
        'label': 'Client coordination',
        'requires_project': True,
        'due_date_hint': 'Target meeting or follow-up date',
        'default_tags': [],
        'fields': [
            {'key': 'client', 'label': 'Client', 'type': 'text', 'placeholder': 'Client contact name'},
            {'key': 'discussion', 'label': 'Discussion', 'type': 'textarea', 'placeholder': 'Topics to discuss'},
            {'key': 'decision_required', 'label': 'Decision required', 'type': 'text',
             'placeholder': 'e.g. Approve veneer finish'},
        ],
    },
    'site_snag': {
        'label': 'Site snag',
        'requires_project': True,
        'due_date_hint': 'Rectification due date',
        'default_tags': [],
        'fields': [
            {'key': 'location', 'label': 'Location', 'type': 'text', 'placeholder': 'e.g. Kitchen counter'},
            {'key': 'defect', 'label': 'Defect', 'type': 'textarea', 'placeholder': 'Describe the snag'},
            {'key': 'responsible_contractor', 'label': 'Responsible contractor', 'type': 'text',
             'placeholder': 'Contractor responsible for fixing'},
        ],
    },
    'administrative': {
        'label': 'Administrative',
        'requires_project': True,
        'due_date_hint': 'Optional deadline',
        'default_tags': [],
        'fields': [
            {'key': 'department', 'label': 'Department', 'type': 'text', 'placeholder': 'e.g. Studio Ops, HR, Accounts'},
            {'key': 'recurrence', 'label': 'Recurrence note', 'type': 'text', 'placeholder': 'e.g. Monthly on 1st'},
        ],
    },
    'personal': {
        'label': 'Personal',
        'requires_project': False,
        'due_date_hint': 'Optional personal reminder date',
        'default_tags': ['personal'],
        'fields': [
            {'key': 'visibility', 'label': 'Visibility', 'type': 'select',
             'options': ['private', 'team']},
        ],
    },
}

EXTRA_TASK_TICKET_FIELDS = {
    'room', 'trade',
    'task_type', 'visibility', 'stage_id', 'collaborators', 'estimated_minutes',
    'priority', 'start_date', 'description', 'status', 'subtasks', 'checklist',
    'dependencies', 'review_requirement', 'reviewer', 'client_reviewer',
    'review_stage', 'review_history', 'attachments', 'links', 'tags',
    'recurrence', 'reminders', 'type_fields', 'branch',
}



def _parse_iso_date(value: str | None, label: str) -> str:
    if value is None or value == '':
        return ''
    if not isinstance(value, str):
        raise ValueError(f'{label} must be a date (YYYY-MM-DD).')
    raw = value.strip()
    if not raw:
        return ''
    if day_or_none(raw) is None:
        raise ValueError(f'{label} must be a valid calendar date (YYYY-MM-DD).')
    return raw


def _clean_str_list(raw, label: str, max_len: int = 120, max_items: int = 30) -> list[str]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError(f'{label} must be a list.')
    if len(raw) > max_items:
        raise ValueError(f'Too many {label.lower()} (max {max_items}).')
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        val = str(item or '').strip()
        if not val:
            continue
        if len(val) > max_len:
            raise ValueError(f'Each entry in {label.lower()} must be at most {max_len} characters.')
        key = val.casefold()
        if key not in seen:
            seen.add(key)
            out.append(val)
    return out


def _clean_links(raw) -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Links must be a list.')
    if len(raw) > 25:
        raise ValueError('At most 25 links are allowed per task.')
    out = []
    for item in raw:
        if isinstance(item, str):
            url = item.strip()
            label = url
        elif isinstance(item, dict):
            url = str(item.get('url') or '').strip()
            label = str(item.get('label') or url).strip()[:160]
        else:
            raise ValueError('Each link must include a URL.')
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc:
            raise ValueError(f'Link "{url[:60]}" must start with http:// or https://.')
        out.append({'label': label or url[:160], 'url': url[:500]})
    return out


def _clean_attachments(raw) -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Attachments must be a list.')
    if len(raw) > 25:
        raise ValueError('At most 25 attachments are allowed per task.')
    out = []
    for item in raw:
        if isinstance(item, str):
            name = item.strip()[:200]
            if name:
                out.append({'name': name})
        elif isinstance(item, dict):
            name = str(item.get('name') or '').strip()[:200]
            doc_id = item.get('document_id')
            url = str(item.get('url') or '').strip()[:500]
            if url:
                parsed = urlparse(url)
                if parsed.scheme not in ('http', 'https'):
                    raise ValueError('Attachment URL must start with http:// or https://.')
            if not name and doc_id is None and not url:
                continue
            entry: dict = {'name': name or (f'Document #{doc_id}' if doc_id is not None else url)}
            if isinstance(doc_id, int) and not isinstance(doc_id, bool):
                entry['document_id'] = doc_id
            if url:
                entry['url'] = url
            out.append(entry)
        else:
            raise ValueError('Invalid attachment entry.')
    return out


def _clean_checklist(raw) -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Checklist must be a list.')
    if len(raw) > 50:
        raise ValueError('At most 50 checklist items are allowed.')
    out = []
    for item in raw:
        if isinstance(item, str):
            text = item.strip()[:300]
            if text:
                out.append({'text': text, 'done': False})
        elif isinstance(item, dict):
            text = str(item.get('text') or '').strip()[:300]
            if text:
                out.append({'text': text, 'done': bool(item.get('done'))})
        else:
            raise ValueError('Invalid checklist item.')
    return out


def _clean_subtasks(raw) -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Subtasks must be a list.')
    if len(raw) > 30:
        raise ValueError('At most 30 subtasks can be added at once.')
    out = []
    for item in raw:
        if isinstance(item, str):
            title = item.strip()
            if not title:
                continue
            if len(title) < 2 or len(title) > 400:
                raise ValueError('Each subtask title must be 2 to 400 characters.')
            out.append({'title': title})
        elif isinstance(item, dict):
            title = str(item.get('title') or '').strip()
            if not title:
                continue
            if len(title) < 2 or len(title) > 400:
                raise ValueError('Each subtask title must be 2 to 400 characters.')
            entry: dict = {'title': title}
            if item.get('assignee'):
                entry['assignee'] = str(item['assignee']).strip()[:150]
            if item.get('due_date'):
                entry['due_date'] = _parse_iso_date(str(item['due_date']), 'Subtask due date')
            out.append(entry)
        else:
            raise ValueError('Invalid subtask entry.')
    return out


def _clean_recurrence(raw) -> dict | None:
    if raw is None or raw == '' or raw == {}:
        return None
    if not isinstance(raw, dict):
        raise ValueError('Recurrence must be an object.')
    if raw.get('enabled') is False:
        return None
    freq = str(raw.get('frequency') or '').strip().lower()
    if not freq:
        return None
    if freq not in RECURRENCE_FREQUENCIES:
        raise ValueError('Choose a valid recurrence frequency (daily, weekly, biweekly, monthly, quarterly).')
    interval = raw.get('interval', 1)
    if type(interval) is not int or not (1 <= interval <= 52):
        raise ValueError('Recurrence interval must be between 1 and 52.')
    until = _parse_iso_date(raw.get('until'), 'Recurrence end date') if raw.get('until') else ''
    return {'frequency': freq, 'interval': interval, 'until': until}


def _clean_reminders(raw) -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Reminders must be a list.')
    if len(raw) > 10:
        raise ValueError('At most 10 reminders are allowed.')
    out = []
    for item in raw:
        if isinstance(item, str):
            when = item.strip()[:80]
            if when:
                out.append({'when': when, 'note': ''})
        elif isinstance(item, dict):
            when = str(item.get('when') or '').strip()[:80]
            note = str(item.get('note') or '').strip()[:200]
            if when or note:
                out.append({'when': when, 'note': note})
        else:
            raise ValueError('Invalid reminder entry.')
    return out


def _readable_day(value) -> str:
    """2026-12-15 -> 15 Dec 2026, for messages people read; anything that is not a date is returned as it is."""
    try:
        day = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return str(value)
    return f'{day.day} {day.strftime("%b %Y")}'


def _clean_dependencies(db: Session, raw, project_id: int | None, task_id: int | None = None,
                        start_date: str = '', due_date: str = '') -> list[dict]:
    if raw is None or raw == '':
        return []
    if not isinstance(raw, list):
        raise ValueError('Dependencies must be a list.')
    if len(raw) > 20:
        raise ValueError('At most 20 dependencies are allowed.')
    out = []
    seen: set[int] = set()
    existing_links = active_links(db) if raw else []
    for item in raw:
        if isinstance(item, int) and not isinstance(item, bool):
            pred_id, kind = item, 'hard'
        elif isinstance(item, dict):
            pred_id = item.get('predecessor_id')
            kind = str(item.get('kind') or 'hard').strip().lower()
        else:
            raise ValueError('Invalid dependency entry.')
        if type(pred_id) is not int or pred_id <= 0:
            raise ValueError('Choose the task that must come first from the list.')
        if kind not in ('hard', 'soft', 'related'):
            raise ValueError('Choose how the tasks are linked: Blocks, Warning or Related.')
        if task_id is not None and pred_id == task_id:
            raise ValueError('A task cannot depend on itself.')
        pred = db.get(Task, pred_id)
        if not pred or pred.deleted_at:
            raise ValueError('The task this depends on was not found. It may have been deleted.')
        if project_id is not None and pred.project_id is not None and pred.project_id != project_id:
            raise ValueError('Dependencies must be within the same project.')
        saved = next((l for l in existing_links if (l['predecessor_id'], l['successor_id'], l['kind']) == (pred_id, task_id, kind)), None)
        plain = saved is None or (saved['link_type'] == LINK_TYPES[0] and saved['lag_days'] >= 0)   # an overlap or another link type may start earlier
        if kind == 'hard' and plain and start_date and pred.due_date and start_date < pred.due_date:
            raise ValueError(
                f'This task starts on {_readable_day(start_date)}, before "{pred.title}" is due on {_readable_day(pred.due_date)}. '
                'Move the start date, or link the tasks as Warning instead of Blocks.'
            )
        if task_id is not None:
            validate_new_link(existing_links, pred_id, task_id, kind)
        if pred_id not in seen:
            seen.add(pred_id)
            out.append({'predecessor_id': pred_id, 'kind': kind})
    return out


def _clean_type_fields(task_type: str, raw) -> dict:
    if raw is None or raw == '':
        return {}
    if not isinstance(raw, dict):
        raise ValueError('Task type fields must be a JSON object.')
    spec = TASK_TYPES.get(task_type, TASK_TYPES['general'])
    allowed = {f['key']: f for f in spec['fields']}
    out = {}
    for k, v in raw.items():
        if k not in allowed:
            continue
        val = str(v or '').strip()
        if not val:
            continue
        if len(val) > 1000:
            raise ValueError(f'{allowed[k]["label"]} is too long.')
        out[k] = val
    return out


def validate_project_operation(db, kind, fields, project_id):
    if not project_id:
        raise ValueError('Select a project for this task.')
    for field in PROJECT_OPERATIONS[kind]['fields']:
        if field.get('required') and not fields.get(field['key']):
            raise ValueError(f"Enter {field['label']}.")
    if kind == 'service_case':
        warranty_id = fields['warranty_id']
        warranty = db.get(Task, int(warranty_id)) if re.fullmatch(r'[1-9][0-9]{0,8}', warranty_id) else None
        if not warranty or warranty.deleted_at or warranty.task_type != 'warranty' or warranty.project_id != project_id:
            raise ValueError('Choose a warranty from this project.')
        _parse_iso_date(fields['reported'], 'Reported date')
        if fields.get('severity') and fields['severity'] not in SERVICE_SEVERITIES:
            raise ValueError('Choose a listed severity.')
    if kind == 'selection' and fields.get('release_key'):
        from .project_delivery import releases
        release = releases(db, project_id).get(fields['release_key'])
        if not release or release['kind'] != 'Material selection':
            raise ValueError('Choose a current material selection release for this project.')
    if kind == 'drawing_pin':
        if fields.get('issue'):
            from .project_delivery import source_query, SOURCES
            source, _, key = fields['issue'].partition(':')
            if (source not in ('snag', 'question') or not re.fullmatch(r'[1-9][0-9]{0,8}', key)
                    or not db.scalar(source_query(source, project_id).where(SOURCES[source].id == int(key)))):
                raise ValueError('Choose a snag or question on this project.')
        from .work_mgmt_models import DrawingRevision
        if not all(fields[k].isascii() and fields[k].isdigit() and len(fields[k]) <= 10 for k in ('revision_id', 'page')):
            raise ValueError('Choose a drawing and enter a whole page number.')
        revision = db.get(DrawingRevision, int(fields['revision_id']))
        if not revision or revision.project_id != project_id or not revision.document_id:
            raise ValueError('Choose a revision with a file in this project.')
        if fields.get('original_pin'):
            key=fields['original_pin']
            original=db.get(Task,int(key)) if re.fullmatch(r'[1-9][0-9]{0,8}',key) else None
            if not original or original.deleted_at or original.project_id!=project_id or original.task_type!='drawing_pin':
                raise ValueError('Choose an existing pin from this project.')
            old_key=(original.type_fields or {}).get('revision_id','')
            old=db.get(DrawingRevision,int(old_key)) if str(old_key).isdigit() else None
            if (not old or old.project_id!=project_id or old.drawing_no!=revision.drawing_no or
                    old.id>=revision.id or old.revision==revision.revision):
                raise ValueError('Choose a later revision of this drawing and place the pin again.')
        doc = db.get(Document, revision.document_id)
        if not doc or doc.project_id != project_id or str(doc.id) != fields.get('document_id'):
            raise ValueError('The drawing file changed. Review the revision again before placing a pin.')
        if not doc.name.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png', '.webp')):
            raise ValueError('Choose a PDF or image drawing.')
        if not doc.name.lower().endswith('.pdf') and fields['page'] != '1':
            raise ValueError('An image has only one page.')
        try:
            valid = int(fields['page']) > 0 and all(0 <= float(fields[k]) <= 100 for k in ('x', 'y'))
        except ValueError:
            valid = False
        if not valid:
            raise ValueError('Use a page from 1 and coordinates between 0 and 100%.')
        if doc.name.lower().endswith('.pdf'):
            from fastapi import HTTPException
            from .documents_routes import drawing_image
            from .intake_documents import approved_source
            try:
                path, _, _ = approved_source(db, doc)
                drawing_image(path, int(fields['page']), validate_only=True)
            except HTTPException as exc:
                raise ValueError(exc.detail) from exc
            except OSError as exc:
                raise ValueError('The PDF is unavailable. Check the drawing file.') from exc
    if kind == 'warranty':
        start = _parse_iso_date(fields.get('begins'), 'Start')
        end = _parse_iso_date(fields.get('expires'), 'End')
        if start and end and start > end:
            raise ValueError('Cover must end on or after the start date.')
    if kind == 'scope_change' and fields.get('impact'):
        try:
            int(fields['impact'])
        except ValueError:
            raise ValueError('Use a whole number of days.')


def is_personal_task_data(data: dict) -> bool:
    if not isinstance(data, dict):
        return False
    ttype = str(data.get('task_type') or '').strip().lower()
    proj = data.get('project')
    return ttype == 'personal' or (proj is None and ttype == 'personal')


SAYS_PERSONAL_TASK = re.compile(r'\bpersonal\s+(?:task|to-?do|reminder)\b|\bnon[\s-]?project\s+task\b', re.I)


def settle_personal_task(data: dict, user, said: str = '') -> dict:
    """A new task from the chat, made complete when it is a personal one: no project, tagged, and the person's own unless
    someone else is named. ``said`` is the person's message: it settles a task the AI left with neither project nor kind."""
    kind = str(data.get('task_type') or '').strip().lower()
    if kind not in ('personal', 'personal task') and (data.get('project') or not SAYS_PERSONAL_TASK.search(said or '')):
        return data
    clean = {k: v for k, v in data.items() if k not in ('stage_id', 'room', 'trade', 'workflow_key', 'workflow_version')}
    clean.update(project=None, task_type='personal')
    if not str(clean.get('assignee') or '').strip() or str(clean['assignee']).strip().casefold() in ('me', 'myself', 'self'):
        clean['assignee'] = user.display_name or user.username
    tags = clean.get('tags') if isinstance(clean.get('tags'), list) else []
    clean['tags'] = tags if 'personal' in [str(t).casefold() for t in tags] else ['personal', *tags]
    return clean


def require_completed_work(db, existing_task, checklist=None):
    items = checklist if checklist is not None else (existing_task.checklist or [])
    open_items = [c for c in items if isinstance(c, dict) and not c.get('done')]
    if open_items:
        raise ValueError(f'Finish the checklist first: {len(open_items)} item{"s" if len(open_items) != 1 else ""} still open.')
    child_ids = db.scalars(select(TaskStructure.task_id).where(TaskStructure.parent_task_id == existing_task.id)).all()
    open_children = db.scalars(select(Task.title).where(
        Task.id.in_(child_ids or [-1]), Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))).all() if child_ids else []
    if open_children:
        raise ValueError(f'Finish the sub-tasks first: "{open_children[0]}"'
                         + (f' and {len(open_children) - 1} more' if len(open_children) > 1 else '') + ' still open.')


def validate_task_data(db: Session, data: dict, *, is_update: bool = False,
                       existing_task: Task | None = None, project_id: int | None = None) -> dict:
    """Validate and normalize extended task creation/update fields."""
    if not isinstance(data, dict):
        raise ValueError('Task details must be an object.')
    task_type = str(
        data.get('task_type') or (existing_task.task_type if existing_task else 'general')
    ).strip().lower() or 'general'
    if task_type not in TASK_TYPES:
        raise ValueError(f'Unknown task type: {task_type}.')

    effective_project_id = (
        existing_task.project_id
        if (is_update and existing_task is not None and project_id is None)
        else project_id
    )

    if task_type == 'personal':
        effective_project_id = None

    visibility = str(
        data.get('visibility')
        or (existing_task.visibility if existing_task else ('private' if task_type == 'personal' else 'project'))
    ).strip().lower()
    if visibility not in VALID_VISIBILITIES:
        raise ValueError('Choose a valid task visibility (project, private, or team).')
    if effective_project_id is None and visibility == 'project':
        visibility = 'private'

    priority = data.get('priority')
    if priority is not None and priority != '':
        if str(priority).strip() not in ACCEPTED_PRIORITIES:
            raise ValueError('Choose a valid task priority (Low, Medium, High, or Critical).')
        priority = str(priority).strip()
    elif not is_update:
        priority = 'Medium'

    status = data.get('status')
    if status is not None and status != '':
        status = str(status).strip().lower()
        if status not in VALID_STATUSES:
            raise ValueError('Choose a valid task status.')

    start_date = _parse_iso_date(
        data.get('start_date') if 'start_date' in data else (existing_task.start_date if existing_task else ''),
        'Start date',
    )
    due_date = _parse_iso_date(
        data.get('due_date') if 'due_date' in data else (existing_task.due_date if existing_task else ''),
        'Due date',
    )
    if start_date and due_date and due_date < start_date:
        raise ValueError('Due date cannot be before start date.')

    estimated_minutes = data.get('estimated_minutes')
    if estimated_minutes is not None and estimated_minutes != '':
        if type(estimated_minutes) is not int or not (0 <= estimated_minutes <= 100000):
            raise ValueError('Estimated effort must be between 0 and 100,000 minutes.')

    review_req = str(
        data.get('review_requirement')
        or (existing_task.review_requirement if existing_task else 'none')
    ).strip().lower() or 'none'
    if review_req not in VALID_REVIEW_REQUIREMENTS:
        raise ValueError('Choose a valid review requirement.')

    reviewer = str(
        data.get('reviewer') if 'reviewer' in data else (existing_task.reviewer if existing_task else '')
    ).strip()[:150]
    client_reviewer = str(
        data.get('client_reviewer') if 'client_reviewer' in data else (existing_task.client_reviewer if existing_task else '')
    ).strip()[:150]

    if review_req in ('internal', 'internal_and_client') and not reviewer:
        raise ValueError('Select an internal reviewer when internal review is enabled.')
    if review_req in ('client', 'internal_and_client') and effective_project_id is None:
        raise ValueError('Client approval requires a project task.')

    collaborators = _clean_str_list(data.get('collaborators'), 'Collaborators', max_len=150) if 'collaborators' in data else None
    assignee = str(data.get('assignee') if 'assignee' in data else (existing_task.assignee if existing_task else '')).strip()
    if collaborators is not None and assignee:
        collaborators = [c for c in collaborators if c.casefold() != assignee.casefold()]

    tags = _clean_str_list(data.get('tags'), 'Tags', max_len=40) if 'tags' in data else (
        list(existing_task.tags or []) if existing_task else []
    )
    if task_type == 'personal' and not any(t.casefold() == 'personal' for t in tags):
        tags = ['personal'] + tags

    links = _clean_links(data.get('links')) if 'links' in data else (
        list(existing_task.links or []) if existing_task else []
    )
    attachments = _clean_attachments(data.get('attachments')) if 'attachments' in data else (
        list(existing_task.attachments or []) if existing_task else []
    )
    checklist = _clean_checklist(data.get('checklist')) if 'checklist' in data else None
    subtasks = _clean_subtasks(data.get('subtasks')) if 'subtasks' in data else []
    recurrence = _clean_recurrence(data.get('recurrence')) if 'recurrence' in data else None
    reminders = _clean_reminders(data.get('reminders')) if 'reminders' in data else None
    if reminders:
        # A reminder saved before StudioOS checked them stays editable around; a new one must be a day and time it can send.
        kept = {str(r.get('when') if isinstance(r, dict) else r) for r in (existing_task.reminders or [])} if existing_task else set()
        for entry in reminders:
            trouble = reminder_core.problem(entry['when'], due_date or (existing_task.due_date if existing_task else ''))
            if trouble and entry['when'] not in kept:
                raise ValueError(trouble)
    type_fields = _clean_type_fields(task_type, data.get('type_fields')) if 'type_fields' in data else None

    stage_id = data.get('stage_id')
    if stage_id is not None and stage_id != '':
        if type(stage_id) is not int or stage_id <= 0:
            raise ValueError('Milestone must be a valid stage ID.')
        stage = db.get(ProjectStage, stage_id)
        if not stage or stage.deleted_at or (effective_project_id is not None and stage.project_id != effective_project_id):
            raise ValueError('Selected milestone does not belong to this project.')

    dependencies = _clean_dependencies(
        db,
        data.get('dependencies'),
        effective_project_id,
        task_id=existing_task.id if existing_task else None,
        start_date=start_date,
        due_date=due_date,
    ) if 'dependencies' in data else []

    # Owner decision: a task is not finished while its checklist or its child tasks are.
    if is_update and existing_task is not None and status in CLOSED_TASK_STATUSES \
            and existing_task.status not in CLOSED_TASK_STATUSES:
        require_completed_work(db, existing_task, checklist)

    # Evidence rule: submitting for review requires an attachment, link, or inspection evidence.
    if status == 'in_review':
        tf = type_fields if type_fields is not None else (existing_task.type_fields if existing_task else {}) or {}
        has_evidence = bool(links or attachments or tf.get('evidence'))
        if not has_evidence:
            raise ValueError('Attach a file or add a link as evidence before submitting this task for review.')

    # Dual-review rule: enforce internal review before client approval.
    if is_update and existing_task is not None and data.get('review_stage'):
        new_stage = str(data['review_stage']).strip()
        if review_req == 'internal_and_client' and new_stage == 'approved' and existing_task.review_stage != 'client_pending':
            raise ValueError('Internal review must be completed before final client approval.')

    if task_type in PROJECT_OPERATIONS:
        fields = type_fields if type_fields is not None else (existing_task.type_fields if existing_task else {})
        if task_type=='drawing_pin' and existing_task and (fields or {}).get('original_pin')!=(existing_task.type_fields or {}).get('original_pin'):
            raise ValueError('The original pin link cannot be changed.')
        validate_project_operation(db, task_type, fields or {}, effective_project_id)
    workflow = None
    if 'workflow_key' in data or 'workflow_version' in data:
        from .work_rules import workflow_definition
        if is_update or not effective_project_id or not isinstance(data.get('workflow_key'), str):
            raise ValueError('Choose a workflow when creating a project task.')
        workflow = workflow_definition(db, data['workflow_key'])
        if workflow.applies_to.get('target') != 'task' or workflow.version != data.get('workflow_version'):
            raise ValueError('The task automation changed. Refresh and select the published version.')
        if status not in (None, '', 'open') or data.get('progress'):
            raise ValueError('Automated tasks must start at the first step.')
    if workflow or (existing_task and existing_task.workflow_id):
        if recurrence or review_req != 'none' or not effective_project_id:
            raise ValueError('Use a non-recurring project task with reviews in the automation.')
        if existing_task and (status and status != existing_task.status or
                              data.get('progress', existing_task.progress) != existing_task.progress or
                              'review_stage' in data):
            raise ValueError('Open this task and use its automation to change the step.')
    for key in ('room', 'trade'):
        value = data.get(key, '')
        if not isinstance(value, str) or len(value) > 80 or (value and not effective_project_id):
            raise ValueError(f'Use a {key} of up to 80 characters on a project task.')
    check_trade(db, (data.get('trade') or '').strip(), (existing_task.trade if existing_task else '') or '')
    return {
        'workflow': workflow,
        'task_type': task_type,
        'visibility': visibility,
        'priority': priority,
        'start_date': start_date,
        'due_date': due_date,
        'estimated_minutes': estimated_minutes if estimated_minutes != '' else None,
        'review_requirement': review_req,
        'reviewer': reviewer,
        'client_reviewer': client_reviewer,
        'collaborators': collaborators,
        'tags': tags,
        'links': links,
        'attachments': attachments,
        'checklist': checklist,
        'subtasks': subtasks,
        'recurrence': recurrence,
        'reminders': reminders,
        'type_fields': type_fields,
        'stage_id': stage_id if stage_id != '' else None,
        'dependencies': dependencies,
    }


def apply_task_extras(db: Session, task: Task, data: dict, clean: dict, actor: str, *, is_create: bool = False) -> None:
    """Sync TaskStructure, TaskEstimate, subtasks, and dependencies inside an approved ticket commit."""
    if clean['workflow']:
        task.workflow_id = clean['workflow'].id
        task.workflow_step = next(s['key'] for s in clean['workflow'].definition['statuses'] if s.get('start'))
    for key in ('room', 'trade'):
        if key in data:
            value = data[key].strip()
            if key == 'trade':
                value = listed(db, value) or value       # the firm list's spelling
            setattr(task, key, value or None)
    # Sync TaskStructure (stage_id and start_date) so Gantt/workload/structure views stay consistent.
    stage_id = clean.get('stage_id')
    start_date = (clean.get('start_date') or '') if 'start_date' in data else (task.start_date or '')
    ts = db.get(TaskStructure, task.id)
    if ts is None and (stage_id is not None or start_date):
        ts = TaskStructure(task_id=task.id, stage_id=stage_id, start_date=start_date)
        db.add(ts)
    elif ts is not None:
        if stage_id is not None:
            ts.stage_id = stage_id
        if 'start_date' in data:
            ts.start_date = start_date   # a cleared start date is cleared in both places

    # Sync TaskEstimate so workload warnings include estimated effort. A cleared estimate is cleared there too, so the
    # task panel and the workload check never read two different estimates for one task.
    est = clean.get('estimated_minutes')
    row = db.get(TaskEstimate, task.id)
    if est is not None and est > 0:
        if row is None:
            db.add(TaskEstimate(task_id=task.id, minutes=est, updated_by=actor))
        else:
            row.minutes = est
            row.updated_by = actor
            row.updated_at = now()
    elif 'estimated_minutes' in data and row is not None:
        db.delete(row)

    # Create child subtasks if provided on creation or update (skip existing titles to avoid duplicates).
    if clean.get('subtasks'):
        existing_titles = set()
        if not is_create:
            existing_ids = db.scalars(
                select(TaskStructure.task_id).where(TaskStructure.parent_task_id == task.id)
            ).all()
            if existing_ids:
                existing_titles = {
                    (t.title or '').strip().casefold()
                    for t in db.scalars(select(Task).where(Task.id.in_(existing_ids), Task.deleted_at.is_(None))).all()
                }
        for sub in clean['subtasks']:
            norm_title = (sub['title'] or '').strip().casefold()
            if not norm_title or norm_title in existing_titles:
                continue
            existing_titles.add(norm_title)
            child = Task(
                project_id=task.project_id,
                title=sub['title'],
                assignee=sub.get('assignee') or task.assignee,
                due_date=sub.get('due_date') or task.due_date,
                start_date=task.start_date,
                priority=task.priority or 'Medium',
                task_type="general" if task.task_type in PROJECT_OPERATIONS else task.task_type,
                room=task.room, trade=task.trade,
                visibility=task.visibility,
                created_by_id=task.created_by_id,
                tags=list(task.tags or []),
                branch=task.branch or '',
            )
            db.add(child)
            db.flush()
            db.add(TaskStructure(
                task_id=child.id,
                stage_id=stage_id,
                parent_task_id=task.id,
                start_date=task.start_date or '',
            ))

    # Create TaskLink rows for dependencies.
    if clean.get('dependencies'):
        existing_pairs = {
            (l['predecessor_id'], l['successor_id'])
            for l in active_links(db, {task.id})
        }
        for dep in clean['dependencies']:
            if (dep['predecessor_id'], task.id) not in existing_pairs:
                db.add(TaskLink(
                    predecessor_id=dep['predecessor_id'],
                    successor_id=task.id,
                    kind=dep['kind'],
                    created_by=actor,
                ))


def task_form_options(db: Session, user: User, project_id: int | None = None) -> dict:
    """Return dynamic options for the task creation panel (types, people, and project context)."""
    people_rows = db.scalars(
        select(User).where(User.active.is_(True), User.role != 'viewer').order_by(User.display_name, User.username)
    ).all()
    people = [
        {'id': u.id, 'username': u.username, 'display_name': u.display_name or u.username, 'role': u.role}
        for u in people_rows
    ]
    out: dict = {
        'task_types': [
            {'key': k, **v} for k, v in TASK_TYPES.items()
        ],
        'priorities': list(PRIORITIES),
        'statuses': [{'key': k, 'label': lbl} for k, lbl in TASK_STATUSES],
        'review_requirements': [{'key': k, 'label': lbl} for k, lbl in REVIEW_REQUIREMENTS],
        'visibility_options': [{'key': k, 'label': lbl} for k, lbl in VISIBILITY_OPTIONS],
        'recurrence_frequencies': list(RECURRENCE_FREQUENCIES),
        'people': people,
        'current_user': {
            'id': user.id,
            'username': user.username,
            'display_name': user.display_name or user.username,
            'role': user.role,
        },
        'can_create_project_task': user.role in ('admin', 'manager', 'architect'),
        'project_context': None,
    }
    if project_id is not None:
        if not can_access_project(db, user, project_id):
            return out
        project = db.get(Project, project_id)
        if not project or project.deleted_at:
            return out
        member_ids = set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)).all())
        project_members = [
            p for p in people
            if p['role'] in ('admin', 'manager') or p['id'] in member_ids
        ] or people

        stages = db.scalars(
            select(ProjectStage)
            .where(ProjectStage.project_id == project_id, ProjectStage.deleted_at.is_(None))
            .order_by(ProjectStage.position, ProjectStage.id)
        ).all()
        stage_due_rows = db.execute(
            select(TaskStructure.stage_id, func.max(Task.due_date))
            .join(Task, Task.id == TaskStructure.task_id)
            .where(Task.project_id == project_id, Task.deleted_at.is_(None), Task.due_date != '')
            .group_by(TaskStructure.stage_id)
        ).all()
        stage_max_due = {sid: due for sid, due in stage_due_rows if sid is not None and due}
        today = _firm_today()
        milestones = []
        for idx, st in enumerate(stages):
            suggested = stage_max_due.get(st.id) or project.end_date or (today + dt.timedelta(days=7 * (idx + 1))).isoformat()
            milestones.append({
                'id': st.id,
                'name': st.name,
                'position': st.position,
                'suggested_due_date': suggested,
            })

        contacts = db.scalars(
            select(ClientContact)
            .where(ClientContact.project_id == project_id, ClientContact.active.is_(True))
            .order_by(ClientContact.id)
        ).all()
        client_approvers = [
            {'id': c.id, 'name': c.name, 'email': c.email or '', 'phone': c.phone or ''}
            for c in contacts
        ]
        if not client_approvers and project.client:
            client_approvers.append({'id': None, 'name': project.client, 'email': '', 'phone': project.client_phone or ''})

        open_tasks = db.scalars(
            select(Task)
            .where(Task.project_id == project_id, Task.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))
            .order_by(Task.id.desc())
            .limit(100)
        ).all()
        project_tasks = [
            {'id': t.id, 'title': t.title, 'due_date': t.due_date or '', 'status': t.status}
            for t in open_tasks
        ]
        docs = db.scalars(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.id.desc())
            .limit(50)
        ).all()
        project_documents = [
            {'id': d.id, 'name': d.name, 'category': d.category or ''}
            for d in docs
        ]
        from .work_mgmt_models import DrawingRevision
        from .project_delivery import source_query, source_detail, releases
        from .roles import CLIENT_LINK_ROLES
        delivery = {
            'issue': [{'key': f'{kind}:{r.id}', 'label': f'{kind.title()} · {source_detail(kind, r)[0]}'}
                      for kind in ('snag', 'question') for r in db.scalars(source_query(kind, project_id))],
            'warranty_id': [{'key': str(t.id), 'label': f'{t.title} · {(t.type_fields or {}).get("product", "")}'}
                            for t in db.scalars(source_query('task', project_id).where(Task.task_type == 'warranty'))],
            'release_key': [],
        }
        if user.role in CLIENT_LINK_ROLES:
            delivery['release_key'] = [dict(key=k, label=f"{r['title']} · v{r['version']}")
                                       for k, r in releases(db, project_id).items() if r['kind'] == 'Material selection']
        out['project_context'] = {
            'delivery': delivery,
            'revisions': [{'id': r.id, 'name': f'{r.drawing_no} · {r.revision} · {r.title}',
                           'document_id': doc.id, 'image': not doc.name.lower().endswith('.pdf')}
                          for r, doc in db.execute(select(DrawingRevision, Document)
                              .join(Document, DrawingRevision.document_id == Document.id)
                              .where(DrawingRevision.project_id == project_id, Document.project_id == project_id)
                              .order_by(DrawingRevision.id.desc()))
                          if doc.name.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png', '.webp'))],
            'project_id': project.id,
            'project_name': project.name,
            'client': project.client or '',
            'project_end_date': project.end_date or '',
            'members': project_members,
            'milestones': milestones,
            'client_approvers': client_approvers,
            'tasks': project_tasks,
            'documents': project_documents,
        }
    from . import task_controls
    from .work_models import WorkWorkflow
    out['automations'] = [
        {'key': w.key, 'name': w.name, 'version': w.version,
         'transitions': w.definition['transitions'],
         'start': next(s['label'] for s in w.definition['statuses'] if s.get('start'))}
        for w in db.scalars(select(WorkWorkflow).where(WorkWorkflow.status == 'live').order_by(WorkWorkflow.name))
        if w.applies_to.get('target') == 'task']
    if project_id and out.get('project_context'):
        counts = select(Task.task_type, WorkWorkflow.key, func.count(Task.id)).join(
            WorkWorkflow, Task.workflow_id == WorkWorkflow.id).where(
            Task.project_id == project_id, Task.deleted_at.is_(None), WorkWorkflow.status == 'live'
        ).group_by(Task.task_type, WorkWorkflow.key).order_by(func.count(Task.id).desc(), WorkWorkflow.key)
        suggestions = {}
        for kind,key,count in db.execute(counts):
            suggestions.setdefault(kind or 'general', dict(key=key,count=count))
        out['project_context']['suggestions']=suggestions
    out['controls'] = task_controls.get_controls(db)
    out['templates'] = task_controls.list_templates(db)
    return out


def serialize_task_row(task: Task, project_name: str | None, *, stage_id: int | None = None,
                       stage_name: str = '', subtask_count: int = 0, today_iso: str | None = None) -> dict:
    """Compact row returned by /api/tasks."""
    today_str = today_iso or _firm_today().isoformat()
    is_overdue = bool(
        task.due_date and task.due_date < today_str and task.status not in CLOSED_TASK_STATUSES
    )
    is_personal = task.project_id is None or task.task_type == 'personal'
    tags = list(task.tags or [])
    if is_personal and not any(t.casefold() == 'personal' for t in tags):
        tags = ['personal'] + tags
    return {
        'id': task.id,
        'task_code': f'TSK-{task.id:04d}',
        'project_id': task.project_id,
        'project': project_name or ('Personal' if is_personal else ''),
        'is_personal': is_personal,
        'title': task.title,
        'room': task.room, 'trade': task.trade, 'workflow_step': task.workflow_step,
        'description': task.description or '',
        'task_type': task.task_type or 'general',
        'task_type_label': TASK_TYPES.get(task.task_type or 'general', TASK_TYPES['general'])['label'],
        'visibility': task.visibility or ('private' if is_personal else 'project'),
        'assignee': task.assignee or '',
        'collaborators': list(task.collaborators or []),
        'start_date': task.start_date or '',
        'due_date': task.due_date or '',
        'estimated_minutes': task.estimated_minutes,
        'priority': task.priority or 'Medium',
        'status': task.status or 'open',
        'progress': task.progress or 0,
        'stage_id': stage_id,
        'stage_name': stage_name,
        'subtask_count': subtask_count,
        'checklist': list(task.checklist or []),
        'review_requirement': task.review_requirement or 'none',
        'reviewer': task.reviewer or '',
        'client_reviewer': task.client_reviewer or '',
        'review_stage': task.review_stage or '',
        'attachments': list(task.attachments or []),
        'links': list(task.links or []),
        'tags': tags,
        'recurrence': task.recurrence,
        'reminders': list(task.reminders or []),
        'type_fields': dict(task.type_fields or {}),
        'is_overdue': is_overdue,
        'is_closed': (task.status or 'open') in CLOSED_TASK_STATUSES,   # done, closed or cancelled: the screens read this, not a list of their own
        'revision_no': task.revision_no or 1,
        'created_at': task.created_at.isoformat() if task.created_at else '',
        'updated_at': task.updated_at.isoformat() if task.updated_at else '',
        'completed_at': task.completed_at.isoformat() if task.completed_at else '',
    }


def task_runs(db, tasks):
    """Summarise assigned flows in the caller's visible list without querying per task."""
    from .roles import ALL_PROJECTS_ROLES, ALL_ROLES
    from .db import ApprovalTicket, ApprovalTicketItem
    from .work_rules import _aware
    from .work_models import WorkTransitionLog, WorkWorkflow
    from .work_rules_core import SUCCESSFUL_TASK_STATUSES
    bound = {t.id: t for t in tasks if t.workflow_id}
    if not bound:
        return {}
    from .work_models import ProjectDeliveryVersion as V
    followups = {}
    for v in db.scalars(select(V).where(V.anchor.in_(bound.keys()), V.kind.in_(['followup', 'spawned']))):
        if bound[v.anchor].project_id == v.project_id:
            followups.setdefault(v.anchor, {})[v.kind] = v.snapshot
    workflows = {w.id: w for w in db.scalars(select(WorkWorkflow).where(
        WorkWorkflow.id.in_({t.workflow_id for t in bound.values()})))}
    members = {}
    for project_id, user_id in db.execute(select(ProjectMember.project_id, ProjectMember.user_id).where(
            ProjectMember.project_id.in_({t.project_id for t in bound.values()}))):
        members.setdefault(project_id, set()).add(user_id)
    people = db.scalars(select(User).where(User.active.is_(True), User.role.in_(ALL_ROLES))
                        .order_by(User.display_name, User.username)).all()
    latest = select(func.max(WorkTransitionLog.id)).where(
        WorkTransitionLog.target == 'task', WorkTransitionLog.target_id.in_(bound.keys())
    ).group_by(WorkTransitionLog.target_id)
    previous = {log.target_id: log for log in db.scalars(select(WorkTransitionLog).where(WorkTransitionLog.id.in_(latest)))}
    links = [link for link in active_links(db, bound) if link['kind'] == 'hard' and link['successor_id'] in bound]
    predecessors = {t.id: t for t in db.scalars(select(Task).where(
        Task.id.in_({link['predecessor_id'] for link in links})))}
    waits = {}
    for link in links:
        successor = bound[link['successor_id']]
        pred = predecessors.get(link['predecessor_id'])
        if not pred or pred.deleted_at or pred.project_id != successor.project_id:
            waits.setdefault(successor.id, []).append('Unavailable predecessor')
        elif pred.status not in SUCCESSFUL_TASK_STATUSES and (pred.status in CLOSED_TASK_STATUSES or still_holds(link, pred.status)):
            waits.setdefault(successor.id, []).append(pred.title)
    pending = {}
    for change,created in db.execute(select(ApprovalTicketItem.after_data,ApprovalTicket.created_at)
            .join(ApprovalTicket,ApprovalTicket.id==ApprovalTicketItem.ticket_id).where(
            ApprovalTicketItem.item_type == 'work_transition',
            ApprovalTicketItem.status.in_(('pending', 'approved')),
            ApprovalTicketItem.after_data['target_id'].as_integer().in_(bound.keys()))):
        if change.get('target') != 'task' or type(change.get('target_id')) is not int:
            continue
        target = bound.get(change['target_id'])
        if target and target.revision_no == change.get('expected_revision'):
            pending[target.id]=min(created,pending.get(target.id,created))
    from .project_rules import clock_for
    elapsed=clock_for(db,bound.values())
    visits={}
    reviewed={}
    moment=_aware(now())
    for tid,step,submitted,finished in db.execute(select(
            WorkTransitionLog.target_id,WorkTransitionLog.to_status,ApprovalTicket.created_at,WorkTransitionLog.created_at
            ).outerjoin(ApprovalTicket,ApprovalTicket.id==WorkTransitionLog.ticket_id).where(
            WorkTransitionLog.target=='task',WorkTransitionLog.target_id.in_(bound.keys()))):
        visits.setdefault(tid,[]).append(step)
        if submitted:
            reviewed[tid]=reviewed.get(tid,0)+max(0,(_aware(finished)-_aware(submitted)).total_seconds())
    runs = {}
    for tid, task in bound.items():
        wf = workflows[task.workflow_id]
        last = previous.get(tid)
        choices = []
        for a in wf.definition['transitions']:
            if a['from'] != task.workflow_step:
                continue
            requires = a.get('requires', [])
            eligible = [u.display_name or u.username for u in people
                        if u.role in a['roles'] and
                        (u.role in ALL_PROJECTS_ROLES or u.id in members.get(task.project_id, set())) and
                        not ('different_person' in requires and last and u.id == last.actor_id)]
            choices.append({'action': a['name'], 'people': eligible, 'proof': requires})
        steps=visits.get(tid,[])
        current_wait=max(0,(moment-_aware(pending[tid])).total_seconds()) if tid in pending else 0
        review=reviewed.get(tid,0)+current_wait
        end=_aware(task.completed_at) if task.completed_at else moment
        outside=max(0,(end-_aware(task.created_at)).total_seconds()-review)
        age=elapsed(last.created_at if last else task.created_at) if task.status not in SUCCESSFUL_TASK_STATUSES else 0
        runs[tid] = {
            'review_minutes':int(review//60),'outside_review_minutes':int(outside//60),
            'working_days':age,'repeat_steps':len(steps)-len(set(steps)),
            'handoff':next((a['people'][0] for a in choices if len(a['people'])==1),None) if len(choices)==1 else None,
            **followups.get(tid, {}),
            'label': next(s['label'] for s in wf.definition['statuses'] if s['key'] == task.workflow_step),
            'name': wf.name, 'version': wf.version, 'next': choices, 'waiting_on': waits.get(tid, []),
            'pending': tid in pending,
            'last_action': last.transition if last else '', 'last_actor': last.actor if last else '',
            'entered_at': (last.created_at if last else task.created_at).isoformat(),
        }
    return runs


def serialize_task_detail(db: Session, user: User, task: Task) -> dict | None:
    """Full Level 1–4 task record including system-generated metrics, subtasks, dependencies and audit log."""
    if not can_access_task(db, user, task):
        return None
    proj = db.get(Project, task.project_id) if task.project_id is not None else None
    ts = db.get(TaskStructure, task.id)
    stage = db.get(ProjectStage, ts.stage_id) if ts and ts.stage_id else None

    child_ids = db.scalars(
        select(TaskStructure.task_id).where(TaskStructure.parent_task_id == task.id)
    ).all()
    subtasks = []
    if child_ids:
        for child in db.scalars(select(Task).where(Task.id.in_(child_ids), Task.deleted_at.is_(None)).order_by(Task.id)):
            subtasks.append({
                'id': child.id,
                'title': child.title,
                'assignee': child.assignee or '',
                'due_date': child.due_date or '',
                'status': child.status,
                'progress': child.progress or 0,
            })

    links_rows = active_links(db, {task.id})
    pred_ids = [l['predecessor_id'] for l in links_rows if l['successor_id'] == task.id]
    pred_map = {
        t.id: t for t in db.scalars(select(Task).where(Task.id.in_(pred_ids or [-1]), Task.deleted_at.is_(None)))
    }
    dependencies = [
        {
            'id': l['id'],
            'predecessor_id': l['predecessor_id'],
            'kind': l['kind'],
            'title': pred_map[l['predecessor_id']].title if l['predecessor_id'] in pred_map else f"Task #{l['predecessor_id']}",
            'status': pred_map[l['predecessor_id']].status if l['predecessor_id'] in pred_map else 'unknown',
            'due_date': pred_map[l['predecessor_id']].due_date if l['predecessor_id'] in pred_map else '',
        }
        for l in links_rows if l['successor_id'] == task.id
    ]

    time_spent = int(
        db.scalar(
            select(func.coalesce(func.sum(TimeEntry.minutes), 0)).where(
                TimeEntry.task_id == task.id, TimeEntry.status != 'rejected'
            )
        ) or 0
    )
    creator = db.get(User, task.created_by_id) if task.created_by_id else None
    from .activity_words import task_history
    audit_entries = db.scalars(
        select(Audit)
        .where(Audit.entity_type == 'task', Audit.entity_id == task.id)
        .order_by(Audit.id.desc())
        .limit(20)
    ).all()

    base = serialize_task_row(
        task,
        proj.name if proj and not proj.deleted_at else None,
        stage_id=stage.id if stage and not stage.deleted_at else None,
        stage_name=stage.name if stage and not stage.deleted_at else '',
        subtask_count=len(subtasks),
    )

    variance_days = None
    on_time = None
    if task.due_date:
        try:
            due_d = dt.date.fromisoformat(task.due_date)
            ref_d = task.completed_at.date() if task.completed_at else _firm_today()
            variance_days = (ref_d - due_d).days
            if task.status in CLOSED_TASK_STATUSES:
                on_time = variance_days <= 0
        except ValueError:
            pass
    effort_variance = (time_spent - task.estimated_minutes) if task.estimated_minutes is not None else None

    from . import task_controls
    prefix = task_controls.get_controls(db).get('task_code_prefix') or 'TSK'
    base['task_code'] = f'{prefix}-{task.id:04d}'
    from . import form_fields
    base.update({
        'custom': form_fields.custom_values(db, 'task', [task.id]).get(task.id, []),   # the same reader as the task list
        'created_by_id': task.created_by_id,
        'created_by': (creator.display_name or creator.username) if creator else '',
        'branch': task.branch or '',
        'review_history': list(task.review_history or []),
        'comments': task_controls.list_comments(db, task.id),
        'time_spent_minutes': time_spent,
        'subtasks': subtasks,
        'dependencies': dependencies,
        'performance': {
            'on_time': on_time,
            'variance_days': variance_days,
            'effort_variance_minutes': effort_variance,
        },
        'audit_history': task_history(db, audit_entries),
    })
    base.update(room=task.room or '', trade=task.trade or '')
    if task.workflow_id:
        from .work_models import WorkWorkflow, WorkTransitionLog
        w = db.get(WorkWorkflow, task.workflow_id)
        history = db.scalars(select(WorkTransitionLog).where(WorkTransitionLog.target == 'task',
            WorkTransitionLog.target_id == task.id, WorkTransitionLog.workflow_key == w.key)
            .order_by(WorkTransitionLog.id.desc()).limit(10)).all()
        run = task_runs(db, [task])[task.id]
        latest=db.scalar(select(WorkWorkflow).where(WorkWorkflow.key==w.key,WorkWorkflow.status=='live',
                          WorkWorkflow.version>w.version).order_by(WorkWorkflow.version.desc()))
        upgrade=None
        from .roles import APPROVER_ROLES
        if latest and user.role in APPROVER_ROLES and not run['pending'] and latest.applies_to=={'target':'task'} and any(
                s['key']==task.workflow_step and s['class']=='open' for s in latest.definition['statuses']):
            upgrade=dict(version=latest.version,actions=[a for a in latest.definition['transitions'] if a['from']==task.workflow_step])
        base['automation'] = {
            'upgrade':upgrade,
            **run,
            'photos': [{'id': doc.id, 'name': doc.name} for doc in db.scalars(
                select(Document).where(Document.project_id == task.project_id).order_by(Document.id.desc()))
                if doc.name.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))],
            'step': task.workflow_step, 'key': w.key,
            'actions': [a for a in w.definition['transitions']
                        if not run['pending'] and not run['waiting_on'] and a['from'] == task.workflow_step and user.role in a['roles']
                        and not ('different_person' in a.get('requires', []) and history and history[0].actor_id == user.id)],
            'history': [{'action': r.transition, 'actor': r.actor} for r in history],
        }
    return base
