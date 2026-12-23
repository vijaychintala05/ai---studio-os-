"""Site work rules: what may be saved, by whom, and what saving it does. Every change is an approval ticket item, checked here when it
is drafted and again when it is saved. The person at the screen is allowed to save it in one step (like a task or a site report), so
the ticket and the history are always there and nothing waits in the Inbox.

A snag has two steps before it is finished: somebody fixes it (with an "after" photo), then a manager or the owner who did not fix it
checks the fix. The stored statuses are the ones the Work pack already has: Resolved means fixed, Closed means verified."""
from __future__ import annotations

from sqlalchemy import func, select

from .db import (ApprovalTicket, FlexibleRecord, Project, ProjectParty, RecordType, SiteReport, TicketRecordEvent, TicketRecordLink,
                 UniversalRecordRevision, User, add_audit, now)
from .roles import APPROVER_ROLES, SITE_UPDATE_ROLES, WORK_ROLES
from .sitework_models import (CHECK_RESULTS, SiteCheck, SiteCheckAnswer, SiteCheckTemplate, SiteReportDetail, SiteSetting, SiteSnag,
                              SiteSnagEvent)
from .validators import day_or_none
from .work_models import ProjectArea

SNAG = 'work_issue'
MAX_CHECK_ITEMS = 60

SITEWORK_FIELDS = {
    'sitework_setting': {'project_id', 'enabled'},
    'sitework_snag': {'project_id', 'title', 'detail', 'severity', 'room_id', 'trade_id', 'place', 'contractor_id', 'owner', 'due_date',
                      'source', 'source_id', 'source_item'},
    'sitework_snag_step': {'project_id', 'record_id', 'step', 'note'},
    'sitework_checklist': {'name', 'trade', 'items', 'retired'},
    'sitework_check': {'project_id', 'check_id', 'template_id', 'room_id', 'place', 'answers'},
    'sitework_report': {'project_id', 'date', 'work_done', 'people', 'materials', 'problems', 'tomorrow'},
}
SITEWORK_TYPES = frozenset(SITEWORK_FIELDS)
# step -> (statuses it may start from, status it leaves the snag in, roles that may take it)
STEPS = {
    'started': (('Open',), 'In progress', WORK_ROLES),
    'fixed': (('Open', 'In progress'), 'Resolved', WORK_ROLES),
    'sent_back': (('Resolved',), 'In progress', APPROVER_ROLES),
    'verified': (('Resolved',), 'Closed', APPROVER_ROLES),
    'reopened': (('Closed',), 'Open', APPROVER_ROLES),
}
STATUS_WORDS = {'Open': 'Open', 'In progress': 'In progress', 'Resolved': 'Fixed', 'Closed': 'Verified'}


def allowed_role(kind, data, role) -> bool:
    if kind in ('sitework_setting', 'sitework_checklist'):
        return role in APPROVER_ROLES
    if kind == 'sitework_snag_step':
        step = STEPS.get((data or {}).get('step'))
        return bool(step) and role in step[2]
    if kind == 'sitework_report':
        return role in SITE_UPDATE_ROLES
    return kind in SITEWORK_TYPES and role in WORK_ROLES


def enabled(db, project_id) -> bool:
    row = db.get(SiteSetting, project_id) if type(project_id) is int else None
    return bool(row and row.enabled)


# ---------------------------------------------------------------- small checks

def _text(d, key, label, limit, required=False):
    value = d.get(key)
    if value is None:
        value = ''
    if not isinstance(value, str):
        raise ValueError(f'{label} must be text')
    value = value.strip()
    if required and not value:
        raise ValueError(f'{label} is needed')
    if len(value) > limit:
        raise ValueError(f'{label} can be at most {limit} characters')
    return value


def _person(db, item):
    ticket = db.get(ApprovalTicket, item.ticket_id)
    user = db.get(User, ticket.submitter_id, populate_existing=True) if ticket else None
    if user is None or not user.active:
        raise ValueError('This person can no longer save changes')
    return user


