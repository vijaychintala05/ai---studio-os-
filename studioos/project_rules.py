"""Project-scoped conditions, weighted baselines and approved bulk edits."""

from datetime import timedelta
from sqlalchemy import select
from .db import Task, TicketRecordEvent
from .purchase_orders import line_out
from .project_delivery import (
    lock_project,
    source_query,
    validate_classify,
    persist,
    version_data,
    save_version,
    releases,
)
from .work_models import ProjectClassification, ProjectDeliveryVersion as V
from .work_rules_core import SUCCESSFUL_TASK_STATUSES
from .work_mgmt_models import ProjectMilestone, DrawingRevision
from .chart_of_accounts import local_today


def current(db, pid, kind):
    rows = db.scalars(select(V).where(V.project_id == pid, V.kind == kind).order_by(V.version))
    return {v.anchor: v for v in rows}


def bulk(db, d):
    pid = lock_project(db, d)
    records = d.get('records')
    if not isinstance(records, list) or not 1 <= len(records) <= 100 or not {'room_id', 'trade_id'} & d.keys():
        raise ValueError('Choose a room or trade and 1 to 100 records.')
    seen, changes = set(), []
    for ref in records:
        if (
            not isinstance(ref, dict)
            or set(ref) != {'source', 'source_id', 'revision'}
            or not isinstance(ref['source'], str)
            or type(ref['source_id']) is not int
        ):
            raise ValueError('Choose records from the directory.')
        key = ref['source'], ref['source_id']
        if key in seen:
            raise ValueError('Select each record once.')
        seen.add(key)
        old = db.scalar(
            select(ProjectClassification).where(
                ProjectClassification.source == key[0], ProjectClassification.source_id == key[1]
            )
        )
        rooms = old.room_ids if old else []
        whole = old.whole_project if old else False
        if 'room_id' in d:
            rooms, whole = ([d['room_id']] if d['room_id'] is not None else []), False
        changes.append(
            validate_classify(
                db,
                dict(
                    ref,
                    project_id=pid,
                    rooms=rooms,
                    whole_project=whole,
                    trade_id=d.get('trade_id', old.trade_id if old else None),
                ),
            )
        )
    return changes


def apply_bulk(db, d, item):
    for change in bulk(db, d):
        key = persist(db, ProjectClassification, change)
        db.add(
            TicketRecordEvent(
                ticket_id=item.ticket_id,
                item_id=item.id,
                entity_type='project_classification',
                entity_id=key,
                operation='update' if change[0] else 'create',
            )
        )
    return 'project', d['project_id']


def weights(db, d):
    pid = lock_project(db, d)
    w = d.get('weights')
    if (
        not isinstance(w, dict)
        or not w
        or any(type(v) is not int or v <= 0 for v in w.values())
        or sum(w.values()) != 10000
    ):
        raise ValueError('Enter positive weights totalling 100%.')
    active = {str(t.id) for t in db.scalars(source_query('task', pid)) if t.status != 'cancelled'}
    if not set(w) <= active:
        raise ValueError('Select existing, uncancelled project tasks.')
    return version_data(db, pid, 'weights', 0, d.get('revision'), dict(weights=w))


def weighted(plan, tasks):
    w = plan.snapshot['weights']
    by_id = {str(t.id): t for t in tasks if t.status != 'cancelled'}
    total = 0
    for key, bps in w.items():
        task = by_id.get(key)
        if not task:
            return dict(revision=plan.version, percent=None, weights=w)
        total += bps * (100 if task.status in SUCCESSFUL_TASK_STATUSES else min(99, max(0, task.progress or 0)))
    return dict(
        revision=plan.version, percent=100 if total == 1000000 else min(99.99, round(total / 10000, 2)), weights=w
    )


def facts(db, pid):
    return {
        'tasks': {
            t.id: (t.title, t.status in SUCCESSFUL_TASK_STATUSES) for t in db.scalars(source_query('task', pid))
        },
        'milestones': {
            m.id: (m.title, m.status == 'done')
            for m in db.scalars(select(ProjectMilestone).where(ProjectMilestone.project_id == pid))
        },
        'drawings': {
            r.id: (f'{r.drawing_no} {r.revision}', r.status == 'issued_gfc')
            for r in db.scalars(select(DrawingRevision).where(DrawingRevision.project_id == pid))
        },
        'decisions': {
            k: (v['title'], v['decision']['state'] == 'approved')
            for k, v in releases(db, pid).items()
            if v['decision']
        },
    }


def waiting(rule, options):
    return [
        options[k].get(i, ('Source unavailable', False))[0]
        for k in options
        for i in rule.get(k, [])
        if not options[k].get(i, (None, False))[1]
    ]


