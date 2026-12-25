"""Project schedules on the database: reads for the Schedule page, and moving linked tasks through one approval.

The sums live in schedule_core.py. A move is always one ticket item (work_reschedule) that lists every task and both of its
dates, so the person approving sees everything that changes. It is worked out again when it is saved: if a date changed since,
the move is refused and has to be previewed again.
"""
from __future__ import annotations

from sqlalchemy import select

from . import schedule_core as core
from .db import Project, Task, TicketRecordEvent, now
from .time_rules import holiday_dates, studio_today, week_off
from .work_models import ProjectBaseline, ProjectScheduleSetting, ProjectStage, TaskStructure
from .work_rules_core import CLOSED_TASK_STATUSES

MAX_MOVES = 500
STALE = 'The plan changed after this move was prepared. Open the schedule and preview the move again.'


def calendar(db):
    return core.Calendar(week_off(db), holiday_dates(db))


def load(db, project_id):
    """(rows, tasks, structures, links, {child: parent}) of a project's tasks that are not deleted."""
    from .work_rules import active_links
    found = db.execute(select(Task, TaskStructure).outerjoin(TaskStructure, TaskStructure.task_id == Task.id)
                       .where(Task.project_id == project_id, Task.deleted_at.is_(None)).order_by(Task.id)).all()
    rows = {t.id: t for t, _ in found}
    places = {t.id: s for t, s in found if s is not None}
    tasks = [{'id': t.id, 'title': t.title, 'start': t.start_date or (s.start_date if s else '') or '', 'due': t.due_date or '',
              'status': t.status or 'open', 'progress': t.progress or 0} for t, s in found]
    parents = {i: s.parent_task_id for i, s in places.items() if s.parent_task_id in rows}
    return rows, tasks, places, active_links(db, set(rows)), parents


# ------------------------------------------------------------------ moving tasks

def preview(db, project_id, changes, keep_gaps=False):
    """What moves with these changes, checked against every link. changes: {task_id: {'start','due'}}; nothing is written."""
    rows, tasks, _, links, parents = load(db, project_id)
    cal = calendar(db)
    for tid in changes:
        if tid in rows and rows[tid].status in CLOSED_TASK_STATUSES:
            raise ValueError(f'"{rows[tid].title}" is finished, so its dates stay as they are.')
    result = core.reschedule(tasks, links, {i: (c.get('start') or '', c.get('due') or '') for i, c in changes.items()}, cal,
                             today=studio_today(), parents=parents, keep_gaps=bool(keep_gaps))
    if len(result['moves']) > MAX_MOVES:
        raise ValueError(f'This would move more than {MAX_MOVES} tasks. Move them in smaller groups.')
    after = core.with_moves(tasks, result['moves'])
    already = {(b['before_id'], b['task_id']): b['days'] for b in core.broken_links(tasks, links, cal)}
    clash = [b for b in core.broken_links(after, links, cal)      # a date that did not fit before may stay, but not get worse
             if b['task_id'] in changes and b['days'] > already.get((b['before_id'], b['task_id']), 0)]
    if clash:
        raise ValueError(clash[0]['text'] + ' Choose a later date, or change the link first.')
    project = db.get(Project, project_id)
    end = core.day(project.end_date)
    finish = core.day(result['finish_after'])
    if end and finish and finish > end:
        result['warnings'].insert(0, f'The work would then finish on {core.words(finish)}, after the project\'s finish date {core.words(end)}.')
    return result


def _moves(d):
    moves = d.get('moves')
    if not isinstance(moves, list) or not 1 <= len(moves) <= MAX_MOVES:
        raise ValueError('Choose the tasks to move.')
    seen = set()
    for m in moves:
        if not isinstance(m, dict) or set(m) - {'id', 'title', 'from_start', 'from_due', 'start', 'due', 'chosen', 'days'} \
                or type(m.get('id')) is not int or m['id'] in seen \
                or any(not isinstance(m.get(k, ''), str) for k in ('from_start', 'from_due', 'start', 'due')):
            raise ValueError('Preview the move again before sending it.')
        seen.add(m['id'])
    return moves


