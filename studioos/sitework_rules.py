"""Site work rules: what may be saved, by whom, and what saving it does. Every change is an approval ticket item, checked here when it
is drafted and again when it is saved. The person at the screen is allowed to save it in one step (like a task or a site report), so
the ticket and the history are always there and nothing waits in the Inbox.

A snag has two steps before it is finished: somebody fixes it (with an "after" photo), then a manager or the owner who did not fix it
checks the fix. The stored statuses are the ones the Work pack already has: Resolved means fixed, Closed means verified."""
from __future__ import annotations

from sqlalchemy import func, select

from .db import (ApprovalTicket, FlexibleRecord, Party, Project, ProjectParty, RecordType, SiteReport, Task, TicketRecordEvent, TicketRecordLink,
                 UniversalRecordRevision, User, add_audit, now)
from .roles import APPROVER_ROLES, PORTAL_STAFF_ROLES, SITE_UPDATE_ROLES, WORK_ROLES
from .sitework_models import (CHECK_RESULTS, MARK_SHAPES, PIN_DECISIONS, PIN_SCALE, PLAN_OUTCOMES, DrawingLineup, DrawingPin, DrawingPinReview, DrawingSiteUse, DrawingUseLog, SiteCheck, SiteCheckAnswer, SiteCheckTemplate, SiteReportDetail, SiteReportLine, SiteReportWorker, SiteSetting, SiteSnag,
                              SiteSnagEvent)
from .validators import day_or_none
from .work_mgmt_models import DrawingRevision
from .work_models import ProjectArea

SNAG = 'work_issue'
MAX_CHECK_ITEMS = 60

