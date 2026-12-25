"""Bring a task list in from Excel, CSV (also the CSV that Zoho Projects, Jira or Microsoft Project saves) or Microsoft Project XML.

Reading a file writes nothing: it gives rows to look over. The rows then go through one approval ticket (work_import), are
checked again, and only then become tasks, stages and links. The file itself is not kept.
"""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET

from sqlalchemy import select

from . import schedule_core
from .access import can_access_project, person_keys
from .db import Task, TicketRecordEvent, User, now
from .intake_core import IntakeError, read_csv, read_xlsx
from .roles import WORK_ROLES
from .validators import day_or_none
from .work_models import ProjectStage, TaskLink, TaskStructure
from .work_rules_core import LINK_TYPES, check_link_terms, validate_new_link

MAX_ROWS = 500
MAX_BYTES = 5 * 1024 * 1024
ROW_FIELDS = {'row', 'title', 'start', 'due', 'assignee', 'stage', 'room', 'trade', 'minutes', 'progress', 'parent', 'after'}

# The column names people and other programs use, in the order they are tried.
COLUMNS = {
    'number': ('id', 'task id', 'no', 'no.', 'sl no', 's.no', 's no', 'issue key', '#'),
    'title': ('task title', 'task name', 'task', 'title', 'name', 'summary', 'activity', 'work', 'description of work'),
    'start': ('start date', 'start', 'planned start', 'begin', 'from'),
    'due': ('due date', 'finish date', 'finish', 'end date', 'due', 'end', 'planned finish', 'to'),
    'days': ('duration', 'duration (days)', 'days'),
    'assignee': ('owner', 'assignee', 'assigned to', 'resource names', 'responsible', 'who', 'person'),
    'stage': ('stage', 'milestone', 'milestone name', 'task list', 'tasklist', 'phase', 'epic link', 'section'),
    'room': ('room', 'area', 'location'),
    'trade': ('trade', 'discipline'),
    'hours': ('estimated hours', 'planned hours', 'work hours', 'hours', 'estimate', 'original estimate', 'effort'),
    'progress': ('% complete', '% completed', 'percent complete', 'progress', 'completed (%)', 'completion percentage'),
    'after': ('predecessors', 'predecessor', 'dependency', 'dependencies', 'depends on', 'after'),
}
_CODES = {'FS': LINK_TYPES[0], 'SS': LINK_TYPES[1], 'FF': LINK_TYPES[2], 'SF': LINK_TYPES[3]}
_AFTER = re.compile(r'(?P<n>\d+)\s*(?P<kind>FS|SS|FF|SF)?\s*(?:(?P<lag>[+-]\s*\d+)\s*(?:e?d|days?)?)?', re.IGNORECASE)


def _key(text):
    return ' '.join(str(text or '').strip().casefold().replace('_', ' ').split())


def _columns(header):
    names, out = [_key(h) for h in header], {}
    for field, words in COLUMNS.items():
        at = next((names.index(w) for w in words if w in names and names.index(w) not in out.values()), None)
        if at is not None:
            out[field] = at
    return out


def _date_reader(values):
    """Dates written with numbers are read day first, unless a value in the file can only be month first."""
    pairs = [m.groups() for v in values if (m := re.fullmatch(r'\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:\s.*)?', str(v)))]
    month_first = any(int(b) > 12 for _, b, _ in pairs) and not any(int(a) > 12 for a, _, _ in pairs)

    def read(value):
        text = str(value or '').strip()
        if not text or text.casefold() in ('na', 'n/a', '-', 'none'):
            return ''
        iso = re.match(r'\d{4}-\d{2}-\d{2}', text)
        if iso:
            day = day_or_none(iso.group(0))
            return day.isoformat() if day else None
        if re.fullmatch(r'\d{5}(\.\d+)?', text):                       # the way Excel stores a date
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(float(text)))).isoformat()
        m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:\s.*)?', text)
        if m:
            a, b, year = (int(x) for x in m.groups())
            try:
                return dt.date(year + 2000 if year < 100 else year, a if month_first else b, b if month_first else a).isoformat()
            except ValueError:
                return None
        text = re.sub(r'^(mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+', '', text, flags=re.IGNORECASE).replace(',', ' ').replace('-', ' ').replace('/', ' ')
        words = text.split()[:3]
        for pattern in ('%d %b %Y', '%d %B %Y', '%b %d %Y', '%B %d %Y', '%d %b %y'):
            try:
                return dt.datetime.strptime(' '.join(words), pattern).date().isoformat()
            except ValueError:
                continue
        return None
    return read, month_first


