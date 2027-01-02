"""Site work screens: one read for the person's site, one place to save (always through an approval ticket, see sitework_rules.py) and the
photos. Works for a phone that saved things with no signal: every save carries a request key, so sending it twice saves it once, and a
photo can name what it belongs to by that key before the server has given it a number."""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import os
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import drawing_sheets, site_report_facts, snag_pdf
from . import intake_core as I
from . import sitework_rules as R
from .access import can_access_project, visible_project_ids
from .chart_of_accounts import local_date
from .db import (ApprovalTicket, ApprovalTicketItem, Document, FlexibleRecord, Party, Project, ProjectMember, ProjectParty, SiteReport, Task, TicketRecordEvent, User, add_audit)
from .deps import get_db
from .roles import ALL_PROJECTS_ROLES, APPROVER_ROLES, SITE_UPDATE_ROLES, WORK_ROLES
from .security import current_user, permit
from .sitework_models import (CHECK_RESULTS, PIN_SCALE, SITE_PHOTO_OWNERS, DrawingLineup, DrawingPin, DrawingSiteUse, PhotoMarkup, SiteCheck, SiteCheckTemplate, SitePhoto, SiteSetting,
                              SiteSnag, SiteSnagEvent)
from .snag_photos import IMAGE_TYPES, PER_SNAG, SLOTS, SnagPhoto, photo_root
from .work_mgmt_models import DrawingRevision
from .work_models import ProjectArea
from .work_rules_core import CLOSED_TASK_STATUSES
from .trade_list import firm_trades

router = APIRouter(prefix='/api/site', tags=['Site work'])

PER_DAY = 300          # photos one person may add in 24 hours, over snags, reports and checklists together
PER_OWNER = 20         # photos on one report or one checklist
SHOWN_CLOSED = 50      # finished snags sent to the screen; open ones are never cut off


class SaveIn(BaseModel):
    kind: Literal['setting', 'snag', 'snag_step', 'snag_edit', 'checklist', 'check', 'report', 'drawing_use', 'pin', 'pin_review', 'lineup']
    data: dict[str, Any]
    request_key: str = Field(min_length=8, max_length=100)


class PhotoIn(BaseModel):
    project_id: int
    owner_kind: Literal['snag', 'report', 'check']
    owner_id: int | None = None
    owner_key: str | None = Field(default=None, min_length=8, max_length=100)   # the request key the snag, report or check was saved with
    item_no: int | None = Field(default=None, ge=0, le=R.MAX_CHECK_ITEMS)
    slot: str = ''
    filename: str = Field(default='photo.jpg', max_length=120)
    base64: str = Field(min_length=8, max_length=12_000_000)
    markup: dict[str, Any] | None = None         # drawn on the phone before the photo was sent


class MarkupIn(BaseModel):
    photo_kind: Literal['snag', 'site']
    photo_id: int
    markup: dict[str, Any]


def _names(db):
    return {u.id: u.display_name or u.username for u in db.scalars(select(User))}


def _iso(value):
    return value.isoformat() if value else ''


def _project_or_404(db, user, project_id):
    project = db.get(Project, project_id)
    if project is None or project.deleted_at or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    return project


def markups(db, project_id):
    """{(kind, photo): the newest drawing over it}. A drawing that was taken away again is not in it."""
    out = {}
    for m in db.scalars(select(PhotoMarkup).where(PhotoMarkup.project_id == project_id).order_by(PhotoMarkup.id)):
        out[(m.photo_kind, m.photo_id)] = {'height': m.height, 'shapes': m.shapes}
    return {k: v for k, v in out.items() if v['shapes']}


def _photos(db, project_id):
    out, marks = {}, markups(db, project_id)
    for p in db.scalars(select(SnagPhoto).where(SnagPhoto.project_id == project_id).order_by(SnagPhoto.id)):
        out.setdefault(('snag', p.record_id), []).append({'id': p.id, 'slot': p.slot, 'url': f'/api/snag-photos/{p.id}/file', 'markup': marks.get(('snag', p.id))})
    for p in db.scalars(select(SitePhoto).where(SitePhoto.project_id == project_id).order_by(SitePhoto.id)):
        out.setdefault((p.owner_kind, p.owner_id), []).append({'id': p.id, 'item_no': p.item_no, 'url': f'/api/site/photos/{p.id}/file', 'markup': marks.get(('site', p.id))})
    return out