SITEWORK_FIELDS = {
    'sitework_setting': {'project_id', 'enabled'},
    'sitework_snag': {'project_id', 'title', 'detail', 'severity', 'room_id', 'trade_id', 'trade', 'place', 'contractor_id', 'owner', 'due_date',
                      'source', 'source_id', 'source_item', 'pin'},
    'sitework_snag_step': {'project_id', 'record_id', 'step', 'note'},
    'sitework_snag_edit': {'project_id', 'record_id', 'title', 'detail', 'severity', 'room_id', 'place', 'trade', 'contractor_id', 'owner',
                           'due_date', 'comment'},
    'sitework_checklist': {'name', 'trade', 'items', 'retired'},
    'sitework_check': {'project_id', 'check_id', 'template_id', 'room_id', 'place', 'answers'},
    'sitework_report': {'project_id', 'date', 'work_done', 'people', 'materials', 'problems', 'tomorrow',
                        'lines', 'workers', 'plan', 'plan_date', 'no_work_reason', 'replaces_id'},
    'sitework_drawing_use': {'project_id', 'drawing_id'},
    'sitework_pin': {'project_id', 'record_id', 'pin'},
    'sitework_pin_review': {'project_id', 'drawing_id', 'decisions'},
    'sitework_lineup': {'project_id', 'drawing_id', 'other_id', 'page', 'other_page', 'points'},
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
    if kind == 'sitework_drawing_use':
        return role in PORTAL_STAFF_ROLES        # an architect may ask; see saves_directly
    return kind in SITEWORK_TYPES and role in WORK_ROLES


def saves_directly(kind, data, role) -> bool:
    """Whether the person's own tap saves it. An architect's "for site use" waits for a manager or the owner in the Inbox."""
    return allowed_role(kind, data, role) and (kind != 'sitework_drawing_use' or role in APPROVER_ROLES)


def snags_ready(db) -> bool:
    """Whether the firm has the Work pack's issue record, which every snag is saved as."""
    rt = db.get(RecordType, SNAG)
    return bool(rt and rt.status == 'active')


def enabled(db, project_id) -> bool:
    """On unless a manager switched it off for this project."""
    if type(project_id) is not int:
        return False
    row = db.get(SiteSetting, project_id)
    return row is None or bool(row.enabled)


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
    trade_id, trade_name = d.get('trade_id'), ''
    if trade_id is None and d.get('trade') not in (None, ''):       # a trade of the firm's list that the project has not added
        trade_id, trade_name = _trade(db, project.id, d)
        if trade_id is None:
            from .trade_list import listed
            if listed(db, trade_name) is None:
                raise ValueError('Choose a trade of this project or of the firm\'s trade list')
    trade = _area(db, project.id, trade_id, 'trade')
    trade_name = trade.name if trade else trade_name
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
    return dict(rt=rt, values=values, detail=detail, room=room, place=place, trade=trade, trade_name=trade_name, contractor=contractor, source=source,
                source_id=sid, source_item=line, pin=_pin(db, project.id, d['pin']) if d.get('pin') is not None else None)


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


SEVERITIES = ('Low', 'Medium', 'High', 'Critical')


def may_correct(user, record) -> bool:
    """Who may correct a snag: whoever reported it, whoever has to get it fixed, and a manager. Anybody on the project may comment."""
    data = record.data or {}
    return user.role in APPROVER_ROLES or user.id in (data.get('raised_by'), data.get('owner'))


def _validate_snag_edit(db, d, user, *, lock=False):
    """Only what is sent is changed. Returns the record, its new values, the new facts beside it, the room, and the comment."""
    project = _project(db, user, d)
    record = snag_row(db, project.id, d.get('record_id'), lock=lock)
    comment = _text(d, 'comment', 'The comment', 2000)
    changes = set(d) - {'project_id', 'record_id', 'comment'}
    if not changes and not comment:
        raise ValueError('Nothing is changed yet')
    values, beside, room = dict(record.data or {}), {}, None
    if changes:
        if not may_correct(user, record):
            raise ValueError('Only the person who reported it, whoever has to fix it or a manager can change a snag. You can add a comment')
        if str(values.get('issue_status') or 'Open') == 'Closed':
            raise ValueError('This snag is verified. Reopen it before changing it')
    if 'title' in d:
        values['title'] = _text(d, 'title', 'What is wrong', 200, True)
    if 'severity' in d:
        if d['severity'] not in SEVERITIES:
            raise ValueError('Choose how serious it is')
        values['severity'] = d['severity']
    if 'owner' in d:
        _reachable_owner(db, project.id, d['owner'])
        values['owner'] = d['owner']
    if 'due_date' in d:
        if d['due_date'] and day_or_none(d['due_date']) is None:
            raise ValueError('Choose a valid date to fix it by')
        values.pop('due_date', None)
        if d['due_date']:
            values['due_date'] = d['due_date']
    if 'detail' in d:
        beside['detail'] = _text(d, 'detail', 'Details', 2000)
    if 'place' in d or d.get('room_id') is not None:
        room, beside['place'] = _place(db, project.id, d) if d.get('room_id') is not None else (None, _text(d, 'place', 'Place', 170, True))
    if 'trade' in d:
        from .trade_list import check
        beside['trade'] = _trade(db, project.id, d)[1]
        side = db.get(SiteSnag, record.id)
        check(db, beside['trade'], side.trade if side else '')
    if 'contractor_id' in d:
        beside['contractor_id'] = _contractor(db, project.id, d['contractor_id'])
    return record, values, beside, room, comment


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
    from .trade_list import check
    trade = check(db, _text(d, 'trade', 'Trade', 80), last.trade if last else '')
    return key, last, dict(name=name, trade=trade, items=_clean_items(d.get('items')), retired=d.get('retired', False))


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


MAX_REPORT_LINES = 40
REPORT_TEXTS = (('materials', 'Materials received'), ('problems', 'Delays or problems'), ('tomorrow', 'Plan for tomorrow'))
PLAN_DAYS_AHEAD = 31


def _validate_report(db, d, user):
    """(project, day, the detail's values, worker rows, line rows, the report this one corrects).

    Two shapes are accepted: the one with `lines`, where a plan for the next day is needed, and the older one with plain text, because
    a phone without signal may still hold reports written before this version."""
    project = _project(db, user, d)
    day = day_or_none(d.get('date'))
    if day is None or day > _today():
        raise ValueError('Choose today or an earlier date')
    if 'lines' in d:
        return _validate_report_lines(db, d, user, project, day)
    if set(d) & {'workers', 'plan', 'plan_date', 'no_work_reason', 'replaces_id'}:
        raise ValueError('Say what work was done today')
    if type(d.get('people')) is not int or not 0 <= d['people'] <= 9999:
        raise ValueError('Enter the number of people on site')
    out = dict(work_done=_text(d, 'work_done', 'Work done today', 4000, True), people=d['people'])
    for key, label in REPORT_TEXTS:
        out[key] = _text(d, key, label, 2000)
    return project, day, out, [], [], None


def _rows(d, key, words):
    rows = d.get(key)
    if rows is None:
        rows = []
    if not isinstance(rows, list) or len(rows) > MAX_REPORT_LINES or any(not isinstance(r, dict) for r in rows):
        raise ValueError(f'{words}: use at most {MAX_REPORT_LINES} lines')
    return rows


def _add_trade_to_project(db, pid, name):
    """A snag may name a trade of the firm's list that its project has not added. Adding it lets the trade filter show it."""
    normalized = '|' + ' '.join(name.casefold().split())
    area = db.scalar(select(ProjectArea).where(ProjectArea.project_id == pid, ProjectArea.kind == 'trade',
                                               ProjectArea.normalized == normalized))
    if area is None:
        area = ProjectArea(project_id=pid, kind='trade', normalized=normalized, name=name, zone='')
        db.add(area)
        db.flush()
    return area


def _trade(db, pid, row):
    """(the project's own trade when the typed name is one, the name). A trade that is not on the list never stops a report."""
    name = ' '.join(_text(row, 'trade', 'Trade', 80).split())
    if not name:
        return None, ''
    for area in db.scalars(select(ProjectArea).where(ProjectArea.project_id == pid, ProjectArea.kind == 'trade', ProjectArea.archived.is_(False))):
        if area.name.casefold() == name.casefold():
            return area.id, area.name
    from .trade_list import listed
    return None, listed(db, name) or name


def _contractor(db, pid, value):
    if value is None:
        return None
    if type(value) is not int or not db.scalar(select(ProjectParty.id).join(Party, Party.id == ProjectParty.party_id).where(
            ProjectParty.project_id == pid, ProjectParty.party_id == value, ProjectParty.removed_at.is_(None),
            ProjectParty.role.in_(('vendor', 'contractor')), Party.deleted_at.is_(None))):
        raise ValueError('Choose a contractor of this project')
    return value


def _corrected_report(db, d, user, project):
    """The saved report this one replaces. Its writer, a manager or the owner may correct it."""
    rid = d.get('replaces_id')
    if rid is None:
        return None
    old = db.get(SiteReport, rid, populate_existing=True) if type(rid) is int else None
    if old is None or old.project_id != project.id:
        raise ValueError('Choose a report of this project')
    if old.deleted_at:
        raise ValueError('This report was already corrected. Open the newest one')
    detail = db.get(SiteReportDetail, old.id)
    if user.role not in APPROVER_ROLES and (detail is None or detail.created_by != user.id):
        raise ValueError('Ask a manager to correct a report somebody else wrote')
    answers = select(SiteReportLine.plan_line_id).join(SiteReport, SiteReport.id == SiteReportLine.report_id).where(
        SiteReport.deleted_at.is_(None), SiteReport.id != old.id, SiteReportLine.kind == 'today', SiteReportLine.plan_line_id.is_not(None))
    if db.scalar(select(SiteReportLine.id).where(SiteReportLine.report_id == old.id, SiteReportLine.kind == 'tomorrow', SiteReportLine.id.in_(answers))):
        raise ValueError('A later report already says how this plan went. Correct the later report instead')
    return old


def _line(db, pid, row, position, kind, allowed):
    if set(row) - allowed:
        raise ValueError('Reload and try again')
    trade_id, trade = _trade(db, pid, row)
    room, place = _place(db, pid, row)
    task_id = row.get('task_id')
    if task_id is not None:
        task = db.get(Task, task_id) if type(task_id) is int else None
        if task is None or task.project_id != pid or task.deleted_at:
            raise ValueError('Choose a task of this project')
    return dict(kind=kind, position=position, text=_text(row, 'text', 'Work', 1000, True), trade_id=trade_id, trade=trade,
                room_id=room.id if room else None, place=place, task_id=task_id)


def _validate_report_lines(db, d, user, project, day):
    if set(d) & {'work_done', 'people', 'tomorrow'}:
        raise ValueError('Reload and try again')                  # these are worked out from the lines
    pid, old = project.id, _corrected_report(db, d, user, project)
    from .site_report_facts import open_plan_lines
    waiting = {line.id: line for line in open_plan_lines(db, pid, before=day, ignore_report=old.id if old else None)}
    place = {'text', 'trade', 'room_id', 'place', 'task_id'}
    lines, answered = [], set()
    for n, row in enumerate(_rows(d, 'lines', 'Work done today')):
        outcome, planned = row.get('outcome') or '', row.get('plan_line_id')
        if planned is None:
            line = _line(db, pid, row, n, 'today', place | {'plan_line_id', 'outcome', 'reason'})
        elif set(row) - {'plan_line_id', 'outcome', 'reason'}:
            raise ValueError('Reload and try again')
        if outcome and outcome not in PLAN_OUTCOMES or bool(outcome) != (planned is not None):
            raise ValueError('Say how each planned line went')
        reason = _text(row, 'reason', 'Reason', 400, outcome in ('partly', 'not_done'))
        if planned is not None:
            if type(planned) is not int or not _planned_here(db, pid, planned) or planned in answered:
                raise ValueError('Choose a line of this project\'s plan')
            answered.add(planned)
            said = db.get(SiteReportLine, planned)          # what was planned comes from the plan, even when its room or task is gone since
            line = {k: getattr(said, k) for k in ('text', 'trade_id', 'trade', 'room_id', 'place', 'task_id')} | {'kind': 'today', 'position': n}
            if planned not in waiting:
                planned = None              # another report answered it first; the words are kept and it is not counted twice
        lines.append({**line, 'plan_line_id': planned, 'outcome': outcome, 'reason': reason})
    if not lines:
        raise ValueError('Say what work was done today')
    if not isinstance(d.get('workers'), list):
        raise ValueError('Enter the workers on site')
    workers = []
    for row in _rows(d, 'workers', 'Workers'):
        if set(row) - {'trade', 'contractor_id', 'count'} or type(row.get('count')) is not int or not 1 <= row['count'] <= 999:
            raise ValueError('Enter how many workers, from 1 to 999')
        trade_id, trade = _trade(db, pid, row)
        workers.append(dict(trade_id=trade_id, trade=trade, contractor_id=_contractor(db, pid, row.get('contractor_id')), count=row['count']))
    plan = []
    for n, row in enumerate(_rows(d, 'plan', 'Plan')):
        line = _line(db, pid, row, n, 'tomorrow', place | {'workers_needed', 'materials_needed', 'needs_task', 'plan_line_id'})
        need, carried = row.get('workers_needed'), row.get('plan_line_id')
        if need is not None and (type(need) is not int or not 1 <= need <= 999):
            raise ValueError('Enter how many workers are needed, from 1 to 999')
        if type(row.get('needs_task', False)) is not bool:
            raise ValueError('Reload and try again')
        if carried is not None and (type(carried) is not int or not _planned_here(db, pid, carried)):
            raise ValueError('Choose a line of this project\'s plan')
        plan.append({**line, 'plan_line_id': carried, 'workers_needed': need, 'needs_task': row.get('needs_task', False) and line['task_id'] is None,
                     'materials_needed': _text(row, 'materials_needed', 'Materials needed', 400)})
    no_work = _text(d, 'no_work_reason', 'Reason', 400)
    if bool(plan) == bool(no_work):
        raise ValueError('Add the plan for the next day, or say why there is no work' if not plan else 'Choose either a plan or no work, not both')
    plan_day = day_or_none(d.get('plan_date'))
    if plan_day is None or not 1 <= (plan_day - day).days <= PLAN_DAYS_AHEAD:
        raise ValueError('Choose the day the plan is for, after the report date')
    values = {key: _text(d, key, label, 2000) for key, label in REPORT_TEXTS[:2]}
    values.update(work_done='; '.join(_line_words(x) for x in lines if x['outcome'] != 'not_done') or 'No work done', people=sum(w['count'] for w in workers),
                  tomorrow='; '.join(_line_words(x) for x in plan), plan_date=plan_day.isoformat(), no_work_reason=no_work or None,
                  replaces_id=old.id if old else None)
    return project, day, values, workers, lines + plan, old


def _planned_here(db, pid, line_id):
    line = db.get(SiteReportLine, line_id)
    return line is not None and line.project_id == pid and line.kind == 'tomorrow'


def _line_words(line) -> str:
    """One line as words, on one row: what, then where and which trade, then what is needed or what is left."""
    one = lambda text: ' '.join(str(text).split())  # noqa: E731
    beside = ', '.join(one(x) for x in (line['trade'], line['place']) if x)
    more = [f"{line['workers_needed']} workers" if line.get('workers_needed') else '', one(line.get('materials_needed') or '')]
    needs = ', '.join(x for x in more if x)
    return one(line['text']) + (f' ({beside})' if beside else '') + (f', needs {needs}' if needs else '') + (
        f", partly done: {one(line['reason'])}" if line.get('outcome') == 'partly' else '')


def report_note(v, day=None, workers=(), lines=(), contractors=None) -> str:
    """The same words, in the same order, as the older report form, so both kinds of report read alike everywhere. One row per part."""
    names = contractors or {}
    people = str(v['people'])
    if workers:
        people += ' (' + ', '.join(f"{w['trade'] or 'Other workers'} {w['count']}" + (f" from {names[w['contractor_id']]}" if w['contractor_id'] in names else '')
                                   for w in workers) + ')'
    missed = '; '.join(f"{' '.join(x['text'].split())} ({' '.join(x['reason'].split())})" for x in lines if x.get('outcome') == 'not_done')
    plan_day = day_or_none(v.get('plan_date')) if v.get('plan_date') else None
    label = 'Plan for tomorrow' if plan_day is None or day is None or (plan_day - day).days == 1 else f"Plan for {plan_day.day} {plan_day:%b %Y}"
    plan = f"No work. {v['no_work_reason']}" if v.get('no_work_reason') else v['tomorrow']
    rows = (('Work done today', v['work_done']), ('Planned but not done', missed), ('People on site', people), ('Materials received', v['materials']),
            ('Delays or problems', v['problems']), (label, plan))
    return '\n'.join(f'{label}: {text}' for label, text in rows if text)


# ---------------------------------------------------------------- drawing over a photo

MAX_SHAPES = 40
MAX_LINE_POINTS = 200


def clean_markup(value):
    """{'height', 'shapes'} with only known shapes, colours and whole numbers on the photo. An empty list of shapes takes the drawing away."""
    if not isinstance(value, dict) or set(value) != {'height', 'shapes'} or type(value['height']) is not int or not 100 <= value['height'] <= 10000:
        raise ValueError('The drawing on this photo could not be read')
    shapes, out = value['shapes'], []
    if not isinstance(shapes, list) or len(shapes) > MAX_SHAPES:
        raise ValueError(f'At most {MAX_SHAPES} marks fit on one photo')
    for s in shapes:
        if not isinstance(s, dict) or set(s) - {'t', 'c', 'p', 's'} or s.get('t') not in MARK_SHAPES or s.get('c') not in (0, 1, 2) or type(s['c']) is not int:
            raise ValueError('The drawing on this photo could not be read')
        points, words = s.get('p'), s.get('s')
        count = {'text': 2, 'line': None}.get(s['t'], 4)
        if (not isinstance(points, list) or any(type(v) is not int for v in points) or len(points) % 2
                or (len(points) != count if count else not 4 <= len(points) <= MAX_LINE_POINTS * 2)
                or any(not 0 <= v <= (value['height'] if i % 2 else 1000) for i, v in enumerate(points))):
            raise ValueError('The drawing on this photo could not be read')
        if s['t'] == 'text':
            if not isinstance(words, str) or not words.strip() or len(words.strip()) > 60:
                raise ValueError('Words on a photo can be 1 to 60 characters')
            out.append({'t': 'text', 'c': s['c'], 'p': points, 's': words.strip()})
        elif words is not None:
            raise ValueError('The drawing on this photo could not be read')
        else:
            out.append({'t': s['t'], 'c': s['c'], 'p': points})
    return {'height': value['height'], 'shapes': out}


# ---------------------------------------------------------------- drawings

def drawing_key(number) -> str:
    """The same drawing number however it was typed: "a-101 " and "A-101" are one drawing."""
    return ' '.join(str(number or '').casefold().split())[:80]


def drawing_row(db, pid, drawing_id):
    row = db.get(DrawingRevision, drawing_id) if type(drawing_id) is int else None
    if row is None or row.project_id != pid:
        raise ValueError('That drawing is not in this project')
    return row


def in_site_use(db, drawing) -> bool:
    return db.scalar(select(DrawingSiteUse.id).where(DrawingSiteUse.drawing_id == drawing.id)) is not None


def guard_drawing_edit(db, before_status, drawing, changed) -> str:
    """Used by the older drawing form. With site work on, "issued" is only ever set by marking a revision for site use, and the revision in
    use keeps its number, file and status: a change to it is a new revision. Returns the reason, or '' when the edit is fine."""
    if not enabled(db, drawing.project_id):
        return ''
    if drawing.id is not None and in_site_use(db, drawing) and changed & {'drawing_no', 'revision', 'status', 'document_id', 'file_link', 'send_for_revision'}:
        return 'This revision is in use on site. Add the change as a new revision'
    if drawing.status == 'issued_gfc' and before_status != 'issued_gfc':
        return 'Save it as approved, then mark it for site use on the Site work screen'
    return ''


def _validate_drawing_use(db, d, user):
    project = _project(db, user, d)
    row = drawing_row(db, project.id, d.get('drawing_id'))
    if not row.document_id:
        raise ValueError('Add the drawing file to this revision first')
    if row.status == 'revision_requested':
        raise ValueError('This revision was sent back for changes')
    if in_site_use(db, row):
        raise ValueError('This revision is already in use on site')
    return row


def _pin(db, pid, pin):
    if not isinstance(pin, dict) or set(pin) != {'drawing_id', 'page', 'x', 'y'} or any(type(v) is not int for v in pin.values()):
        raise ValueError('Choose the place on the drawing again')
    row = drawing_row(db, pid, pin['drawing_id'])
    if not row.document_id or not 1 <= pin['page'] <= 10000 or not all(0 <= pin[k] <= PIN_SCALE for k in ('x', 'y')):
        raise ValueError('Choose the place on the drawing again')
    return dict(pin)


def _validate_pin(db, d, user):
    project = _project(db, user, d)
    record = snag_row(db, project.id, d.get('record_id'))
    if (record.data or {}).get('issue_status') == 'Closed':
        raise ValueError('This snag is verified. Reopen it first')
    pin = _pin(db, project.id, d.get('pin'))
    if db.scalar(select(DrawingPin.id).where(DrawingPin.drawing_id == pin['drawing_id'], DrawingPin.record_id == record.id)):
        raise ValueError('This snag already has a place on this drawing')
    return record, pin


def pins_to_review(db, pid):
    """{revision in use: its older pins nobody has decided about}. Only snags that are not finished yet need a decision."""
    drawings = {x.id: x for x in db.scalars(select(DrawingRevision).where(DrawingRevision.project_id == pid))}
    use = {u.drawing_key: u.drawing_id for u in db.scalars(select(DrawingSiteUse).where(DrawingSiteUse.project_id == pid))}
    pins = db.scalars(select(DrawingPin).where(DrawingPin.project_id == pid).order_by(DrawingPin.id)).all()
    newest = {(p.record_id, drawing_key(drawings[p.drawing_id].drawing_no)): p for p in pins}      # one snag, one drawing number: its latest place
    decided = {(r.pin_id, r.drawing_id) for r in db.scalars(select(DrawingPinReview).where(DrawingPinReview.pin_id.in_([p.id for p in pins] or [-1])))}
    closed = {r.id for r in db.scalars(select(FlexibleRecord).where(FlexibleRecord.id.in_({p.record_id for p in pins} or {-1})))
              if r.deleted_at or (r.data or {}).get('issue_status') == 'Closed'}
    out = {}
    for (record_id, key), pin in newest.items():
        now_used = use.get(key)
        if now_used and pin.drawing_id != now_used and pin.drawing_id < now_used and record_id not in closed and (pin.id, now_used) not in decided:
            out.setdefault(now_used, []).append(pin)
    return out


def _validate_pin_review(db, d, user):
    project = _project(db, user, d)
    row = drawing_row(db, project.id, d.get('drawing_id'))
    waiting = {p.id: p for p in pins_to_review(db, project.id).get(row.id, [])}
    decisions, out = d.get('decisions'), []
    if not isinstance(decisions, list) or not decisions:
        raise ValueError('Decide about at least one pin')
    for x in decisions:
        if not isinstance(x, dict) or set(x) - {'pin_id', 'decision', 'page', 'x', 'y'} or x.get('decision') not in PIN_DECISIONS:
            raise ValueError('Choose Same place, Move or Leave')
        old = waiting.pop(x.get('pin_id'), None) if type(x.get('pin_id')) is int else None
        if old is None:
            raise ValueError('Somebody has already decided about one of these pins. Refresh to see the latest')
        place = None
        if x['decision'] == 'same':
            place = dict(drawing_id=row.id, page=old.page, x=old.x, y=old.y)
        elif x['decision'] == 'move':
            place = _pin(db, project.id, {'drawing_id': row.id, 'page': x.get('page'), 'x': x.get('x'), 'y': x.get('y')})
        out.append((old, x['decision'], place))
    return row, out


def _validate_lineup(db, d, user):
    project = _project(db, user, d)
    a, b = drawing_row(db, project.id, d.get('drawing_id')), drawing_row(db, project.id, d.get('other_id'))
    points = d.get('points')
    if a.id == b.id or not a.document_id or not b.document_id:
        raise ValueError('Choose two revisions that both have a file')
    if any(type(d.get(k)) is not int or not 1 <= d[k] <= 10000 for k in ('page', 'other_page')):
        raise ValueError('Choose a valid page')
    if (not isinstance(points, list) or len(points) != 4 or any(not isinstance(p, list) or len(p) != 2 or any(
            type(v) not in (int, float) or not 0 <= v <= 1 for v in p) for p in points)):
        raise ValueError('Mark two points on each drawing')
    if any((points[i][0] - points[i + 1][0]) ** 2 + (points[i][1] - points[i + 1][1]) ** 2 < 0.0025 for i in (0, 2)):
        raise ValueError('Choose two points that are further apart')
    return a, b, [[round(float(v), 6) for v in p] for p in points]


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
                    trade=v['trade_name'], contractor_id=v['contractor'], source=v['source'], source_id=v['source_id'],
                    source_item=v['source_item']))
    if v['trade'] is None and v['trade_name']:
        v['trade'] = _add_trade_to_project(db, record.project_id, v['trade_name'])
    if v['room'] or v['trade']:
        from .work_models import ProjectClassification   # the project's room and trade filter reads this
        db.add(ProjectClassification(project_id=record.project_id, source='snag', source_id=record.id, room_ids=[v['room'].id] if v['room'] else [],
                                     trade_id=v['trade'].id if v['trade'] else None, whole_project=False))
    if v['pin']:
        db.add(DrawingPin(project_id=record.project_id, record_id=record.id, user_id=user.id, **v['pin']))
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


