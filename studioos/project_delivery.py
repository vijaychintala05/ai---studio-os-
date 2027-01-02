"""Directory, evidence links and project delivery summaries. Mutations use approved work tickets."""
import re

from sqlalchemy import select

from .db import FlexibleRecord, Project, SiteReport, Task
from .work_models import ProjectArea, ProjectClassification
from .work_mgmt_models import DrawingRevision, ProjectRfi, BoqItem
from .work_rules_core import CLOSED_TASK_STATUSES, SNAG_CLOSED_STATUSES

SOURCES = {'task': Task, 'snag': FlexibleRecord, 'drawing': DrawingRevision,
           'question': ProjectRfi, 'report': SiteReport, 'quantity': BoqItem}


def source_query(kind, pid):
    model = SOURCES[kind]
    query = select(model).where(model.project_id == pid)
    if hasattr(model, 'deleted_at'):
        query = query.where(model.deleted_at.is_(None))
    if kind == 'snag':
        query = query.where(model.record_type == 'work_issue')
    return query


def source_detail(kind, row):
    if kind == 'task':
        return row.title, row.status not in CLOSED_TASK_STATUSES
    if kind == 'snag':
        data = row.data or {}
        return data.get('title') or 'Snag', str(data.get('issue_status', '')).lower() not in SNAG_CLOSED_STATUSES
    if kind == 'drawing':
        return f'{row.drawing_no} · {row.revision} · {row.title}', row.status == 'revision_requested'
    if kind == 'question':
        return row.title, row.status == 'open'
    if kind == 'quantity':
        return row.description, row.completed_qty < row.planned_qty
    return f'{row.report_date or ""} · {(row.note or "")[:100]}', False


def directory(db, pid, tasks):
    areas = {a.id: a for a in db.scalars(select(ProjectArea).where(ProjectArea.project_id == pid)
                                         .order_by(ProjectArea.kind, ProjectArea.zone, ProjectArea.name))}
    links = {(c.source, c.source_id): c for c in db.scalars(select(ProjectClassification).where(
        ProjectClassification.project_id == pid))}
    sources = []
    for kind in SOURCES:
        for row in tasks if kind == 'task' else db.scalars(source_query(kind, pid)):
            label, unresolved = source_detail(kind, row)
            link = links.get((kind, row.id))
            sources.append(dict(source=kind, id=row.id, label=label, unresolved=unresolved,
                                revision=link.revision if link else 0, trade_id=link.trade_id if link else None,
                                rooms=link.room_ids if link else [], whole_project=link.whole_project if link else False))
    return [dict(id=a.id, kind=a.kind, zone=a.zone, name=a.name, archived=a.archived, revision=a.revision)
            for a in areas.values()], sources


def lock_project(db, data):
    pid = data.get('project_id')
    if type(pid) is not int or not db.scalar(select(Project.id).where(
            Project.id == pid, Project.deleted_at.is_(None)).with_for_update()):
        raise ValueError('Choose an available project.')
    return pid


def validate_area(db, data):
    pid = lock_project(db, data)
    kind = data.get('kind')
    if kind not in ('room', 'trade') or type(data.get('archived', False)) is not bool:
        raise ValueError('Choose room or trade and a valid archive state.')
    for key in ('name', 'zone'):
        if not isinstance(data.get(key, ''), str) or len(data.get(key, '')) > 80:
            raise ValueError('Use up to 80 characters for each name.')
    name, zone = data.get('name', '').strip(), data.get('zone', '').strip()
    if not name or (kind == 'trade' and zone):
        raise ValueError('Enter a name. Only rooms can have a floor or zone.')
    normalized = '|'.join(' '.join(s.casefold().split()) for s in (zone, name))
    if len(normalized) > 300:
        raise ValueError('Shorten the name or floor.')
    row = None
    if 'id' in data:
        if type(data['id']) is not int:
            raise ValueError('Choose a saved entry.')
        row = db.get(ProjectArea, data['id'], populate_existing=True)
        if not row or row.project_id != pid or row.kind != kind or row.revision != data.get('revision'):
            raise ValueError('This entry changed. Reload the project before editing.')
        if data.get('archived'):
            for link in db.scalars(select(ProjectClassification).where(ProjectClassification.project_id == pid)):
                if row.id in link.room_ids or row.id == link.trade_id:
                    item = db.scalar(source_query(link.source, pid).where(SOURCES[link.source].id == link.source_id))
                    if item and source_detail(link.source, item)[1]:
                        raise ValueError('Resolve or reassign open work before archiving.')
    elif data.get('archived'):
        raise ValueError('Choose an existing entry to archive.')
    if kind == 'trade' and (row is None or row.normalized != normalized):      # a new or renamed trade comes from the firm's list
        from .trade_list import firm_trades, listed
        if firm_trades(db):
            if listed(db, name) is None:
                raise ValueError('Choose a trade from the firm\'s trade list. The owner adds trades in Settings > All settings.')
            name = listed(db, name)
    if db.scalar(select(ProjectArea.id).where(ProjectArea.project_id == pid, ProjectArea.kind == kind,
            ProjectArea.normalized == normalized, ProjectArea.id != (row.id if row else -1))):
        raise ValueError('This entry already exists. Check the floor and archived entries.')
    return row, dict(kind=kind, project_id=pid, name=name, zone=zone, normalized=normalized,
                     archived=data.get('archived', False))