def snag_out(record, side, names, contractors, photos, sent_back):
    d = record.data or {}
    status = str(d.get('issue_status') or 'Open')
    owner = d.get('owner')
    return {
        'id': record.id, 'title': str(d.get('title') or f'Snag #{record.id}'), 'severity': d.get('severity') or 'Medium', 'status': status,
        'status_word': R.STATUS_WORDS.get(status, status), 'due_date': d.get('due_date') or '', 'owner': owner, 'owner_name': names.get(owner, ''),
        'raised_by': names.get(d.get('raised_by'), ''), 'created_at': _iso(record.created_at), 'resolution': d.get('resolution') or '',
        'detail': side.detail if side else '', 'place': side.place if side else '', 'trade': side.trade if side else '',
        'contractor_id': side.contractor_id if side else None, 'contractor': contractors.get(side.contractor_id, '') if side else '',
        'fixed_by': side.fixed_by if side else None, 'fixed_by_name': names.get(side.fixed_by, '') if side else '',
        'verified_by_name': names.get(side.verified_by, '') if side else '', 'sent_back': sent_back if status in ('Open', 'In progress') else '',
        'photos': photos,
    }


def site_snags(db, project_id, names=None, *, closed=SHOWN_CLOSED):
    """Every open snag of the project and the newest finished ones, newest first."""
    names = names or _names(db)
    records = db.scalars(select(FlexibleRecord).where(FlexibleRecord.record_type == R.SNAG, FlexibleRecord.project_id == project_id,
                                                      FlexibleRecord.deleted_at.is_(None)).order_by(FlexibleRecord.id.desc())).all()
    sides = {s.record_id: s for s in db.scalars(select(SiteSnag).where(SiteSnag.project_id == project_id))}
    contractors = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_({s.contractor_id for s in sides.values() if s.contractor_id} or {-1})))}
    photos, back = _photos(db, project_id), {}
    for e in db.scalars(select(SiteSnagEvent).where(SiteSnagEvent.project_id == project_id).order_by(SiteSnagEvent.id)):
        back[e.record_id] = e.note if e.step in ('sent_back', 'reopened') else back.get(e.record_id, '')
    out, finished = [], 0
    for r in records:
        if (r.data or {}).get('issue_status') == 'Closed':
            finished += 1
            if closed is not None and finished > closed:
                continue
        out.append(snag_out(r, sides.get(r.id), names, contractors, photos.get(('snag', r.id), []), back.get(r.id, '')))
    return out


def _checks(db, project_id, names, photos, made):
    rows = db.scalars(select(SiteCheck).where(SiteCheck.project_id == project_id).order_by(SiteCheck.id.desc()).limit(40)).all()
    templates = {t.id: t for t in db.scalars(select(SiteCheckTemplate).where(SiteCheckTemplate.id.in_({c.template_id for c in rows} or {-1})))}
    out = []
    for c in rows:
        t, answers = templates[c.template_id], R.latest_answers(db, c.id)
        out.append({'id': c.id, 'template_id': t.id, 'name': t.name, 'version': t.version, 'trade': t.trade, 'place': c.place, 'by': names.get(c.created_by, ''),
                    'created_at': _iso(c.created_at), 'photos': photos.get(('check', c.id), []),
                    'items': [{'no': n, 'text': text, 'result': answers[n].result if n in answers else '', 'note': answers[n].note if n in answers else '',
                               'by': names.get(answers[n].user_id, '') if n in answers else '', 'at': _iso(answers[n].created_at) if n in answers else '',
                               'snag_id': made.get((c.id, n))} for n, text in enumerate(t.items)]})
    return out


DRAWING_FILES = ('.pdf', '.png', '.jpg', '.jpeg', '.webp')