def _apply_snag_edit(db, d, user, item, actor):
    record, values, beside, room, comment = _validate_snag_edit(db, d, user, lock=True)
    before = dict(record.data or {})
    side = db.get(SiteSnag, record.id)
    if side is None:                     # a snag made before site work was switched on
        side = SiteSnag(record_id=record.id, project_id=record.project_id)
        db.add(side)
    said = []
    for key, words in (('title', 'what is wrong'), ('severity', 'how serious'), ('owner', 'who gets it fixed'), ('due_date', 'the date')):
        if before.get(key) != values.get(key):
            said.append(words)
    for key, words in (('place', 'the place'), ('trade', 'the trade'), ('contractor_id', 'the contractor'), ('detail', 'the details')):
        if key in beside and (getattr(side, key) or None) != (beside[key] or None):
            setattr(side, key, beside[key])
            said.append(words)
    if values != before:
        record.data = values
        db.flush()
        _revision(db, record, before, item, actor)
    if room is not None:
        from .work_models import ProjectClassification
        link = db.scalar(select(ProjectClassification).where(ProjectClassification.source == 'snag', ProjectClassification.source_id == record.id))
        if link is None:
            db.add(ProjectClassification(project_id=record.project_id, source='snag', source_id=record.id, room_ids=[room.id], trade_id=None, whole_project=False))
        else:
            link.room_ids, link.whole_project = [room.id], False
    event = dict(record_id=record.id, project_id=record.project_id, user_id=user.id, ticket_id=item.ticket_id)
    if said:
        db.add(SiteSnagEvent(**event, step='corrected', note='Changed ' + ', '.join(said)))
    if comment:
        db.add(SiteSnagEvent(**event, step='comment', note=comment))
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
    db.scalar(select(Project.id).where(Project.id == d.get('project_id')).with_for_update())     # two reports never answer one planned line
    project, day, values, workers, lines, old = _validate_report(db, d, user)
    ids = {w['contractor_id'] for w in workers if w['contractor_id']}
    names = dict(db.execute(select(Party.id, Party.name).where(Party.id.in_(ids or {-1}))).all())
    row = SiteReport(project_id=project.id, note=report_note(values, day, workers, lines, names), report_date=day.isoformat())
    db.add(row)
    if old is not None:
        old.deleted_at = now()                  # it leaves every list and total; the row, its lines and its ticket stay as history
        add_audit(db, 'site_report_corrected', 'site_report', old.id, f'Ticket #{item.ticket_id}: replaced by a corrected report', actor=actor)
    db.flush()
    db.add(SiteReportDetail(report_id=row.id, created_by=user.id, **values))
    db.add_all([SiteReportWorker(report_id=row.id, project_id=project.id, **w) for w in workers])
    db.add_all([SiteReportLine(report_id=row.id, project_id=project.id, **x) for x in lines])
    return 'site_report', row.id, 'create'