def _number(text):
    m = re.search(r'-?\d+(\.\d+)?', str(text or '').replace(',', ''))
    return float(m.group(0)) if m else None


def _minutes(text, header):
    """Hours as people write them ("8", "8h", "8:30", "2 days"); Jira's Original Estimate is in seconds."""
    text = str(text or '').strip().casefold()
    clock = re.fullmatch(r'(\d+):(\d{2})', text)
    if clock:
        return int(clock[1]) * 60 + int(clock[2])
    n = _number(text)
    if n is None or n <= 0:
        return 0
    if header == 'original estimate' and text.isdigit():
        return round(n / 60)
    if re.search(r'\d\s*(d|day)', text):
        return round(n * 480)
    if re.search(r'\d\s*m(in)?', text) and 'h' not in text:
        return round(n)
    return round(n * 60)


def _read_table(table):
    header_at = next((i for i, row in enumerate(table[:15]) if 'title' in _columns(row) and len(_columns(row)) >= 2), None)
    if header_at is None:
        raise ValueError('StudioOS could not find the column names. The first row needs a "Task title" column and at least one more, like "Start date" or "Due date".')
    header = table[header_at]
    cols = _columns(header)
    body = table[header_at + 1:]
    cell = lambda row, field: str(row[cols[field]]).strip() if field in cols and cols[field] < len(row) else ''
    read_date, month_first = _date_reader([cell(r, f) for r in body for f in ('start', 'due')])
    percent = [n for r in body if (n := _number(cell(r, 'progress'))) is not None]
    fraction = bool(percent) and max(percent) <= 1 and any(0 < n < 1 for n in percent)     # Excel keeps 45% as 0.45
    rows, numbers = [], {}
    for at, raw in enumerate(body, 1):
        title = cell(raw, 'title')
        if not title:
            continue
        notes = []
        start, due = read_date(cell(raw, 'start')), read_date(cell(raw, 'due'))
        for label, value, field in (('start', start, 'start'), ('due', due, 'due')):
            if value is None:
                notes.append(f'The {label} date "{cell(raw, field)}" could not be read, so it is left empty.')
        start, due = start or '', due or ''
        days = _number(cell(raw, 'days'))
        done = _number(cell(raw, 'progress')) or 0
        n = len(rows) + 1
        numbers.setdefault(cell(raw, 'number') or str(at), n)
        rows.append({'row': n, 'title': title[:400], 'start': start, 'due': due, 'days': days, 'assignee': cell(raw, 'assignee'),
                     'stage': cell(raw, 'stage')[:200], 'room': cell(raw, 'room')[:80], 'trade': cell(raw, 'trade')[:80],
                     'minutes': _minutes(cell(raw, 'hours'), _key(header[cols['hours']])) if 'hours' in cols else 0,
                     'progress': max(0, min(100, round(done * 100 if fraction else done))), 'parent': None,
                     'after_text': cell(raw, 'after'), 'notes': notes})
        if len(title) > 400:
            notes.append('The name was shortened to 400 characters.')
    return rows, numbers, {'columns': {f: str(header[i]).strip() for f, i in cols.items()}, 'month_first': month_first}


def _read_after(rows, numbers):
    """Turn "3FS+2 days; 5" or the names of earlier tasks into links to rows of this file."""
    by_title = {}
    for r in rows:
        by_title.setdefault(_key(r['title']), r['row'])
    for r in rows:
        r['after'] = []
        text = r.pop('after_text')
        parts = [text] if _key(text) in by_title else re.split(r'[,;]', text)
        for part in (p.strip() for p in parts if p.strip()):
            m = _AFTER.fullmatch(part)
            target = by_title.get(_key(part)) or numbers.get(part) or (numbers.get(m['n']) if m else None)
            if target is None or target == r['row']:
                r['notes'].append(f'The earlier task "{part}" is not in this file, so that link is left out.')
                continue
            r['after'].append({'row': target, 'link_type': _CODES[(m['kind'] or 'FS').upper()] if m else LINK_TYPES[0],
                               'lag_days': int(m['lag'].replace(' ', '')) if m and m['lag'] else 0})