def _project(db, user, d, *, needs_on=True):
    from .access import can_access_project
    pid = d.get('project_id')
    project = db.get(Project, pid) if type(pid) is int else None
    if project is None or project.deleted_at or not can_access_project(db, user, pid):
        raise ValueError('Choose one of your projects')
    if needs_on and not enabled(db, pid):
        raise ValueError('Site work is switched off for this project. A manager can switch it on')
    return project


def _area(db, pid, value, kind):
    if value is None:
        return None
    row = db.get(ProjectArea, value) if type(value) is int else None
    if row is None or row.project_id != pid or row.kind != kind or row.archived:
        raise ValueError(f'Choose a {kind} of this project')
    return row


def _place(db, pid, d):
    """(room row or None, the words shown for the place)."""
    room = _area(db, pid, d.get('room_id'), 'room')
    typed = _text(d, 'place', 'Place', 80)
    words = ' / '.join(x for x in (room.zone, room.name) if x) if room else ''
    return room, ', '.join(x for x in (words, typed) if x)[:170]


def _today():
    from .chart_of_accounts import local_today
    return local_today()


# ---------------------------------------------------------------- validate

def validate(db, item):
    kind, d = item.item_type, item.after_data
    if kind not in SITEWORK_TYPES or not isinstance(d, dict) or set(d) - SITEWORK_FIELDS[kind]:
        raise ValueError('Unrecognized site work change')
    user = _person(db, item)
    if not allowed_role(kind, d, user.role):
        raise ValueError('Your role cannot do this. Ask a manager')
    return globals()['_validate_' + kind.removeprefix('sitework_')](db, d, user)


def _validate_setting(db, d, user):
    _project(db, user, d, needs_on=False)
    if type(d.get('enabled')) is not bool:
        raise ValueError('Choose on or off')
    return d


def _validate_snag(db, d, user):
    project = _project(db, user, d)
    values = {'title': _text(d, 'title', 'What is wrong', 200, True), 'severity': d.get('severity') or 'Medium', 'issue_status': 'Open',
              'issue_type': 'Defect', 'raised_by': user.id, 'owner': d.get('owner') or user.id}
    if d.get('due_date'):
        if day_or_none(d['due_date']) is None:
            raise ValueError('Choose a valid date to fix it by')
        values['due_date'] = d['due_date']
    _reachable_owner(db, project.id, values['owner'])
    detail = _text(d, 'detail', 'Details', 2000)
    room, place = _place(db, project.id, d)
    trade = _area(db, project.id, d.get('trade_id'), 'trade')
    contractor = None
    if d.get('contractor_id') is not None:
        contractor = db.scalar(select(ProjectParty.party_id).where(
            ProjectParty.project_id == project.id, ProjectParty.party_id == d['contractor_id'], ProjectParty.removed_at.is_(None),
            ProjectParty.role.in_(('vendor', 'contractor')))) if type(d['contractor_id']) is int else None
        if contractor is None:
            raise ValueError('Choose a contractor who is on this project')
    source, sid, line = d.get('source') or '', d.get('source_id'), d.get('source_item')
    if source == 'check':
        check = db.get(SiteCheck, sid) if type(sid) is int else None
        if check is None or check.project_id != project.id or type(line) is not int or not any(
                a.item_no == line and a.result == 'fail' for a in latest_answers(db, check.id).values()):
            raise ValueError('Choose a failed line of a checklist in this project')
        if db.scalar(select(SiteSnag.record_id).where(SiteSnag.source == 'check', SiteSnag.source_id == sid, SiteSnag.source_item == line)):
            raise ValueError('A snag was already made from this checklist line')
    elif source == 'report':
        report = db.get(SiteReport, sid) if type(sid) is int else None
        if report is None or report.project_id != project.id or report.deleted_at:
            raise ValueError('Choose a report of this project')
    elif source or sid is not None or line is not None:
        raise ValueError('Unknown source of this snag')
    # The same field checks as every other `work_issue` record.
    from .universal_engine import validate_record_item
    rt = db.get(RecordType, SNAG)
    if rt is None or rt.status != 'active':
        raise ValueError('Snags are not set up yet. The owner can add the Work pack in Records and workflows')
    rt, values = validate_record_item(db, {'type_key': SNAG, 'project_id': project.id, 'values': values})
    return dict(rt=rt, values=values, detail=detail, room=room, place=place, trade=trade, contractor=contractor, source=source,
                source_id=sid, source_item=line)