def site_drawings(db, project_id, names):
    """The register for the site: one row for each drawing number, the revision in use first, every other revision after it, with pins."""
    rows = db.scalars(select(DrawingRevision).where(DrawingRevision.project_id == project_id).order_by(DrawingRevision.id.desc())).all()
    files = {x.id: x.name for x in db.scalars(select(Document).where(Document.id.in_({r.document_id for r in rows if r.document_id} or {-1})))}
    use = {u.drawing_id: u for u in db.scalars(select(DrawingSiteUse).where(DrawingSiteUse.project_id == project_id))}
    asked = {(i.after_data or {}).get('drawing_id') for i in db.scalars(select(ApprovalTicketItem).where(
        ApprovalTicketItem.item_type == 'sitework_drawing_use', ApprovalTicketItem.status == 'pending'))}
    pins = {}
    for p in db.scalars(select(DrawingPin).where(DrawingPin.project_id == project_id).order_by(DrawingPin.id)):
        pins.setdefault(p.drawing_id, []).append({'id': p.id, 'snag_id': p.record_id, 'page': p.page, 'x': p.x, 'y': p.y})
    for t in db.scalars(select(Task).where(Task.project_id == project_id, Task.task_type == 'drawing_pin', Task.deleted_at.is_(None),
                                           Task.status.notin_(CLOSED_TASK_STATUSES))):      # pins made as tasks before site work: shown, never counted as snags
        f = t.type_fields or {}
        try:
            pins.setdefault(int(f['revision_id']), []).append({'id': None, 'task_id': t.id, 'title': t.title, 'page': int(f['page']),
                                                               'x': round(float(f['x']) * PIN_SCALE / 100), 'y': round(float(f['y']) * PIN_SCALE / 100)})
        except (KeyError, TypeError, ValueError):
            continue
    review = R.pins_to_review(db, project_id)
    groups = {}
    for r in rows:
        name = files.get(r.document_id, '')
        mark = use.get(r.id)
        groups.setdefault(R.drawing_key(r.drawing_no), []).append({
            'id': r.id, 'no': r.drawing_no, 'title': r.title, 'discipline': r.discipline, 'revision': r.revision, 'status': r.status, 'in_use': bool(mark),
            'issued_by': names.get(mark.issued_by, '') if mark else '', 'issued_at': _iso(mark.issued_at) if mark else '', 'asked': r.id in asked,
            'viewable': name.lower().endswith(DRAWING_FILES), 'has_file': bool(r.document_id or r.file_link), 'pins': pins.get(r.id, []),
            'review': [{'id': p.id, 'snag_id': p.record_id, 'page': p.page, 'x': p.x, 'y': p.y, 'from_id': p.drawing_id} for p in review.get(r.id, [])]})
    out = []
    for revisions in groups.values():
        current = next((r for r in revisions if r['in_use']), None)
        for r in revisions:
            r['replaced'] = bool(current and not r['in_use'] and r['id'] < current['id'])
        lead = current or revisions[0]
        issued = [r for r in revisions if r['status'] == 'issued_gfc']
        out.append({'no': lead['no'], 'title': lead['title'], 'discipline': lead['discipline'], 'in_use_id': current['id'] if current else None,
                    'choose': not current and bool(issued), 'revisions': revisions})
    return sorted(out, key=lambda g: g['no'].casefold())