def _read_project_xml(data):
    if b'\x00' in data or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('This XML file is not one Microsoft Project saves.')
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError('This XML file could not be read. In Microsoft Project use Save As and choose XML.') from error
    ns = root.tag[:root.tag.index('}') + 1] if root.tag.startswith('{') else ''
    if root.tag != ns + 'Project' or root.find(f'{ns}Tasks') is None:
        raise ValueError('This XML file is not one Microsoft Project saves.')
    text = lambda node, name: (node.findtext(ns + name) or '').strip()
    people = {text(r, 'UID'): text(r, 'Name') for r in root.iter(ns + 'Resource')}
    owner = {}
    for a in root.iter(ns + 'Assignment'):
        owner.setdefault(text(a, 'TaskUID'), people.get(text(a, 'ResourceUID'), ''))
    rows, by_uid, trail, links = [], {}, {}, []
    codes = {'0': LINK_TYPES[2], '1': LINK_TYPES[0], '2': LINK_TYPES[3], '3': LINK_TYPES[1]}
    for node in root.find(f'{ns}Tasks'):
        name, level = text(node, 'Name'), int(_number(text(node, 'OutlineLevel')) or 0)
        if not name or level == 0:
            continue                                     # level 0 is the project itself
        trail = {k: v for k, v in trail.items() if k < level}
        if text(node, 'Summary') == '1' and level == 1:
            trail[level] = ('stage', name)               # the top headings become stages
            continue
        work = re.match(r'PT(\d+)H(\d+)M', text(node, 'Work'))
        parent = next((v[1] for k, v in sorted(trail.items(), reverse=True) if v[0] == 'task'), None)
        n = len(rows) + 1
        rows.append({'row': n, 'title': name[:400], 'start': text(node, 'Start')[:10], 'due': text(node, 'Finish')[:10], 'days': None,
                     'assignee': owner.get(text(node, 'UID'), ''), 'stage': next((v[1] for v in trail.values() if v[0] == 'stage'), '')[:200],
                     'room': '', 'trade': '', 'minutes': int(work[1]) * 60 + int(work[2]) if work else 0,
                     'progress': max(0, min(100, int(_number(text(node, 'PercentComplete')) or 0))), 'parent': parent, 'after': [], 'notes': []})
        by_uid[text(node, 'UID')] = n
        trail[level] = ('task', n)
        for l in node.findall(ns + 'PredecessorLink'):
            links.append((n, text(l, 'PredecessorUID'), codes.get(text(l, 'Type'), LINK_TYPES[0]), round((_number(text(l, 'LinkLag')) or 0) / 4800)))
    for n, uid, kind, lag in links:
        if uid in by_uid and by_uid[uid] != n:
            rows[n - 1]['after'].append({'row': by_uid[uid], 'link_type': kind, 'lag_days': lag})
        else:
            rows[n - 1]['notes'].append('A link to a heading was left out: StudioOS links tasks, not headings.')
    return rows, {'columns': {}, 'month_first': False}


def _people(db, project_id):
    return [u for u in db.scalars(select(User).where(User.active.is_(True), User.role.in_(WORK_ROLES)).order_by(User.id))
            if can_access_project(db, u, project_id)]