def validate_classify(db, data):
    pid = lock_project(db, data)
    kind, sid = data.get('source'), data.get('source_id')
    if not isinstance(kind, str) or kind not in SOURCES or type(sid) is not int or not db.scalar(
            source_query(kind, pid).where(SOURCES[kind].id == sid)):
        raise ValueError('Choose a record from this project.')
    link = db.scalar(select(ProjectClassification).where(ProjectClassification.source == kind,
                     ProjectClassification.source_id == sid).execution_options(populate_existing=True))
    if (link and link.project_id != pid) or data.get('revision') != (link.revision if link else 0):
        raise ValueError('Classification changed. Reload before saving.')
    rooms, trade, whole = data.get('rooms', []), data.get('trade_id'), data.get('whole_project', False)
    if (not isinstance(rooms, list) or len(rooms) > (50 if kind == 'report' else 1)
            or type(whole) is not bool or (rooms and whole) or any(type(i) is not int for i in rooms)
            or len(set(rooms)) != len(rooms)):
        raise ValueError('Choose a room or the whole project. Only reports support multiple rooms.')
    for value, expected in [(v, 'room') for v in rooms] + ([(trade, 'trade')] if trade is not None else []):
        area = db.get(ProjectArea, value, populate_existing=True) if type(value) is int else None
        if not area or area.project_id != pid or area.kind != expected or area.archived:
            raise ValueError('Choose active rooms and trades from the same project.')
    return link, dict(project_id=pid, source=kind, source_id=sid, room_ids=rooms, trade_id=trade, whole_project=whole)