def validate_reschedule(db, d):
    from .work_rules import _int, _live_project
    project = _live_project(db, _int(d, 'project_id'))
    moves = _moves(d)
    if not isinstance(d.get('reason', ''), str) or len(d.get('reason', '')) > 500:
        raise ValueError('Keep the reason under 500 characters.')
    if type(d.get('keep_gaps', False)) is not bool:
        raise ValueError('Preview the move again before sending it.')
    chosen = {m['id']: {'start': m['start'], 'due': m['due']} for m in moves if m.get('chosen') is True}
    if not chosen:
        raise ValueError('Choose the tasks to move.')
    result = preview(db, project.id, chosen, d.get('keep_gaps', False))
    dates = lambda rows: {m['id']: (m.get('from_start', ''), m.get('from_due', ''), m['start'], m['due']) for m in rows}
    if dates(result['moves']) != dates(moves):
        raise ValueError(STALE)
    return project


def apply_reschedule(db, d, item):
    moves = _moves(d)
    ids = [m['id'] for m in moves]
    rows = {t.id: t for t in db.scalars(select(Task).where(Task.id.in_(ids)).order_by(Task.id).with_for_update()
                                        .execution_options(populate_existing=True))}
    for m in moves:
        t = rows[m['id']]
        if not _changes(m):
            continue
        t.start_date, t.due_date = m['start'] or None, m['due']
        t.revision_no, t.updated_at = (t.revision_no or 1) + 1, now()
        place = db.get(TaskStructure, t.id)
        if place is not None:
            place.start_date = m['start']       # one start date: the task and its place in the plan agree
        elif m['start']:
            db.add(TaskStructure(task_id=t.id, start_date=m['start']))
        db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type='task', entity_id=t.id, operation='update'))
    db.flush()
    return 'project', d['project_id']


def _changes(m):
    return (m.get('from_start') or '', m.get('from_due') or '') != (m.get('start') or '', m.get('due') or '')


def moves_text(moves):
    """The moves as one readable line each, for the person approving."""
    def dates(start, due):
        return f'{core.words(start)} to {core.words(due)}' if start and due and start != due else core.words(due or start)
    return ' · '.join(f"{m.get('title')}: {dates(m.get('from_start'), m.get('from_due'))} → {dates(m.get('start'), m.get('due'))}"
                      for m in moves if isinstance(m, dict) and _changes(m))


LINK_WORDS = {'finish_to_start': 'The second starts when the first finishes', 'start_to_start': 'The second starts when the first starts',
              'finish_to_finish': 'The second finishes when the first finishes', 'start_to_finish': 'The second finishes when the first starts'}


def ticket_display(db, kind, d):
    """What the person approving reads in place of ids and lists."""
    if kind == 'work_link':
        names = {f: db.get(Task, d[f]) for f in ('predecessor_id', 'successor_id') if type(d.get(f)) is int}
        out = {f: t.title for f, t in names.items() if t is not None}
        if d.get('link_type') in LINK_WORDS:
            out['link_type'] = LINK_WORDS[d['link_type']]
        return out
    project = db.get(Project, d.get('project_id')) if type(d.get('project_id')) is int else None
    out = {'project_id': project.name} if project else {}
    if kind == 'work_reschedule' and isinstance(d.get('moves'), list):
        out['moves'] = moves_text(d['moves'])
    if kind == 'work_import':
        from .schedule_import import import_text
        out['rows'] = import_text(d)
    return out


def update_warnings(db, data):
    """Plain warnings on a waiting task change whose new dates do not fit the plan around it."""
    task = db.get(Task, data.get('id')) if type(data.get('id')) is int else None
    if task is None or task.project_id is None or not {'start_date', 'due_date'} & set(data):
        return []
    _, tasks, _, links, _ = load(db, task.project_id)
    cal = calendar(db)
    already = {(b['before_id'], b['task_id']) for b in core.broken_links(tasks, links, cal)}
    for t in tasks:
        if t['id'] == task.id:
            t.update({k: data[f] or '' for k, f in (('start', 'start_date'), ('due', 'due_date')) if f in data})
    new = [b for b in core.broken_links(tasks, links, cal)
           if task.id in (b['before_id'], b['task_id']) and (b['before_id'], b['task_id']) not in already]
    return [b['text'] for b in new[:5]]


# ------------------------------------------------------------------ the Schedule page

def _person_names(db):
    """How to show a task's owner: the person's name, whichever way it was typed."""
    from .access import person_keys
    from .db import User
    names = {}
    for u in db.scalars(select(User).order_by(User.active, User.id)):
        names.update(dict.fromkeys(person_keys(u), u.display_name or u.username))
    return lambda typed: names.get((typed or '').strip().lower(), typed or '')


def baselines(db, project_id):
    return db.scalars(select(ProjectBaseline).where(ProjectBaseline.project_id == project_id).order_by(ProjectBaseline.id.desc())).all()