def read_file(db, project_id, filename, data):
    """The rows of a file, ready to look over: {'rows', 'columns', 'skipped', ...}. Raises ValueError with what to do instead."""
    kind = str(filename or '').rsplit('.', 1)[-1].casefold()
    if len(data) > MAX_BYTES:
        raise ValueError('This file is larger than 5 MB. Remove the columns you do not need and try again.')
    if kind == 'mpp':
        raise ValueError('StudioOS cannot open .mpp files. In Microsoft Project use Save As and choose XML or Excel, then choose that file here.')
    try:
        if kind == 'xml':
            rows, about = _read_project_xml(data)
        elif kind in ('csv', 'txt', 'xlsx'):
            rows, numbers, about = _read_table(read_xlsx(data) if kind == 'xlsx' else read_csv(data))
            _read_after(rows, numbers)
        else:
            raise ValueError('Choose an Excel (.xlsx), CSV or Microsoft Project XML file.')
    except IntakeError as error:
        raise ValueError(str(error)) from error
    except (KeyError, IndexError, ET.ParseError, OSError, NotImplementedError) as error:
        raise ValueError('This file could not be read. Open it in Excel, save it again as .xlsx or CSV, and try once more.') from error
    except Exception as error:
        if type(error).__name__ == 'BadZipFile':
            raise ValueError('This is not a real .xlsx file. Open it in Excel and save it again as .xlsx or CSV.') from error
        raise
    if not rows:
        raise ValueError('There are no tasks in this file.')
    if len(rows) > MAX_ROWS:
        raise ValueError(f'This file has {len(rows)} tasks. Bring in up to {MAX_ROWS} at a time.')
    from .schedule_rules import calendar
    cal = calendar(db)
    people = {k: u.display_name or u.username for u in _people(db, project_id) for k in person_keys(u)}
    existing = {_key(t) for t in db.scalars(select(Task.title).where(Task.project_id == project_id, Task.deleted_at.is_(None)))}
    for r in rows:
        days, notes = r.pop('days'), r['notes']
        if days and days > 0 and r['start'] and not r['due']:
            r['due'] = cal.add(cal.on_or_after(day_or_none(r['start'])), min(3650, max(1, round(days))) - 1).isoformat()
        if r['start'] and r['due'] and r['start'] > r['due']:
            notes.append('The due date is before the start date, so the start date is left empty.')
            r['start'] = ''
        named = r['assignee']
        first = re.split(r'[,;]|\[', named)[0].strip()
        r['assignee'] = people.get(first.lower(), '')
        if named and not r['assignee']:
            notes.append(f'"{named[:80]}" does not match anyone on this project, so nobody is assigned.')
        elif first != named:
            notes.append(f'Several people are named; {r["assignee"]} is the one assigned.')
        r['minutes'] = min(r['minutes'], 100_000)
        if len(r['title']) < 2:
            r['title'] = f"Task {r['title']}"
        r['exists'] = _key(r['title']) in existing
        if r['exists']:
            notes.append('This project already has a task with this name.')
    return {'rows': rows, **about}


# ------------------------------------------------------------------ the approval ticket

def validate_import(db, d):
    from .work_rules import _int, _live_project
    project = _live_project(db, _int(d, 'project_id'))
    if not isinstance(d.get('source', ''), str) or len(d.get('source', '')) > 200:
        raise ValueError('Keep the file name under 200 characters.')
    rows = d.get('rows')
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError(f'Choose 1 to {MAX_ROWS} tasks to bring in.')
    people = {u.display_name or u.username for u in _people(db, project.id)}
    seen, links = set(), []
    for r in rows:
        if not isinstance(r, dict) or set(r) - ROW_FIELDS or type(r.get('row')) is not int or r['row'] in seen:
            raise ValueError('Read the file again before sending it.')
        title = r.get('title')
        if not isinstance(title, str) or not 2 <= len(title.strip()) <= 400:
            raise ValueError('Each task needs a name of 2 to 400 characters.')
        for field, limit in (('stage', 200), ('room', 80), ('trade', 80), ('start', 10), ('due', 10), ('assignee', 200)):
            if not isinstance(r.get(field, ''), str) or len(r.get(field, '')) > limit:
                raise ValueError(f'"{title}": the {field} is too long.')
        for field in ('start', 'due'):
            if r.get(field) and day_or_none(r[field]) is None:
                raise ValueError(f'"{title}": the {field} date is not a real date.')
        if r.get('start') and r.get('due') and r['start'] > r['due']:
            raise ValueError(f'"{title}": the due date is before the start date.')
        if r.get('assignee') and r['assignee'] not in people:
            raise ValueError(f'"{title}": {r["assignee"]} is not on this project.')
        if type(r.get('minutes', 0)) is not int or not 0 <= r.get('minutes', 0) <= 100_000 \
                or type(r.get('progress', 0)) is not int or not 0 <= r.get('progress', 0) <= 100:
            raise ValueError(f'"{title}": check the hours and the progress.')
        if r.get('parent') is not None and r['parent'] not in seen:
            raise ValueError(f'"{title}": its parent task has to come before it in the list.')
        seen.add(r['row'])
    for r in rows:
        after = r.get('after', [])
        if not isinstance(after, list) or len(after) > 20:
            raise ValueError(f'"{r["title"]}" can follow up to 20 tasks.')
        for l in after:
            if not isinstance(l, dict) or set(l) - {'row', 'link_type', 'lag_days'} or l.get('row') not in seen:
                raise ValueError(f'"{r["title"]}" follows a task that is not in this list.')
            check_link_terms(l.get('link_type', LINK_TYPES[0]), l.get('lag_days', 0))
            try:
                validate_new_link(links, l['row'], r['row'], 'hard')
            except ValueError as error:
                raise ValueError(f'"{r["title"]}": {error}') from error
            links.append({'predecessor_id': l['row'], 'successor_id': r['row'], 'kind': 'hard'})
    return project