def _reachable_owner(db, pid, uid):
    from .access import can_access_project
    owner = db.get(User, uid) if type(uid) is int else None
    if owner is None or not owner.active or owner.role not in WORK_ROLES or not can_access_project(db, owner, pid):
        raise ValueError('Choose somebody who works on this project')


def snag_row(db, pid, record_id, *, lock=False):
    q = select(FlexibleRecord).where(FlexibleRecord.id == (record_id if type(record_id) is int else -1), FlexibleRecord.record_type == SNAG,
                                     FlexibleRecord.project_id == pid, FlexibleRecord.deleted_at.is_(None))
    row = db.scalar(q.with_for_update().execution_options(populate_existing=True) if lock else q)
    if row is None:
        raise ValueError('That snag is not in this project')
    return row


def last_step(db, record_id, *steps):
    return db.scalar(select(SiteSnagEvent).where(SiteSnagEvent.record_id == record_id, SiteSnagEvent.step.in_(steps))
                     .order_by(SiteSnagEvent.id.desc()))


def has_after_photo(db, record_id) -> bool:
    """An "after" photo taken since the snag was last sent back or reopened. An older one does not show the new fix."""
    from .snag_photos import SnagPhoto
    q = select(func.count(SnagPhoto.id)).where(SnagPhoto.record_id == record_id, SnagPhoto.slot == 'after')
    back = last_step(db, record_id, 'sent_back', 'reopened')
    return bool(db.scalar(q.where(SnagPhoto.created_at > back.created_at) if back else q))


def _validate_snag_step(db, d, user, *, lock=False):
    project = _project(db, user, d)
    record = snag_row(db, project.id, d.get('record_id'), lock=lock)
    start, end, _ = STEPS[d['step']]
    status = str((record.data or {}).get('issue_status') or 'Open')
    if status not in start:
        raise ValueError(f'This snag is already {STATUS_WORDS.get(status, status)}. Refresh to see the latest')
    note = _text(d, 'note', 'Reason' if d['step'] in ('sent_back', 'reopened') else 'Note', 1000, d['step'] in ('sent_back', 'reopened'))
    if d['step'] == 'fixed' and not has_after_photo(db, record.id):
        raise ValueError('Add a photo of the finished fix first')
    if d['step'] == 'verified':
        fixed = last_step(db, record.id, 'fixed')
        if fixed is not None and fixed.user_id == user.id:
            raise ValueError('Somebody else must check a snag you fixed yourself')
    return record, end, note


def _clean_items(items):
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_CHECK_ITEMS:
        raise ValueError(f'A checklist needs 1 to {MAX_CHECK_ITEMS} lines')
    out = []
    for value in items:
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 200:
            raise ValueError('Every line needs 1 to 200 characters')
        out.append(value.strip())
    if len({x.casefold() for x in out}) != len(out):
        raise ValueError('Two lines are the same')
    return out


def _validate_checklist(db, d, user):
    name = _text(d, 'name', 'Checklist name', 80, True)
    if type(d.get('retired', False)) is not bool:
        raise ValueError('Choose whether the checklist is still used')
    key = ' '.join(name.casefold().split())
    last = db.scalar(select(SiteCheckTemplate).where(SiteCheckTemplate.name_key == key).order_by(SiteCheckTemplate.version.desc()))
    if d.get('retired') and last is None:
        raise ValueError('That checklist does not exist')
    return key, last, dict(name=name, trade=_text(d, 'trade', 'Trade', 80), items=_clean_items(d.get('items')), retired=d.get('retired', False))


def live_templates(db):
    newest = {}
    for row in db.scalars(select(SiteCheckTemplate).order_by(SiteCheckTemplate.version)):
        newest[row.name_key] = row
    return sorted((r for r in newest.values() if not r.retired), key=lambda r: (r.trade.casefold(), r.name.casefold()))