def client_sees_schedule(db, project_id):
    row = db.get(ProjectScheduleSetting, project_id)
    return bool(row and row.client_schedule)


def schedule(db, project_id, baseline_id=None):
    project = db.get(Project, project_id)
    rows, tasks, places, links, parents = load(db, project_id)
    cal, today = calendar(db), studio_today()
    frozen = baselines(db, project_id)
    base = next((b for b in frozen if b.id == baseline_id), None) if baseline_id else (frozen[0] if frozen else None)
    if baseline_id and base is None:
        raise ValueError('That baseline does not belong to this project.')
    old = (base.data or {}) if base else {}
    problem = ''
    try:
        spare = core.spare_days(tasks, links, cal)
        ends, last = core.forecast(tasks, links, cal, today)
    except ValueError as error:       # an old loop in the links must not hide the plan
        spare, ends, last, problem = {}, {}, None, str(error)
    broken = core.broken_links(tasks, links, cal)
    stages = db.scalars(select(ProjectStage).where(ProjectStage.project_id == project_id, ProjectStage.deleted_at.is_(None))
                        .order_by(ProjectStage.position, ProjectStage.id)).all()
    planned, name = core.finish(tasks), _person_names(db)
    frozen_ends = [d for d in (core.day(v.get('due_date')) for k, v in old.items() if not k.startswith('_') and isinstance(v, dict)) if d]
    out = []
    for t in tasks:
        row, place, was = rows[t['id']], places.get(t['id']), old.get(str(t['id']))
        closed = core.is_closed(t)
        due = core.day(t['due'])
        late = not closed and due is not None and due < today
        if late:
            spare[t['id']] = None                    # a late task has no days left to spare
        out.append({
            **t, 'closed': closed, 'assignee': name(row.assignee), 'room': row.room or '', 'trade': row.trade or '',
            'minutes': row.estimated_minutes or 0, 'stage_id': place.stage_id if place else None, 'parent_id': parents.get(t['id']),
            'client_visible': bool(place and place.client_visible), 'late': late,
            'spare': spare.get(t['id']), 'critical': spare.get(t['id']) == 0,
            'expected': ends[t['id']].isoformat() if t['id'] in ends else '',
            'baseline': {'start': was.get('start_date') or '', 'due': was.get('due_date') or ''} if was else None, 'slip': core.slips(was, t)})
    end = core.day(project.end_date)
    return {
        'project': {'id': project.id, 'name': project.name, 'end_date': project.end_date or ''}, 'today': today.isoformat(),
        'off_weekdays': sorted(cal.off), 'holidays': [h.isoformat() for h in cal.holidays],
        'stages': [{'id': s.id, 'name': s.name, 'client_visible': s.client_visible} for s in stages],
        'tasks': out, 'links': [l for l in links if l['predecessor_id'] in rows and l['successor_id'] in rows],
        'broken': [{'task_id': b['task_id'], 'before_id': b['before_id'], 'text': b['text']} for b in broken], 'problem': problem,
        'finish': {'planned': planned.isoformat() if planned else '', 'expected': last.isoformat() if last else '',
                   'late_days': cal.gap(end, last) if end and last and last > end else 0,
                   'baseline': max(frozen_ends).isoformat() if frozen_ends else ''},
        'baselines': [{'id': b.id, 'label': b.label or 'Baseline', 'frozen_at': b.frozen_at.isoformat(), 'by': b.frozen_by} for b in frozen],
        'baseline_id': base.id if base else None, 'client_schedule': client_sees_schedule(db, project_id),
    }