def rule(db, d, item=None):
    pid = lock_project(db, d)
    options = facts(db, pid)
    action = d.get('action')
    if action == 'create':
        title, days = d.get('title'), d.get('days')
        if (
            not isinstance(title, str)
            or not 1 <= len(title.strip()) <= 200
            or type(days) is not int
            or not 0 <= days <= 365
        ):
            raise ValueError('Enter a task title and 0 to 365 days.')
        spec = dict(title=title.strip(), days=days, state='active')
        for kind, available in options.items():
            ids = d.get(kind, [])
            if (
                not isinstance(ids, list)
                or any(type(i) is not (str if kind == 'decisions' else int) or i not in available for i in ids)
                or len(ids) != len(set(ids))
            ):
                raise ValueError('Choose each condition once from this project.')
            spec[kind] = ids
        if not 1 <= sum(len(spec[k]) for k in options) <= 50:
            raise ValueError('Choose 1 to 50 conditions.')
        if type(d.get('automatic', False)) is not bool:
            raise ValueError('Choose manual or automatic follow-up.')
        if d.get('automatic'):
            if not spec['tasks'] or not db.scalar(
                select(Task.id).where(
                    Task.id.in_(spec['tasks']),
                    Task.project_id == pid,
                    Task.workflow_id.is_not(None),
                    Task.status.not_in(SUCCESSFUL_TASK_STATUSES),
                )
            ):
                raise ValueError('Select an unfinished workflow task to trigger the rule.')
            spec['automatic'] = True
        if item:
            return save_version(
                db, item, dict(project_id=pid, kind='rule', anchor=item.id, version=1, snapshot=spec)
            )
        return
    key = d.get('id')
    v = current(db, pid, 'rule').get(key) if type(key) is int else None
    if not v or v.version != d.get('revision'):
        raise ValueError('Rule changed. Reload this project.')
    spec = dict(v.snapshot)
    if action not in {'active': ('pause', 'run'), 'paused': ('resume',), 'done': ()}[spec['state']]:
        raise ValueError('This action is unavailable for the current rule.')
    if action == 'run':
        if waiting(spec, options):
            raise ValueError('A condition is still outstanding. Check the project rule.')
        if item:
            child = Task(
                project_id=pid,
                title=spec['title'],
                due_date=(local_today() + timedelta(days=spec['days'])).isoformat(),
            )
            db.add(child)
            db.flush()
            spec.update(child=child.id, state='done')
            db.add(
                TicketRecordEvent(
                    ticket_id=item.ticket_id,
                    item_id=item.id,
                    entity_type='task',
                    entity_id=child.id,
                    operation='create',
                )
            )
    else:
        spec['state'] = 'paused' if action == 'pause' else 'active'
    if item:
        return save_version(db, item, version_data(db, pid, 'rule', key, v.version, spec))


def describe(db, pid, out):
    options = facts(db, pid)
    out['conditions'] = options
    out['service'] = service_history(db, pid)
    history = {}
    for v in db.scalars(select(V).where(V.project_id == pid, V.kind == 'rule').order_by(V.id)):
        history.setdefault(v.anchor, []).append(
            dict(state=v.snapshot['state'], at=v.created_at.isoformat(), ticket=v.ticket_id)
        )
    out['rules'] = [
        dict(**v.snapshot, id=k, revision=v.version, waiting=waiting(v.snapshot, options), history=history[k])
        for k, v in current(db, pid, 'rule').items()
    ]


def acceptance(db, d):
    pid = lock_project(db, d)
    kind, key, version = d.get('kind'), d.get('anchor'), d.get('version')
    if kind not in ('variation', 'handover') or type(key) is not int or type(version) is not int:
        raise ValueError('Choose a handover or scope review.')
    row = current(db, pid, kind).get(key)
    if not row or row.version != version:
        raise ValueError('A newer version needs review.')
    refs = d.get('references')
    expected = (
        [doc['reference'] for doc in row.snapshot['documents']]
        if kind == 'handover'
        else [row.snapshot.get('reference')]
    )
    if refs != expected or not all(expected):
        raise ValueError('Use the exact client files linked to this version.')
    available = releases(db, pid)
    evidence = {}
    for ref in refs:
        decision = available.get(ref, {}).get('decision')
        if not decision or decision['state'] != 'approved':
            raise ValueError('Each current file needs explicit client approval.')
        evidence[ref] = decision
    last = current(db, pid, 'acceptance').get(row.id)
    if last and last.snapshot['evidence'] == evidence:
        raise ValueError('This decision was already recorded.')
    return version_data(db, pid, 'acceptance', row.id, last.version if last else 0, dict(evidence=evidence))


def acceptance_states(db, pid, output):
    available = output['tasks']['released']
    versions = {
        (v.kind, v.anchor, v.version): v.id
        for v in db.scalars(select(V).where(V.project_id == pid, V.kind.in_(['handover', 'variation'])))
    }
    accepted = current(db, pid, 'acceptance')
    for kind, rows in [
        ('handover', output['tasks']['packs']),
        ('variation', output.get('money', {}).get('variations', [])),
    ]:
        for row in rows:
            last = accepted.get(versions.get((kind, row.get('task_id', 0), row['version'])))
            if last:
                evidence = last.snapshot['evidence']
                row['acceptance'] = dict(
                    current=all(available.get(k, {}).get('decision') == v for k, v in evidence.items()),
                    ticket=last.ticket_id,
                    evidence=evidence,
                )