def latest_answers(db, check_id):
    return {a.item_no: a for a in db.scalars(select(SiteCheckAnswer).where(SiteCheckAnswer.check_id == check_id).order_by(SiteCheckAnswer.id))}


def _validate_check(db, d, user):
    project = _project(db, user, d)
    check = None
    if d.get('check_id') is not None:
        check = db.get(SiteCheck, d['check_id']) if type(d['check_id']) is int else None
        if check is None or check.project_id != project.id:
            raise ValueError('That checklist is not in this project')
        template, place = db.get(SiteCheckTemplate, check.template_id), check.place
    else:
        template = db.get(SiteCheckTemplate, d.get('template_id')) if type(d.get('template_id')) is int else None
        if template is None:
            raise ValueError('Choose a checklist')
        place = _place(db, project.id, d)[1]
    answers, seen, out = d.get('answers'), set(), []
    if not isinstance(answers, list) or not answers:
        raise ValueError('Answer at least one line')
    before = latest_answers(db, check.id) if check else {}
    for a in answers:
        if not isinstance(a, dict) or set(a) - {'item', 'result', 'note'}:
            raise ValueError('Unrecognized checklist answer')
        no = a.get('item')
        if type(no) is not int or not 0 <= no < len(template.items) or no in seen:
            raise ValueError('That line is not on this checklist')
        if a.get('result') not in CHECK_RESULTS:
            raise ValueError('Mark each line Pass, Fail or Not needed')
        seen.add(no)
        note = _text(a, 'note', 'Note', 300)
        if a['result'] == 'fail' and not note:
            raise ValueError('Say what is wrong on a failed line')
        old = before.get(no)
        if old is None or (old.result, old.note) != (a['result'], note):
            out.append(dict(item_no=no, result=a['result'], note=note))
    if not out:
        raise ValueError('Nothing has changed on this checklist')
    return check, template, place, out


def _validate_report(db, d, user):
    project = _project(db, user, d)
    day = day_or_none(d.get('date'))
    if day is None or day > _today():
        raise ValueError('Choose today or an earlier date')
    if type(d.get('people')) is not int or not 0 <= d['people'] <= 9999:
        raise ValueError('Enter the number of people on site')
    out = dict(work_done=_text(d, 'work_done', 'Work done today', 4000, True), people=d['people'])
    for key, label in (('materials', 'Materials received'), ('problems', 'Delays or problems'), ('tomorrow', 'Plan for tomorrow')):
        out[key] = _text(d, key, label, 2000)
    return project, day.isoformat(), out


def report_note(v) -> str:
    """The same words, in the same order, as the older report form, so both kinds of report read alike everywhere."""
    rows = (('Work done today', v['work_done']), ('People on site', str(v['people'])), ('Materials received', v['materials']),
            ('Delays or problems', v['problems']), ('Plan for tomorrow', v['tomorrow']))
    return '\n'.join(f'{label}: {text}' for label, text in rows if text)


# ---------------------------------------------------------------- apply

def apply(db, item, actor):
    validate(db, item)
    user = _person(db, item)
    entity, entity_id, operation = globals()['_apply_' + item.item_type.removeprefix('sitework_')](db, item.after_data, user, item, actor)
    ref = dict(ticket_id=item.ticket_id, item_id=item.id, entity_type=entity, entity_id=entity_id)
    if operation == 'create':
        db.add(TicketRecordLink(**ref))
    db.add(TicketRecordEvent(**ref, operation=operation))
    add_audit(db, 'ticket_commit', entity, entity_id, f'Ticket #{item.ticket_id}, item #{item.id}: {item.item_type}', actor=actor)
    db.flush()
    return {'type': entity, 'id': entity_id, 'item_id': item.id}


def _apply_setting(db, d, user, item, actor):
    row = db.get(SiteSetting, d['project_id'])
    if row is None:
        db.add(SiteSetting(project_id=d['project_id'], enabled=d['enabled'], updated_by=user.id))
    else:
        row.enabled, row.updated_by = d['enabled'], user.id
    return 'site_setting', d['project_id'], 'update'