def client_schedule(db, project_id):
    """What the project's client may see: only the stages and tasks marked for the client, their dates and whether they are done.
    No names, notes, hours, money or internal wording. None when the schedule is not shared."""
    if not client_sees_schedule(db, project_id):
        return None
    _, tasks, places, _, _ = load(db, project_id)
    by_stage = {}
    for t in tasks:
        place = places.get(t['id'])
        if t['status'] in CLOSED_TASK_STATUSES and t['status'] not in core.SUCCESSFUL_TASK_STATUSES:
            continue                                                       # cancelled work is not part of the plan
        by_stage.setdefault(place.stage_id if place else None, []).append((t, bool(place and place.client_visible)))

    def state(group):
        if group and all(core.is_closed(t) for t in group):
            return 'done'
        return 'under_way' if any(core.is_closed(t) or core.is_started(t) for t in group) else 'planned'

    def item(t):
        return {'title': t['title'], 'start': t['start'], 'due': t['due'], 'state': state([t])}
    out = []
    for s in db.scalars(select(ProjectStage).where(ProjectStage.project_id == project_id, ProjectStage.deleted_at.is_(None))
                        .order_by(ProjectStage.position, ProjectStage.id)):
        group = by_stage.pop(s.id, [])
        shown = [t for t, visible in group if visible]
        if not s.client_visible:
            by_stage.setdefault(None, []).extend((t, True) for t in shown)
            continue
        whole = [t for t, _ in group]
        spans = [x for x in (core.span(t) for t in whole) if x]
        out.append({'name': s.name, 'start': min(x[0] for x in spans).isoformat() if spans else '',
                    'due': max(x[1] for x in spans).isoformat() if spans else '', 'state': state(whole),
                    'items': [item(t) for t in sorted(shown, key=lambda t: (t['due'] or '9999', t['id']))]})
    loose = [t for t, visible in by_stage.get(None, []) if visible]
    if loose:
        out.append({'name': 'Other work', 'start': '', 'due': '', 'state': state(loose),
                    'items': [item(t) for t in sorted(loose, key=lambda t: (t['due'] or '9999', t['id']))]})
    return out


# ------------------------------------------------------------------ planned against actual

def performance(db, project_id, baseline_id=None):
    """Hours planned and logged on each task, and the work done against the work planned by today, with its value.
    Planned dates come from the chosen (or latest) baseline when there is one, so moving a plan does not hide a delay."""
    from sqlalchemy import func
    from .budget_rules import actuals
    from .project_budget import effective_budget_paise
    from .time_models import TimeEntry
    project = db.get(Project, project_id)
    rows, tasks, places, _, parents = load(db, project_id)
    frozen = baselines(db, project_id)
    base = next((b for b in frozen if b.id == baseline_id), None) if baseline_id else (frozen[0] if frozen else None)
    if baseline_id and base is None:
        raise ValueError('That baseline does not belong to this project.')
    old = (base.data or {}) if base else {}
    logged = {'approved': {}, 'submitted': {}}
    for tid, status, minutes in db.execute(select(TimeEntry.task_id, TimeEntry.status, func.sum(TimeEntry.minutes)).where(
            TimeEntry.task_id.in_(list(rows) or [-1]), TimeEntry.status.in_(('approved', 'submitted')))
            .group_by(TimeEntry.task_id, TimeEntry.status)):
        logged[status][tid] = int(minutes or 0)
    names = {s.id: s.name for s in db.scalars(select(ProjectStage).where(ProjectStage.project_id == project_id))}
    counted = core.leaves(tasks, parents)
    shares = core.progress_shares([
        {'start': (old.get(str(t['id'])) or {}).get('start_date') or t['start'], 'due': (old.get(str(t['id'])) or {}).get('due_date') or t['due'],
         'minutes': rows[t['id']].estimated_minutes or 0, 'done': 100 if core.is_closed(t) else t['progress']} for t in counted],
        calendar(db), studio_today())
    lines, name = [], _person_names(db)
    for t in tasks:
        plan, spent, waiting = rows[t['id']].estimated_minutes or 0, logged['approved'].get(t['id'], 0), logged['submitted'].get(t['id'], 0)
        if plan or spent or waiting:
            place = places.get(t['id'])
            lines.append({'id': t['id'], 'title': t['title'], 'stage': names.get(place.stage_id if place else None, ''),
                          'assignee': name(rows[t['id']].assignee), 'progress': 100 if core.is_closed(t) else t['progress'],
                          'planned_minutes': plan, 'actual_minutes': spent, 'waiting_minutes': waiting,
                          'over_minutes': max(0, spent - plan) if plan else 0})
    lines.sort(key=lambda r: (-r['over_minutes'], -r['actual_minutes'], r['id']))
    budget = effective_budget_paise(project)
    value = None
    if shares and budget:
        value = {'budget_paise': budget, **core.earned_value(budget, actuals(db, project_id)['project'], shares['planned_bps'], shares['done_bps'])}
    return {'tasks': lines, 'planned_minutes': sum(r['planned_minutes'] for r in lines), 'actual_minutes': sum(r['actual_minutes'] for r in lines),
            'waiting_minutes': sum(r['waiting_minutes'] for r in lines), 'unestimated': sum(1 for t in counted if not rows[t['id']].estimated_minutes),
            'shares': shares, 'value': value, 'baseline': {'id': base.id, 'label': base.label or 'Baseline'} if base else None}