@router.get('/home')
def site_home(project_id: int | None = None, user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    """Everything the site screens show for one project. No amounts, clients or phone numbers are in it."""
    allowed = visible_project_ids(db, user)
    q = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    projects = [p for p in db.scalars(q) if allowed is None or p.id in allowed]
    off = set(db.scalars(select(SiteSetting.project_id).where(SiteSetting.enabled.is_(False))))
    on = {p.id for p in projects} - off                     # on for every project unless a manager switched it off
    today = R._today().isoformat()
    out = {'today': today, 'can_manage': user.role in APPROVER_ROLES, 'can_report': user.role in SITE_UPDATE_ROLES, 'me': user.id,
           'snags_ready': R.snags_ready(db),
           'projects': [{'id': p.id, 'name': p.name, 'on': p.id in on} for p in projects], 'check_results': list(CHECK_RESULTS), 'project': None}
    if project_id is None:
        first = next((p for p in projects if p.id in on), None)
        if first is None:
            return out
        project_id = first.id
    project = _project_or_404(db, user, project_id)
    out['project'] = {'id': project.id, 'name': project.name, 'on': project.id in on}
    if project.id not in on:
        return out
    names = _names(db)
    photos = _photos(db, project.id)
    made = {(s.source_id, s.source_item): s.record_id for s in db.scalars(select(SiteSnag).where(SiteSnag.project_id == project.id, SiteSnag.source == 'check'))}
    members = set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)))
    areas = db.scalars(select(ProjectArea).where(ProjectArea.project_id == project.id, ProjectArea.archived.is_(False)).order_by(ProjectArea.zone, ProjectArea.name)).all()
    reports = db.scalars(select(SiteReport).where(SiteReport.project_id == project.id, SiteReport.deleted_at.is_(None)).order_by(SiteReport.id.desc()).limit(14)).all()
    parts, earlier = site_report_facts.facts(db, reports), site_report_facts.earlier_versions(db, [r.id for r in reports])
    out['project'].update(
        snags=site_snags(db, project.id, names),
        checks=_checks(db, project.id, names, photos, made),
        reports=[{'id': r.id, 'date': site_report_facts.report_day(r), 'note': r.note,
                  'photos': [ph for rid in (r.id, *earlier[r.id]) for ph in photos.get(('report', rid), [])],
                  'people': None, 'problems': '', 'workers': [], 'work': [], 'plan': [], **parts.get(r.id, {}),
                  'by': names.get(parts.get(r.id, {}).get('created_by'), ''),
                  'can_correct': user.role in APPROVER_ROLES or (user.role in SITE_UPDATE_ROLES and parts.get(r.id, {}).get('created_by') == user.id)}
                 for r in reports],
        open_plan=site_report_facts.open_plan(db, project.id, R._today()),
        next_day=site_report_facts.next_working_day(db, R._today()).isoformat(),
        tasks=[{'id': i, 'name': t} for i, t in db.execute(select(Task.id, Task.title).where(
            Task.project_id == project.id, Task.deleted_at.is_(None), Task.status.not_in(CLOSED_TASK_STATUSES)).order_by(Task.title).limit(300))],
        rooms=[{'id': a.id, 'name': ' / '.join(x for x in (a.zone, a.name) if x)} for a in areas if a.kind == 'room'],
        trades=[{'id': a.id, 'name': a.name} for a in areas if a.kind == 'trade'],
        firm_trades=firm_trades(db),
        contractors=[{'id': i, 'name': n} for i, n in db.execute(select(Party.id, Party.name).where(Party.deleted_at.is_(None), Party.id.in_(
            select(ProjectParty.party_id).where(ProjectParty.project_id == project.id, ProjectParty.removed_at.is_(None),
                                                ProjectParty.role.in_(('vendor', 'contractor'))))).order_by(Party.name)).all()],
        people=[{'id': u.id, 'name': names[u.id]} for u in db.scalars(select(User).where(User.active.is_(True), User.role.in_(WORK_ROLES)))
                if u.id in members or u.role in ALL_PROJECTS_ROLES],
        drawings=site_drawings(db, project.id, names),
        checklists=[{'id': t.id, 'name': t.name, 'trade': t.trade, 'version': t.version, 'items': t.items} for t in R.live_templates(db)],
    )
    return out