def _revision(db, record, before, item, actor):
    """The record's own history and its rules (for example "a serious snag was raised"), the same as a change made on the Records screen."""
    from .universal_engine import workflow_notification
    version = (db.scalar(select(func.max(UniversalRecordRevision.version)).where(UniversalRecordRevision.record_id == record.id)) or 0) + 1
    rt = db.get(RecordType, SNAG)
    db.add(UniversalRecordRevision(record_id=record.id, version=version, before_data=before, after_data=dict(record.data),
                                   definition_version=int((rt.design or {}).get('version', 1)), ticket_id=item.ticket_id, actor=actor))
    db.flush()
    workflow_notification(db, record, version, 'record_updated' if before else 'record_created', item.ticket_id, actor)


def _apply_snag(db, d, user, item, actor):
    v = _validate_snag(db, d, user)
    record = FlexibleRecord(record_type=SNAG, project_id=d['project_id'], data=v['values'])
    db.add(record)
    db.flush()
    _revision(db, record, None, item, actor)
    db.add(SiteSnag(record_id=record.id, project_id=record.project_id, detail=v['detail'], place=v['place'],
                    trade=v['trade'].name if v['trade'] else '', contractor_id=v['contractor'], source=v['source'], source_id=v['source_id'],
                    source_item=v['source_item']))
    if v['room'] or v['trade']:
        from .work_models import ProjectClassification   # the project's room and trade filter reads this
        db.add(ProjectClassification(project_id=record.project_id, source='snag', source_id=record.id, room_ids=[v['room'].id] if v['room'] else [],
                                     trade_id=v['trade'].id if v['trade'] else None, whole_project=False))
    return 'flexible_record', record.id, 'create'


def _apply_snag_step(db, d, user, item, actor):
    record, status, note = _validate_snag_step(db, d, user, lock=True)
    before = dict(record.data or {})
    record.data = {**before, 'issue_status': status, **({'resolution': note} if d['step'] == 'fixed' and note else {})}
    db.flush()
    _revision(db, record, before, item, actor)
    side = db.get(SiteSnag, record.id)
    if side is None:                     # a snag made before site work was switched on
        side = SiteSnag(record_id=record.id, project_id=record.project_id)
        db.add(side)
    if d['step'] == 'fixed':
        side.fixed_by, side.fixed_at = user.id, now()
    elif d['step'] == 'verified':
        side.verified_by, side.verified_at = user.id, now()
    elif d['step'] in ('sent_back', 'reopened'):
        side.fixed_by = side.fixed_at = side.verified_by = side.verified_at = None
    db.add(SiteSnagEvent(record_id=record.id, project_id=record.project_id, step=d['step'], note=note, user_id=user.id, ticket_id=item.ticket_id))
    return 'flexible_record', record.id, 'update'


def _apply_checklist(db, d, user, item, actor):
    key, last, values = _validate_checklist(db, d, user)
    row = SiteCheckTemplate(name_key=key, version=(last.version if last else 0) + 1, created_by=user.id, **values)
    db.add(row)
    db.flush()
    return 'site_check_template', row.id, 'create'


def _apply_check(db, d, user, item, actor):
    check, template, place, answers = _validate_check(db, d, user)
    operation = 'update' if check else 'create'
    if check is None:
        check = SiteCheck(project_id=d['project_id'], template_id=template.id, place=place, created_by=user.id)
        db.add(check)
        db.flush()
    db.add_all([SiteCheckAnswer(check_id=check.id, user_id=user.id, **a) for a in answers])
    return 'site_check', check.id, operation


def _apply_report(db, d, user, item, actor):
    project, day, values = _validate_report(db, d, user)
    row = SiteReport(project_id=project.id, note=report_note(values), report_date=day)
    db.add(row)
    db.flush()
    db.add(SiteReportDetail(report_id=row.id, created_by=user.id, **values))
    return 'site_report', row.id, 'create'