# ------------------------------------------------------------------ who is busy, week by week

def workload(db, user, weeks_ahead=6, first=None):
    """Every working person's planned hours against the hours they can work, week by week, over the projects this user may see."""
    import datetime as dt
    from .access import person_keys, visible_project_ids
    from .db import User
    from .people_rules import current_job, daily_minutes_of
    from .roles import WORK_ROLES
    from .time_models import TaskEstimate
    from .time_rules import leave_dates
    today = studio_today()
    monday = core.week_start(first or today)
    weeks = [monday + dt.timedelta(days=7 * i) for i in range(weeks_ahead)]
    allowed = visible_project_ids(db, user)
    query = select(Task, Project.name).join(Project, Project.id == Task.project_id).where(
        Task.deleted_at.is_(None), Project.deleted_at.is_(None), Task.status.notin_(CLOSED_TASK_STATUSES))
    if allowed is not None:
        query = query.where(Task.project_id.in_(allowed or {-1}))
    found = db.execute(query.order_by(Task.due_date, Task.id)).all()
    estimates = dict(db.execute(select(TaskEstimate.task_id, TaskEstimate.minutes)).all())
    with_hours = {t.id for t, _ in found if t.estimated_minutes or estimates.get(t.id)}
    parents = {parent for child, parent in db.execute(select(TaskStructure.task_id, TaskStructure.parent_task_id).where(
        TaskStructure.parent_task_id.is_not(None))) if child in with_hours}
    by_name, unassigned = {}, []
    for t, project in found:
        # When the subtasks carry their own hours, their parent's are not counted a second time.
        line = {'id': t.id, 'title': t.title, 'project_id': t.project_id, 'project': project, 'start': t.start_date or '', 'due': t.due_date or '',
                'minutes': 0 if t.id in parents else t.estimated_minutes or estimates.get(t.id) or 0, 'assignee': t.assignee or ''}
        if (t.assignee or '').strip():
            by_name.setdefault(t.assignee.strip().lower(), []).append(line)
        else:
            unassigned.append(line)
    people = []
    for person in db.scalars(select(User).where(User.active.is_(True), User.role.in_(WORK_ROLES)).order_by(User.display_name, User.username)):
        mine = [line for key in sorted(person_keys(person)) for line in by_name.get(key, [])]
        cal = core.Calendar(week_off(db), holiday_dates(db, person.id))
        daily = daily_minutes_of(db, current_job(db, person))
        sums = core.person_weeks(mine, weeks, daily_minutes=daily, cal=cal, leave_days=leave_dates(db, person.id), today=today)
        people.append({'id': person.id, 'name': person.display_name or person.username, 'role': person.role, 'daily_minutes': daily,
                       'open_tasks': len(mine), **sums})
    used = {i for p in people for w in p['weeks'] for i in (t['id'] for t in w['tasks'])} | \
           {i for p in people for k in ('late', 'unestimated', 'undated') for i in p[k]}
    return {'today': today.isoformat(), 'weeks': [w.isoformat() for w in weeks], 'people': people,
            'tasks': {line['id']: line for lines in by_name.values() for line in lines if line['id'] in used},
            'unassigned': unassigned[:200], 'unassigned_count': len(unassigned)}


# ------------------------------------------------------------------ milestones that follow a stage

def stage_progress(db, project_id):
    """{stage_id: {'progress_pct','status','finish','expected_finish'}} from the tasks in each stage, for milestones that follow one."""
    _, tasks, places, links, parents = load(db, project_id)
    try:
        ends, _ = core.forecast(tasks, links, calendar(db), studio_today())
    except ValueError:
        ends = {}
    by_stage = {}
    for t in core.leaves(tasks, parents):
        place = places.get(t['id'])
        if place is not None and place.stage_id:
            by_stage.setdefault(place.stage_id, []).append(t)
    out = {}
    for sid, group in by_stage.items():
        done = [100 if core.is_closed(t) else t['progress'] for t in group]
        finish, expected = core.finish(group), max((ends[t['id']] for t in group if t['id'] in ends), default=None)
        out[sid] = {'progress_pct': sum(done) // len(done),
                    'status': 'done' if all(core.is_closed(t) for t in group) else 'in_progress' if any(done) or any(core.is_started(t) for t in group) else 'planned',
                    'finish': finish.isoformat() if finish else '', 'expected_finish': expected.isoformat() if expected else ''}
    return out