def persist(db, model, checked):
    row, values = checked
    if not row:
        row = model(**values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
        row.revision += 1
    db.flush()
    return row.id


def releases(db, pid):
    """Snapshot only fields deliberately released by staff. A newer file never inherits a decision."""
    from .client_portal_content import visible_deliverables, current_version, decision_state
    rows = {}
    for rec in visible_deliverables(db, pid):
        version = current_version(db, rec)
        rows[f'{rec.id}:{version}'] = dict(title=rec.data.get('title', ''), version=version,
            kind=rec.data.get('kind', ''), document_id=rec.data['file'], decision=decision_state(db, rec))
    return rows


def version_data(db, project_id, kind, anchor, expected, snapshot):
    from sqlalchemy import func
    from .work_models import ProjectDeliveryVersion as V
    last = db.scalar(select(func.max(V.version)).where(
        V.project_id == project_id, V.kind == kind, V.anchor == anchor)) or 0
    if type(expected) is not int or expected != last:
        raise ValueError('A newer version exists. Review it before submitting another version.')
    return dict(project_id=project_id, kind=kind, anchor=anchor, version=last + 1, snapshot=snapshot)


def variation(db, data):
    from .work_models import ProjectDeliveryVersion as V
    pid = lock_project(db, data)
    tid = data.get('task_id')
    task = db.get(Task, tid, populate_existing=True) if type(tid) is int else None
    if not task or task.deleted_at or task.project_id != pid or task.task_type != 'scope_change':
        raise ValueError('Choose a scope change on this project.')
    project = db.get(Project, pid, populate_existing=True)
    base = project.contract_value_paise
    if 'base_paise' not in data or data['base_paise'] != base:
        raise ValueError('Contract value changed. Review the difference again.')
    delta, cost = data.get('delta_paise'), data.get('cost_paise')
    if type(delta) is not int or type(cost) is not int or cost < 0 or max(abs(delta), cost) > 10**14:
        raise ValueError('Enter a signed difference and a non-negative cost in whole paise.')
    had = scope_added(db, pid).get(tid, 0)             # an earlier price of this change is already in the contract value
    if base is not None and base + delta - had < 0:
        raise ValueError('The proposed contract value cannot be negative.')
    ref=data.get('reference')
    if ref is not None and (not isinstance(ref,str) or ref not in releases(db,pid)):
        raise ValueError('Select a current client release.')
    if ref and any(v.snapshot.get('reference')==ref for v in db.scalars(select(V).where(
            V.project_id==pid,V.kind=='variation'))):
        raise ValueError('Release a new document version for this estimate.')
    return version_data(db, pid, 'variation', tid, data.get('revision'), dict(
        title=task.title, task_id=tid, reference=ref, base_paise=base, delta_paise=delta, cost_paise=cost,
        proposed_paise=base + delta - had if base is not None else None, scope=task.type_fields or {}))


def manifest(db, data):
    pid = lock_project(db, data)
    docs = data.get('documents')
    available = releases(db, pid)
    if (not isinstance(docs, list) or not 1 <= len(docs) <= 100
            or any(not isinstance(key, str) or key not in available for key in docs) or len(set(docs)) != len(docs)):
        raise ValueError('Choose up to 100 current, final client files from this project.')
    items = []
    for key in docs:
        doc = available[key]
        if doc['decision'] and doc['decision']['state'] != 'approved':
            raise ValueError('Resolve open client decisions before including these files.')
        items.append(dict(reference=key, title=doc['title'], kind=doc['kind'], version=doc['version']))
    return version_data(db, pid, 'handover', 0, data.get('revision'), {'documents': items})


def save_version(db, item, values):
    from .work_models import ProjectDeliveryVersion
    row = ProjectDeliveryVersion(**values, ticket_id=item.ticket_id)
    db.add(row)
    db.flush()
    return 'project_delivery_version', row.id


def scope_in_contract(db, pid):
    """Which priced scope changes were already sent to raise this project's contract value: 'task:version' -> waiting or added.
    The request says so in its first words (project_delivery.js writes them); a refused one can be sent again."""
    from .db import ApprovalTicket, ApprovalTicketItem
    out = {}
    for summary, status, item_status, after in db.execute(select(
            ApprovalTicket.summary, ApprovalTicket.status, ApprovalTicketItem.status, ApprovalTicketItem.after_data).join(
            ApprovalTicketItem, ApprovalTicketItem.ticket_id == ApprovalTicket.id).where(
            ApprovalTicketItem.item_type == 'update_project', ApprovalTicket.summary.like('Scope change #%')).order_by(ApprovalTicket.id)):
        found = re.match(r'Scope change #(\d+) price (\d+)', summary or '')
        if not found or (after or {}).get('id') != pid or status in ('reversed', 'rejected', 'withdrawn') or item_status == 'rejected':
            continue
        out[f'{found[1]}:{found[2]}'] = 'added' if status == 'committed' else 'waiting'
    return out


def scope_added(db, pid) -> dict[int, int]:
    """What each scope change has really added to this project's contract value so far, read from the saved requests: the value
    after less the value before. A new price for the same change then adds only the difference."""
    from .db import ApprovalTicket, ApprovalTicketItem
    out = {}
    for summary, before, after in db.execute(select(
            ApprovalTicket.summary, ApprovalTicketItem.before_data, ApprovalTicketItem.after_data).join(
            ApprovalTicketItem, ApprovalTicketItem.ticket_id == ApprovalTicket.id).where(
            ApprovalTicketItem.item_type == 'update_project', ApprovalTicketItem.status == 'approved', ApprovalTicket.status == 'committed',
            ApprovalTicket.summary.like('Scope change #%'))):
        found = re.match(r'Scope change #(\d+) price \d+', summary or '')
        was, now = (before or {}).get('contract_value_paise'), (after or {}).get('contract_value_paise')
        if found and (after or {}).get('id') == pid and type(now) is int:
            out[int(found[1])] = out.get(int(found[1]), 0) + now - (was or 0)
    return out


def enrich_delivery(db, pid, role, result):
    from .work_models import ProjectDeliveryVersion as V
    from .roles import CLIENT_LINK_ROLES
    data = result['data']
    if 'money' in data:
        data['money']['variations'] = [dict(version=v.version, **v.snapshot) for v in db.scalars(
            select(V).where(V.project_id == pid, V.kind == 'variation').order_by(V.id.desc()))]
        data['money']['scope_in_contract'] = scope_in_contract(db, pid)
        data['money']['scope_added'] = scope_added(db, pid)
    if role in CLIENT_LINK_ROLES and 'tasks' in data:
        from .project_rules import describe
        describe(db,pid,data['tasks'])
        data['tasks']['released'] = releases(db, pid)
        data['tasks']['packs'] = [dict(version=v.version, **v.snapshot) for v in db.scalars(
            select(V).where(V.project_id == pid, V.kind == 'handover').order_by(V.id.desc()))]
        from .project_rules import acceptance_states
        acceptance_states(db,pid,data)
        if 'money' in data:
            from .project_rules import order_lines, current
            data['tasks']['orders']=order_lines(db,pid)
            data['tasks']['matches']={key:dict(revision=v.version,**v.snapshot)
                                      for key,v in current(db,pid,'match').items()}