def _apply_drawing_use(db, d, user, item, actor):
    row = _validate_drawing_use(db, d, user)
    key = drawing_key(row.drawing_no)
    use = db.scalar(select(DrawingSiteUse).where(DrawingSiteUse.project_id == row.project_id, DrawingSiteUse.drawing_key == key).with_for_update())
    replaced = use.drawing_id if use else None
    if use is None:
        db.add(DrawingSiteUse(project_id=row.project_id, drawing_key=key, drawing_id=row.id, issued_by=user.id))
    else:
        use.drawing_id, use.issued_by, use.issued_at = row.id, user.id, now()
    row.status, row.send_for_revision, row.revision_assignee_id = 'issued_gfc', False, None
    db.add(DrawingUseLog(project_id=row.project_id, drawing_key=key, drawing_id=row.id, replaced_id=replaced, user_id=user.id, ticket_id=item.ticket_id))
    return 'drawing', row.id, 'update'


def _apply_pin(db, d, user, item, actor):
    record, pin = _validate_pin(db, d, user)
    row = DrawingPin(project_id=record.project_id, record_id=record.id, user_id=user.id, **pin)
    db.add(row)
    db.flush()
    return 'drawing_pin', row.id, 'create'


def _apply_pin_review(db, d, user, item, actor):
    row, decisions = _validate_pin_review(db, d, user)
    for old, decision, place in decisions:
        db.add(DrawingPinReview(pin_id=old.id, drawing_id=row.id, decision=decision, user_id=user.id, ticket_id=item.ticket_id))
        if place:
            db.add(DrawingPin(project_id=row.project_id, record_id=old.record_id, carried_from_id=old.id, user_id=user.id, **place))
    return 'drawing', row.id, 'update'


def _apply_lineup(db, d, user, item, actor):
    a, b, points = _validate_lineup(db, d, user)
    row = DrawingLineup(project_id=a.project_id, drawing_id=a.id, other_id=b.id, page=d['page'], other_page=d['other_page'], points=points, user_id=user.id)
    db.add(row)
    db.flush()
    return 'drawing_lineup', row.id, 'create'