def on_completion(db, task, item):
    if not task.project_id:
        return
    pid = task.project_id
    db.flush()
    lock_project(db, dict(project_id=pid))
    candidates = [
        v
        for v in current(db, pid, 'rule').values()
        if v.snapshot.get('automatic') and v.snapshot['state'] == 'active' and task.id in v.snapshot['tasks']
    ]
    if not candidates:
        return
    options = facts(db, pid)
    for v in candidates:
        if not waiting(v.snapshot, options):
            rule(db, dict(project_id=pid, id=v.anchor, action='run', revision=v.version), item)


def clock_for(db, tasks, today=None):
    """One studio calendar per batch, excluding today while it is in progress."""
    from .chart_of_accounts import local_date
    from .people_rules import holidays_for
    from .time_rules import week_off

    today = today or local_today()
    first = min(local_date(t.created_at) for t in tasks)
    holidays = {
        h.holiday_date: (0.5 if h.half_day else 0) for h in holidays_for(db, first.isoformat(), today.isoformat())
    }
    off = week_off(db)
    cumulative = {today: 0}
    cursor = today
    while cursor > first:
        prev = cursor - timedelta(days=1)
        cumulative[prev] = cumulative[cursor] + (0 if prev.weekday() in off else holidays.get(prev.isoformat(), 1))
        cursor = prev
    return lambda stamp: cumulative.get(local_date(stamp), 0)


def order_lines(db, pid):
    from .db import FinancePurchaseOrder as PO, FinanceGoodsReceipt as Receipt, FinanceReversal
    from .po_models import PoLine
    from sqlalchemy import func

    receipts = dict(
        db.execute(
            select(Receipt.po_id, func.count(Receipt.id))
            .join(PO, PO.id == Receipt.po_id)
            .outerjoin(FinanceReversal, FinanceReversal.original_journal_id == Receipt.journal_id)
            .where(PO.project_id == pid, FinanceReversal.id.is_(None))
            .group_by(Receipt.po_id)
        ).all()
    )
    return {
        line.id: dict(
            number=po.po_number, item=line.item, qty=line_out(line)['qty'], status=po.status, receipts=receipts.get(po.id, 0)
        )
        for line, po in db.execute(select(PoLine, PO).join(PO, PO.id == PoLine.po_id).where(PO.project_id == pid))
    }


def match_order(db, d):
    pid = lock_project(db, d)
    tid, line = d.get('task_id'), d.get('line')
    if type(tid) is not int or type(line) is not int:
        raise ValueError('Select a material and an order line.')
    task = db.scalar(source_query('task', pid).where(Task.id == tid, Task.task_type == 'selection'))
    ref = (task.type_fields or {}).get('release_key') if task else None
    decision = releases(db, pid).get(ref, {}).get('decision')
    order = order_lines(db, pid).get(line)
    if not decision or decision['state'] != 'approved' or ref != d.get('reference'):
        raise ValueError('Review the latest client approval before matching this order.')
    if not order or order['status'] != 'approved':
        raise ValueError('Choose an approved purchase order line in this project.')
    if any(v.anchor != tid and v.snapshot['line'] == line for v in current(db, pid, 'match').values()):
        raise ValueError('This order line already belongs to a selection.')
    return version_data(
        db, pid, 'match', tid, d.get('revision'), dict(line=line, reference=ref, decision=decision)
    )


SERVICE_STEPS = {
    'received': ['assessing'],
    'assessing': ['assigned', 'declined'],
    'assigned': ['awaiting_confirmation', 'assessing'],
    'awaiting_confirmation': ['resolved', 'assigned'],
    'resolved': ['assessing'],
    'declined': ['assessing'],
}


def service_history(db, pid):
    history = {}
    for v in db.scalars(select(V).where(V.project_id == pid, V.kind == 'service').order_by(V.version)):
        history.setdefault(v.anchor, []).append(
            dict(**v.snapshot, revision=v.version, at=v.created_at.isoformat(), ticket=v.ticket_id)
        )
    return {'history': history, 'steps': SERVICE_STEPS}


def service(db, d):
    pid = lock_project(db, d)
    tid = d.get('task_id')
    if type(tid) is not int or not db.scalar(
        source_query('task', pid).where(Task.id == tid, Task.task_type == 'service_case')
    ):
        raise ValueError('Choose a service case in this project.')
    last = current(db, pid, 'service').get(tid)
    previous = last.snapshot['stage'] if last else 'received'
    stage = d.get('stage')
    if stage not in SERVICE_STEPS[previous]:
        raise ValueError('Choose a valid next service step.')
    note = d.get('note')
    if not isinstance(note, str) or not 3 <= len(note.strip()) <= 500:
        raise ValueError('Give a reason, visit note or confirmation reference (3 to 500 characters).')
    return version_data(db, pid, 'service', tid, d.get('revision'), dict(stage=stage, note=note.strip()))