def apply_import(db, d, actor, item):
    from .chart_of_accounts import local_today
    from .db import ApprovalTicket
    from .time_models import TaskEstimate
    from sqlalchemy import func
    pid = d['project_id']
    ticket = db.get(ApprovalTicket, item.ticket_id)
    stages = {_key(s.name): s.id for s in db.scalars(select(ProjectStage).where(ProjectStage.project_id == pid, ProjectStage.deleted_at.is_(None)))}
    position = db.scalar(select(func.max(ProjectStage.position)).where(ProjectStage.project_id == pid)) or 0
    ids = {}
    for r in d['rows']:
        name = (r.get('stage') or '').strip()
        if name and _key(name) not in stages:
            position += 1
            stage = ProjectStage(project_id=pid, name=name, position=position)      # hidden from the client until someone says otherwise
            db.add(stage)
            db.flush()
            stages[_key(name)] = stage.id
        done = r.get('progress', 0) >= 100
        task = Task(project_id=pid, title=r['title'].strip(), assignee=r.get('assignee', ''), start_date=r.get('start') or None, due_date=r.get('due') or '',
                    room=(r.get('room') or '').strip() or None, trade=(r.get('trade') or '').strip() or None, estimated_minutes=r.get('minutes') or None,
                    progress=r.get('progress', 0), status='done' if done else 'in_progress' if r.get('progress') else 'open',
                    completed_at=now() if done else None, created_by_id=ticket.submitter_id if ticket else None, updated_at=now())
        db.add(task)
        db.flush()
        ids[r['row']] = task.id
        db.add(TaskStructure(task_id=task.id, stage_id=stages.get(_key(name)) if name else None, start_date=r.get('start') or '',
                             parent_task_id=ids.get(r.get('parent'))))
        if r.get('minutes'):
            db.add(TaskEstimate(task_id=task.id, minutes=r['minutes'], updated_by=actor))
        db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type='task', entity_id=task.id, operation='create'))
    for r in d['rows']:
        for l in r.get('after', []):
            db.add(TaskLink(predecessor_id=ids[l['row']], successor_id=ids[r['row']], kind='hard', link_type=l.get('link_type', LINK_TYPES[0]),
                            lag_days=l.get('lag_days', 0), created_by=actor))
    db.flush()
    return 'project', pid


def import_text(d):
    """What an import will add, for the person approving it."""
    rows = [r for r in d.get('rows') or [] if isinstance(r, dict)]
    links = sum(len(r.get('after') or []) for r in rows)
    lines = [f"{len(rows)} task{'s' if len(rows) != 1 else ''}, {links} link{'s' if links != 1 else ''}"]
    for r in rows:
        dates = ' to '.join(schedule_core.words(r[k]) for k in ('start', 'due') if r.get(k))
        lines.append(f"{r.get('title')} ({', '.join(x for x in (r.get('stage'), dates or 'no dates', r.get('assignee') or 'nobody assigned') if x)})")
    return ' · '.join(lines)


CSV_HEADER = ['No', 'Task title', 'Stage', 'Room', 'Trade', 'Owner', 'Start date', 'Due date', 'Estimated hours', '% complete', 'Predecessors']


def export_rows(plan):
    """The plan as rows this module can read back, for editing in Excel."""
    number = {t['id']: i for i, t in enumerate(plan['tasks'], 1)}
    stages = {s['id']: s['name'] for s in plan['stages']}
    codes = {v: k for k, v in _CODES.items()}
    before = {}
    for l in plan['links']:
        if l['kind'] == 'hard':
            lag = f"{l['lag_days']:+d}" if l['lag_days'] else ''
            before.setdefault(l['successor_id'], []).append(f"{number[l['predecessor_id']]}{codes[l['link_type']]}{lag}")
    return [CSV_HEADER] + [[number[t['id']], t['title'], stages.get(t['stage_id'], ''), t['room'], t['trade'], t['assignee'], t['start'], t['due'],
                            f"{t['minutes'] / 60:g}" if t['minutes'] else '', t['progress'], '; '.join(before.get(t['id'], []))] for t in plan['tasks']]