@router.get('/snags.pdf')
def snag_list_pdf(project_id: int, show: Literal['open', 'check', 'done', 'all'] = 'open', photos: bool = False, contractor_id: int | None = None,
                  user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    """The list a person downloads and hands over. StudioOS never sends it by itself."""
    from .db import AccountingEntity
    project = _project_or_404(db, user, project_id)
    if not R.enabled(db, project.id):
        raise HTTPException(409, 'Site work is switched off for this project')
    rows = snag_pdf.chosen(site_snags(db, project.id, closed=None), show, contractor_id)
    contractor = next((s['contractor'] for s in rows if s['contractor']), '') if contractor_id is not None else ''
    company = db.get(AccountingEntity, project.company_id) if project.company_id else None
    files = {p.id: p.sha256 for p in db.scalars(select(SnagPhoto).where(SnagPhoto.project_id == project.id))} if photos else {}
    pdf = snag_pdf.render(db, project.name, company.name if company else '', rows, show=show, photos=photos, contractor=contractor, today=R._today().isoformat(),
                          photo_path=lambda i: os.path.join(photo_root(), files[i]) if i in files else None)
    return Response(content=pdf, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="snags-{project.id}.pdf"', 'X-Content-Type-Options': 'nosniff'})


@router.get('/snags/{record_id}')
def site_snag(record_id: int, user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    r = db.get(FlexibleRecord, record_id)
    if r is None or r.record_type != R.SNAG or r.deleted_at or r.project_id is None or not can_access_project(db, user, r.project_id) or not R.enabled(db, r.project_id):
        raise HTTPException(404, 'Snag not found')
    names = _names(db)
    side = db.get(SiteSnag, r.id)
    contractor = db.get(Party, side.contractor_id) if side and side.contractor_id else None
    steps = [{'step': 'reported', 'by': names.get((r.data or {}).get('raised_by'), ''), 'at': _iso(r.created_at), 'note': ''}]
    events = db.scalars(select(SiteSnagEvent).where(SiteSnagEvent.record_id == r.id).order_by(SiteSnagEvent.id)).all()
    steps += [{'step': e.step, 'by': names.get(e.user_id, ''), 'at': _iso(e.created_at), 'note': e.note} for e in events]
    moves = [e for e in events if e.step in R.STEPS]           # a comment or a correction moves nothing
    back = moves[-1].note if moves and moves[-1].step in ('sent_back', 'reopened') else ''
    marks = markups(db, r.project_id)
    photos = [{'id': p.id, 'slot': p.slot, 'markup': marks.get(('snag', p.id)), 'url': f'/api/snag-photos/{p.id}/file', 'by': names.get(p.user_id, ''), 'at': _iso(p.created_at)}
              for p in db.scalars(select(SnagPhoto).where(SnagPhoto.record_id == r.id).order_by(SnagPhoto.id))]
    return {'snag': snag_out(r, side, names, {contractor.id: contractor.name} if contractor else {}, photos, back), 'steps': steps,
            'can_change': R.may_correct(user, r) and str((r.data or {}).get('issue_status') or 'Open') != 'Closed',
            'project_id': r.project_id, 'has_after_photo': R.has_after_photo(db, r.id)}


def _saved_id(db, ticket_id):
    """The record a committed ticket made or changed, or None while it still waits."""
    return db.scalar(select(TicketRecordEvent.entity_id).join(ApprovalTicket, ApprovalTicket.id == TicketRecordEvent.ticket_id).where(
        TicketRecordEvent.ticket_id == ticket_id, ApprovalTicket.status == 'committed').order_by(TicketRecordEvent.id))


@router.post('/save')
def site_save(v: SaveIn, user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    from .main import _manual_draft, _maybe_direct_save
    kind = 'sitework_' + v.kind
    if not R.allowed_role(kind, v.data, user.role):
        raise HTTPException(403, 'Your role cannot do this. Ask a manager')
    if v.kind != 'checklist':
        _project_or_404(db, user, v.data.get('project_id') if type(v.data.get('project_id')) is int else -1)
    try:
        drafted = _manual_draft(db, user, kind, v.data, evidence='Saved on the Site work screen', request_key=v.request_key)
    except ValueError as e:
        raise HTTPException(422, str(e))
    done = _saved_id(db, drafted['ticket_id'])
    if done is None:
        drafted = _maybe_direct_save(db, user, kind, drafted, direct_save=True, note='Saved on the Site work screen')
        done = _saved_id(db, drafted['ticket_id'])
    return {'saved': done is not None, 'id': done, 'ticket_id': drafted['ticket_id']}


def _owner_id(db, user, v):
    if v.owner_id is not None:
        return v.owner_id
    if not v.owner_key:
        raise HTTPException(422, 'Say what this photo belongs to')
    from .main import _form_session_id
    ticket_id = db.scalar(select(ApprovalTicket.id).where(ApprovalTicket.session_id == _form_session_id(user, 'sitework_' + v.owner_kind, v.owner_key)))
    done = _saved_id(db, ticket_id) if ticket_id else None
    if done is None:
        raise HTTPException(425, 'The record this photo belongs to is not saved yet')      # the phone keeps the photo and tries again
    return done


@router.post('/photos')
def add_site_photo(v: PhotoIn, user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    _project_or_404(db, user, v.project_id)
    if not R.enabled(db, v.project_id):
        raise HTTPException(409, 'Site work is switched off for this project')
    owner_id = _owner_id(db, user, v)
    if v.owner_kind == 'snag':
        record = db.scalar(select(FlexibleRecord).where(FlexibleRecord.id == owner_id, FlexibleRecord.record_type == R.SNAG,
                           FlexibleRecord.project_id == v.project_id, FlexibleRecord.deleted_at.is_(None)).with_for_update())
        if record is None:
            raise HTTPException(404, 'Snag not found')
        if (record.data or {}).get('issue_status') == 'Closed':
            raise HTTPException(409, 'This snag is verified. Reopen it before adding photos')
        if v.slot not in SLOTS:
            raise HTTPException(422, 'The slot is before or after')
        model, mine = SnagPhoto, (SnagPhoto.record_id == owner_id)
    else:
        owner = db.get({'report': SiteReport, 'check': SiteCheck}[v.owner_kind], owner_id)
        if owner is None or owner.project_id != v.project_id or getattr(owner, 'deleted_at', None):
            raise HTTPException(404, 'The record this photo belongs to was not found')
        model, mine = SitePhoto, (SitePhoto.owner_kind == v.owner_kind) & (SitePhoto.owner_id == owner_id)
    try:
        markup = R.clean_markup(v.markup) if v.markup else None
    except ValueError as e:
        raise HTTPException(422, str(e))
    try:
        data = base64.b64decode(v.base64, validate=True)
        info = I.check_file(data, v.filename)
    except (binascii.Error, ValueError, I.IntakeError) as e:
        raise HTTPException(422, str(e) if isinstance(e, I.IntakeError) else 'The photo could not be read')
    if info['media_type'] not in IMAGE_TYPES:
        raise HTTPException(422, 'Only JPEG and PNG photos are accepted')
    same = select(model).where(mine, model.user_id == user.id, model.sha256 == info['sha256'],
                               model.slot == v.slot if model is SnagPhoto else model.item_no.is_(v.item_no) if v.item_no is None else model.item_no == v.item_no)
    row = db.scalar(same)
    if row is None:
        if db.scalar(select(func.count(model.id)).where(mine)) >= (PER_SNAG if model is SnagPhoto else PER_OWNER):
            raise HTTPException(409, f'At most {PER_OWNER} photos fit here')
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
        if sum(db.scalar(select(func.count(m.id)).where(m.user_id == user.id, m.created_at >= since)) for m in (SnagPhoto, SitePhoto)) >= PER_DAY:
            raise HTTPException(429, f'You have added {PER_DAY} photos in 24 hours. The rest can go tomorrow')
        I.store(data, photo_root())
        common = dict(project_id=v.project_id, user_id=user.id, sha256=info['sha256'], media_type=info['media_type'], size_bytes=info['size_bytes'],
                      filename=info['filename'])
        row = SnagPhoto(record_id=owner_id, slot=v.slot, **common) if model is SnagPhoto else SitePhoto(
            owner_kind=v.owner_kind, owner_id=owner_id, item_no=v.item_no, **common)
        db.add(row)
        db.flush()
        if markup and markup['shapes']:
            db.add(PhotoMarkup(project_id=v.project_id, photo_kind='snag' if model is SnagPhoto else 'site', photo_id=row.id, user_id=user.id, **markup))
        add_audit(db, 'site_photo', v.owner_kind, owner_id, f'Photo #{row.id} added', actor=user.username)
        db.commit()
    return {'id': row.id, 'owner_id': owner_id, 'url': f'/api/snag-photos/{row.id}/file' if model is SnagPhoto else f'/api/site/photos/{row.id}/file'}


@router.post('/markups')
def mark_photo(v: MarkupIn, user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    """Draw over a photo that is already saved. The photo stays as it is and earlier drawings are kept; a verified snag's photos are settled."""
    photo = db.get(SnagPhoto if v.photo_kind == 'snag' else SitePhoto, v.photo_id)
    if photo is None or photo.project_id is None or not can_access_project(db, user, photo.project_id) or not R.enabled(db, photo.project_id):
        raise HTTPException(404, 'Photo not found')
    if v.photo_kind == 'snag' and ((db.get(FlexibleRecord, photo.record_id).data or {}).get('issue_status')) == 'Closed':
        raise HTTPException(409, 'This snag is verified. Reopen it before drawing on its photos')
    try:
        clean = R.clean_markup(v.markup)
    except ValueError as e:
        raise HTTPException(422, str(e))
    row = PhotoMarkup(project_id=photo.project_id, photo_kind=v.photo_kind, photo_id=photo.id, user_id=user.id, **clean)
    db.add(row)
    db.flush()
    add_audit(db, 'photo_markup', f'{v.photo_kind}_photo', photo.id, f'Drawing #{row.id} over the photo, {len(clean["shapes"])} marks', actor=user.username)
    db.commit()
    return {'id': row.id, 'markup': clean if clean['shapes'] else None}


@router.get('/photos/{photo_id}/file')
def site_photo_file(photo_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(SitePhoto, photo_id)
    if p is None or p.owner_kind not in SITE_PHOTO_OWNERS or user.role not in WORK_ROLES or not can_access_project(db, user, p.project_id):
        raise HTTPException(404, 'Photo not found')
    path = os.path.join(photo_root(), p.sha256)
    if not os.path.isfile(path):
        raise HTTPException(404, 'Photo not found')
    return FileResponse(path, media_type=p.media_type, headers={'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; sandbox",
                                                                'Cache-Control': 'private, max-age=3600'})


# ---------------------------------------------------------------- drawing pages

def _drawing(db, user, drawing_id):
    row = db.get(DrawingRevision, drawing_id)
    if row is None or user.role not in WORK_ROLES or not can_access_project(db, user, row.project_id) or not R.enabled(db, row.project_id):
        raise HTTPException(404, 'Drawing not found')
    doc = db.get(Document, row.document_id) if row.document_id else None
    if doc is None or doc.project_id != row.project_id or not (doc.name or '').lower().endswith(DRAWING_FILES):
        raise HTTPException(422, 'This revision has no PDF or picture to show')
    return row, doc


def _digest(doc):
    """The file's fingerprint from its stored name; approved_source checks the file itself before a page is made."""
    return str(doc.relative_path or '').rsplit('/', 1)[-1]


def _lineup(db, a, b, page, other_page):
    row = db.scalar(select(DrawingLineup).where(DrawingLineup.drawing_id == a, DrawingLineup.other_id == b, DrawingLineup.page == page,
                                                DrawingLineup.other_page == other_page).order_by(DrawingLineup.id.desc()))
    return row.points if row else None


def _page_key(db, user, drawing_id, page, against, other_page):
    row, doc = _drawing(db, user, drawing_id)
    other = fit = None
    if against is not None:
        newer, other = _drawing(db, user, against)
        if newer.project_id != row.project_id or newer.id == row.id:
            raise HTTPException(422, 'Choose two revisions of the same project')
        fit = _lineup(db, row.id, newer.id, page, other_page)
    try:
        return drawing_sheets.sheet_key(_digest(doc), page, _digest(other) if other else '', other_page, fit), doc, other, fit
    except drawing_sheets.SheetError as e:
        raise HTTPException(422, str(e))


@router.get('/drawings/{drawing_id}/sheet')
def drawing_sheet(drawing_id: int, page: int = 1, against: int | None = None, other_page: int = 1, user: User = Depends(permit(*WORK_ROLES)),
                  db: Session = Depends(get_db)):
    """The sizes of one page, prepared on first use. With `against` it is the comparison of this revision with a newer one."""
    key, doc, other, fit = _page_key(db, user, drawing_id, page, against, other_page)
    ready = drawing_sheets.kept(key)
    if ready is None:
        from .intake_documents import approved_source
        try:
            sources = [(str(approved_source(db, d)[0]), d.name.lower().endswith('.pdf')) for d in (doc, other) if d is not None]
        except ValueError as e:
            raise HTTPException(404, str(e))
        db.rollback()                                  # nothing is held in the database while the page is drawn
        try:
            ready = drawing_sheets.prepare(key, sources[0], page, sources[1] if other else None, other_page, fit)
        except drawing_sheets.SheetBusy:
            raise HTTPException(503, 'Another drawing is being prepared. Try again in a moment')
        except drawing_sheets.SheetError as e:
            raise HTTPException(422, str(e))
    return {**ready, 'key': key, 'fit': fit}


@router.get('/drawings/{drawing_id}/tile')
def drawing_tile(drawing_id: int, level: int, col: int, row: int, page: int = 1, against: int | None = None, other_page: int = 1,
                 user: User = Depends(permit(*WORK_ROLES)), db: Session = Depends(get_db)):
    key = _page_key(db, user, drawing_id, page, against, other_page)[0]
    path = drawing_sheets.tile_path(key, level, col, row)
    if path is None:
        raise HTTPException(404, 'Open the drawing again')
    return FileResponse(path, media_type='image/png', headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, max-age=86400'})
