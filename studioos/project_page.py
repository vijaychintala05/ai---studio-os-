"""One project's home (App Flows map: Project page): the title block, health, and sections Tasks, Snags, Site, Money, Files and People.
Read-only. A person sees only projects they may access (a project they cannot see is a 404), and only the sections their role allows:
site engineers never see Money; Accounts sees Money only; the other roles see every section. Money is read from approved entries."""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .chart_of_accounts import local_date as _firm_date   # stored UTC times read as the firm's day
from . import rhythm_core as core
from . import form_fields
from .access import can_access_project, visible_project_ids
from .db import Document, FlexibleRecord, Project, ProjectMember, SiteReport, Task, User
from .deps import get_db
from .project_links import project_link_values
from .project_parties import active_contacts, contact_options
from .security import current_user
from .work_rules import active_links

router = APIRouter(prefix='/api/projects', tags=['Project page'])

SECTIONS = ('tasks', 'snags', 'site', 'money', 'files', 'people')
from .roles import MONEY_READ_ROLES as MONEY_ROLES
LIMIT = 10
TASK_TAB_LIMIT = 1000
SITE_LIMIT = 30
SNAG_SEVERITY_RANK = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3}


def _snag_order(r):
    data = r.data or {}
    due = str(data.get('due_date') or '')
    return (not due, due, SNAG_SEVERITY_RANK.get(str(data.get('severity') or '').casefold(), 4), -r.id)


def _short(text, limit):
    """Cut long text at a word, and say so with an ellipsis, so a cut note never looks finished."""
    text = str(text or '')
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0] if ' ' in text[:limit] else text[:limit]
    return cut.rstrip(' ,.;:') + '…'
from .work_rules_core import SNAG_CLOSED_STATUSES as SNAG_CLOSED   # statuses of the Work pack issue record that need no more work


def sections_for(role):
    if role == 'accounts':
        return ['money']
    return [s for s in SECTIONS if s != 'money' or role in MONEY_ROLES]


def _open_snags(db, project_ids):
    """Open issue records of these projects, newest first."""
    found = db.scalars(select(FlexibleRecord).where(FlexibleRecord.record_type == 'work_issue', FlexibleRecord.project_id.in_(project_ids or [-1]),
                                                    FlexibleRecord.deleted_at.is_(None)).order_by(FlexibleRecord.id.desc()))
    return [r for r in found if str((r.data or {}).get('issue_status', '')).casefold() not in SNAG_CLOSED]


def _stages():
    from .project_budget import PROJECT_STAGES
    return list(PROJECT_STAGES)


def books_people(db, project, already_listed):
    """The linked client, and suppliers with a purchase order, bill or expense on this project that are not already
    listed as project contacts. Names only; amounts stay in Money."""
    from sqlalchemy import union
    from .db import FinanceDirectBill, FinanceDirectBillLine, FinanceExpense, FinancePurchaseOrder, GLLine, Party

    client = db.get(Party, project.client_id) if project.client_id else None
    ids = union(
        select(FinancePurchaseOrder.supplier_id).where(FinancePurchaseOrder.project_id == project.id),
        select(FinanceDirectBill.supplier_id).join(FinanceDirectBillLine, FinanceDirectBillLine.bill_id == FinanceDirectBill.id)
        .where(FinanceDirectBillLine.project_id == project.id),
        select(FinanceExpense.vendor_id).where(FinanceExpense.project_id == project.id, FinanceExpense.vendor_id.is_not(None)),
        select(GLLine.supplier_id).where(GLLine.project_id == project.id, GLLine.supplier_id.is_not(None)),
    ).subquery()
    suppliers = db.scalars(select(Party).where(Party.id.in_(select(ids.c[0])), Party.deleted_at.is_(None),
                                               Party.id.not_in(already_listed or {-1})).order_by(Party.name)).all()
    return {'client': {'id': client.id, 'name': client.name} if client and not client.deleted_at else None,
            'books_suppliers': [{'id': s.id, 'name': s.name} for s in suppliers]}


def _today():
    from . import universal_engine as u
    return u._today()


@router.get('/register')
def project_register(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The Projects list: for each project this person may see, its health, open work and latest site report. Read-only.
    Health and snags come from the same rules as the project page; roles without those sections get none of them."""
    from .project_budget import PROJECT_STAGES
    allowed = sections_for(user.role)
    ids = visible_project_ids(db, user)
    from .project_budget import is_closed_stage
    from .schedule_rules import calendar
    query = select(Project.id, Project.stage, Project.end_date).where(Project.deleted_at.is_(None))
    if ids is not None:
        query = query.where(Project.id.in_(ids or {-1}))
    found = list(db.execute(query))
    ids = [r[0] for r in found]
    today = _today()
    # A finished or cancelled project is listed last and never counts as needing attention.
    rows = {i: {'id': i, 'closed': is_closed_stage(stage)} for i, stage, _ in found}
    ends, cal = {i: end for i, _, end in found}, calendar(db)
    from .project_updates import written_healths
    written = written_healths(db, ids) if 'tasks' in allowed else {}
    if 'tasks' in allowed:
        tasks = {}
        for t in db.scalars(select(Task).where(Task.project_id.in_(ids or [-1]), Task.deleted_at.is_(None)).order_by(Task.due_date, Task.id)):
            tasks.setdefault(t.project_id, []).append({'id': t.id, 'title': t.title, 'start': t.start_date, 'due': t.due_date, 'status': t.status, 'assignee': t.assignee or ''})
        links = active_links(db, {t['id'] for group in tasks.values() for t in group})
        for i in ids:
            mine = tasks.get(i, [])
            health = core.with_update(core.project_health(mine, links, today, cal=cal, finish_by=ends.get(i)), written.get(i))
            by_id = {t['id']: t for t in mine}
            blocking = health.get('blocking')
            upcoming = sorted((t for t in mine if t['status'] not in core.CLOSED), key=lambda t: (not t['due'], t['due'] or '', t['id']))
            first = (by_id.get(blocking['task_id']) if blocking else None) or (upcoming[0] if upcoming else None)
            rows[i].update(status=health['status'], tasks=len(mine), open=health['open'], overdue=health['overdue'],
                           next={k: first[k] for k in ('title', 'due', 'assignee')} if first else None)
    if 'snags' in allowed:
        for i in ids:
            rows[i]['snags'] = 0
        for r in _open_snags(db, ids):
            rows[r.project_id]['snags'] += 1
    if 'site' in allowed:
        for i in ids:
            rows[i]['last_report'] = ''
        for r in db.scalars(select(SiteReport).where(SiteReport.project_id.in_(ids or [-1]), SiteReport.deleted_at.is_(None))):
            day = r.report_date or _firm_date(r.created_at).isoformat()
            rows[r.project_id]['last_report'] = max(day, rows[r.project_id]['last_report'])
    from .project_updates import latest_updates, pinned_ids
    updates, pins = latest_updates(db, user, ids), pinned_ids(db, user)
    for i in ids:
        if i in pins:
            rows[i]['pinned'] = True
        if i in updates:
            rows[i]['update'] = updates[i]
    return {'today': today.isoformat(), 'stages': list(PROJECT_STAGES), 'projects': list(rows.values())}


@router.get('/{project_id}/page')
def project_page(project_id: int, as_role: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.get(Project, project_id)
    if not p or p.deleted_at or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')          # not confirming that a project you cannot see exists
    role = user.role
    if as_role:                      # Preview as role (owner only): the same page as another role would see it; nothing is changed
        if user.role != 'admin' or as_role not in ('admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'):
            raise HTTPException(403, 'Only the owner can preview as another role')
        role = as_role
    allowed = sections_for(role)
    today = _today()
    # Dated tasks first, earliest due first; tasks with no due date last (the same order on SQLite and PostgreSQL).
    tasks = sorted(db.scalars(select(Task).where(Task.project_id == p.id, Task.deleted_at.is_(None))).all(),
                   key=lambda t: (not t.due_date, t.due_date or '', t.id))
    from .schedule_rules import calendar
    rows = [{'id': t.id, 'title': t.title, 'start': t.start_date, 'due': t.due_date, 'status': t.status} for t in tasks]
    from .project_updates import written_healths
    health = core.with_update(core.project_health(rows, active_links(db, {r['id'] for r in rows}), today, cal=calendar(db), finish_by=p.end_date),
                              written_healths(db, [p.id]).get(p.id))
    open_tasks = [r for r in rows if r['status'] not in core.CLOSED]
    overdue = [r for r in open_tasks if core._date(r['due']) and core._date(r['due']) < today]
    from . import project_budget
    links = project_link_values(db, [project_id], include_company=role in MONEY_ROLES)
    approved_budget = project_budget.effective_budget_paise(p)
    can_see_money = 'money' in allowed
    setup_items = project_budget.pending_setup_items(p)
    if not can_see_money:
        setup_items = [item for item in setup_items if item['key'] not in ('budget', 'contract')]
    proj_payload = {
        'id': p.id, 'name': p.name, 'stage': p.stage, 'location': p.location,
        'project_code': p.project_code or '', 'cost_centre': p.cost_centre or '',
        'project_type': p.project_type or '', 'service_type': p.service_type or '',
        'manager': p.manager or '', 'start_date': p.start_date or '', 'end_date': p.end_date or '',
        'description': p.description or '',
        'custom': form_fields.custom_values(db, 'project', [p.id]).get(p.id, []),   # the owner's extra fields, one reader
        'pending_setup': setup_items,
        **links[project_id],
    }
    if can_see_money:
        proj_payload.update({
            'budget_status': p.budget_status or ('approved' if approved_budget is not None else 'not_decided'),
            'approved_budget_paise': approved_budget,
            'contract_value_paise': p.contract_value_paise,
            'contract_status': p.contract_status or 'not_decided',
        })
    widgets = project_budget.dashboard_layout(db, role)
    if not as_role:
        from .work_models import ProjectWidgetOrder
        preference = db.get(ProjectWidgetOrder,(user.id,role))
        if preference:
            positions = {key:i for i,key in enumerate(preference.keys)}
            widgets.sort(key=lambda row:positions.get(row['key'],len(positions)))
    out = {'widgets': widgets, 'project': proj_payload, 'today': today.isoformat(), 'stages': _stages(),
           'health': {'status': health['status'], 'blocking': health.get('blocking')}, 'sections': allowed, 'data': {}, 'as_role': as_role}
    if 'tasks' in allowed:
        from .task_panel import TASK_TYPES, PROJECT_OPERATIONS
        from .work_mgmt_models import BoqItem, ProjectMilestone
        quantities = db.execute(select(BoqItem.unit, func.sum(BoqItem.planned_qty), func.sum(BoqItem.completed_qty))
                                .where(BoqItem.project_id == p.id).group_by(BoqItem.unit).order_by(BoqItem.unit))
        milestone = db.scalar(select(ProjectMilestone).where(ProjectMilestone.project_id == p.id,
            ProjectMilestone.status != 'done', ProjectMilestone.target_date.is_not(None))
            .order_by(ProjectMilestone.target_date, ProjectMilestone.id).limit(1))
        from .project_delivery import directory
        areas, sources = directory(db, p.id, tasks)
        names = {a['id']: ' / '.join(filter(None, (a['zone'], a['name']))) for a in areas}
        assigned = {s['id']: s for s in sources if s['source'] == 'task' and s['revision']}

        def dimensions(t):
            link = assigned.get(t.id)
            if not link:
                return t.room, t.trade
            room = names.get(link['rooms'][0]) if link['rooms'] else ('Whole project' if link['whole_project'] else '')
            return room, names.get(link['trade_id'])

        by_id = {t.id: t for t in tasks}
        overdue_ids = {r['id'] for r in overdue}
        def _pp_task(r):
            t = by_id[r['id']]
            ttype = t.task_type or 'general'
            return {
                **r,
                'assignee': t.assignee or '',
                'overdue': r['id'] in overdue_ids,
                'is_overdue': r['id'] in overdue_ids,
                'start_date': t.start_date or '',
                'due_date': t.due_date or '',
                'priority': t.priority or 'Medium',
                'room': dimensions(t)[0], 'trade': dimensions(t)[1], 'workflow_step': t.workflow_step,
                'task_type': ttype,
                'task_type_label': TASK_TYPES.get(ttype, TASK_TYPES['general'])['label'],
                'tags': list(t.tags or []),
                'collaborators': list(t.collaborators or []),
                'progress': t.progress or 0,
                'description': t.description or '',
                'project_id': p.id,
                'project': p.name,
                'is_personal': False,
                'is_closed': r['status'] in core.CLOSED,
            }
        ordered_open = overdue + [x for x in open_tasks if x not in overdue]
        closed_tasks = [r for r in rows if r['status'] in core.CLOSED]
        completion = {'rooms': {}, 'trades': {}, 'overall': {}}
        for t in tasks:
            if t.status == 'cancelled':
                continue
            for group, name in [('rooms', dimensions(t)[0]), ('trades', dimensions(t)[1]), ('overall', 'All')]:
                counts = completion[group].setdefault(name or 'Unclassified', {'done': 0, 'total': 0})
                counts['total'] += 1
                counts['done'] += int(t.status in core.CLOSED)
        pdfs = {str(i) for i in db.scalars(select(Document.id).where(
            Document.project_id == p.id, func.lower(Document.name).like('%.pdf')))}
        out['data']['tasks'] = {
            'completion': completion, 'areas': areas, 'sources': sources,
            'quantities': [{'unit': unit, 'planned': planned, 'completed': completed}
                           for unit, planned, completed in quantities],
            'milestone': {'title': milestone.title, 'date': milestone.target_date} if milestone else None,
            'register': [{**_pp_task(r), 'pdf': (by_id[r['id']].type_fields or {}).get('document_id') in pdfs, 'fields': by_id[r['id']].type_fields or {}}
                         for r in rows if by_id[r['id']].task_type in PROJECT_OPERATIONS],
            'open': len(open_tasks),
            'overdue': len(overdue),
            'done': len(rows) - len(open_tasks),
            'items': [_pp_task(r) for r in ordered_open[:LIMIT]],
            # The Tasks tab lists, filters and boards every task of the project, not only the first ten.
            'all_items': [_pp_task(r) for r in (ordered_open + closed_tasks)[:TASK_TAB_LIMIT]],
        }
    if 'snags' in allowed:
        # Late and soon-due snags first, then the most severe, so the ten shown are the ones to act on.
        snags = sorted(_open_snags(db, [p.id]), key=_snag_order)
        from .snag_photos import SnagPhoto
        shown = snags[:LIMIT]
        photos = {}
        for ph in db.scalars(select(SnagPhoto).where(SnagPhoto.record_id.in_([r.id for r in shown] or [-1])).order_by(SnagPhoto.id)):
            photos.setdefault(ph.record_id, []).append({'id': ph.id, 'slot': ph.slot, 'url': f'/api/snag-photos/{ph.id}/file'})
        out['data']['snags'] = {'open': len(snags), 'shown': len(shown), 'items': [{'id': r.id, 'title': (r.data or {}).get('title', 'Snag'), 'severity': (r.data or {}).get('severity', ''),
                                                              'due': (r.data or {}).get('due_date', ''), 'photos': photos.get(r.id, [])} for r in shown]}
    if 'site' in allowed:
        # Newest report date first (a report can be written for an earlier day), up to SITE_LIMIT.
        reports = db.scalars(select(SiteReport).where(SiteReport.project_id == p.id, SiteReport.deleted_at.is_(None))).all()
        dated = sorted(((r.report_date or _firm_date(r.created_at).isoformat(), r) for r in reports), key=lambda x: (x[0], x[1].id), reverse=True)
        out['data']['site'] = {'total': len(dated), 'items': [{'id': r.id, 'note': _short(r.note, 300), 'date': day} for day, r in dated[:SITE_LIMIT]]}
    if 'money' in allowed:
        from .operating_totals import portfolio_totals, amounts
        from .money_rules import books_configured
        by_p, _ = portfolio_totals(db, p.id)
        totals = by_p.get(p.id, amounts(0, 0))
        actual, basis = totals['actual_paise'], totals['basis']     # posted Books costs plus approved staff time (E3)
        committed = int(totals['commitments_paise'])
        known = int(totals['known_costs_paise'])
        util_pct = project_budget.budget_position(p, known)['utilisation_pct']
        exp_profit = (p.contract_value_paise - known) if p.contract_value_paise is not None else None
        out['data']['money'] = {
            'budget_paise': approved_budget if approved_budget is not None else 0,
            'approved_budget_paise': approved_budget,
            'budget_status': p.budget_status or ('approved' if approved_budget is not None else 'not_decided'),
            'budget_undecided': approved_budget is None,
            'company_ready': p.company_id is not None,
            'books_ready': books_configured(db),
            'contract_value_paise': p.contract_value_paise,
            'contract_status': p.contract_status or 'not_decided',
            'cost_to_date_paise': actual,
            'posted_cost_paise': totals['posted_paise'],
            'staff_time_cost_paise': totals['staff_time_paise'],
            'committed_paise': committed,
            'known_costs_paise': known,
            'utilisation_pct': util_pct,
            'expected_profit_paise': exp_profit,
            'expense_basis': basis,
            'budget_revisions': project_budget.budget_revisions_for(db, p.id),
            'eligible_invoices': project_budget.eligible_project_invoices(db, p.id),
            'controls': project_budget.get_controls(db),
        }
    if 'files' in allowed:
        docs = db.scalars(select(Document).where(Document.project_id == p.id).order_by(Document.id.desc()).limit(LIMIT)).all()
        total_files = db.scalar(select(func.count(Document.id)).where(Document.project_id == p.id)) or 0
        out['data']['files'] = {'items': [{'id': d.id, 'name': d.name, 'type': d.doc_type} for d in docs], 'total': total_files}
    if 'people' in allowed:
        # people who left (account switched off) are listed last and marked, so the team list is not mistaken for who works here now
        members = sorted(db.scalars(select(User).join(ProjectMember, ProjectMember.user_id == User.id).where(ProjectMember.project_id == p.id)).all(),
                         key=lambda u: (not u.active, (u.display_name or u.username).casefold()))
        by_name = {}
        for t in tasks:
            if t.status not in core.CLOSED and t.assignee:
                by_name[t.assignee] = by_name.get(t.assignee, 0) + 1
        out['data']['people'] = {'members': [{'name': u.display_name or u.username, 'role': u.role, 'active': bool(u.active)} for u in members],
                                 'open_tasks_by_person': [{'name': n, 'open': c} for n, c in sorted(by_name.items())],
                                 'contacts': [{'id': link.id, 'party_id': party.id, 'name': party.name, 'role': link.role}
                                              for link, party in active_contacts(db, [p.id])]}
        from .roles import CONTACT_ROLES
        out['data']['people']['books_hidden'] = True       # so the screen never says there are none when it may not show them
        if role in CONTACT_ROLES:
            # The project's client and the suppliers Books has on it, so People matches Books (BOOKS_PROJECTS_GAPS A6, E2).
            out['data']['people'].update(books_hidden=False, **books_people(db, p, {party.id for _, party in active_contacts(db, [p.id])}))
        if not as_role and role in ('admin', 'manager'):
            out['data']['people']['contact_options'] = contact_options(db)
    from .project_delivery import enrich_delivery
    enrich_delivery(db, p.id, role, out)
    if "tasks" in allowed:
        from .project_rules import current, weighted
        plan = current(db,p.id,"weights").get(0)
        if plan:
            out["data"]["tasks"]["weighted"] = weighted(plan,tasks)
    return out


@router.put('/preferences/widget-order')
def save_widget_order(keys: list[str], user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .project_budget import dashboard_layout
    from .work_models import ProjectWidgetOrder
    allowed = {r['key'] for r in dashboard_layout(db,user.role)}
    if keys and (len(keys)!=len(allowed) or set(keys)!=allowed):
        raise HTTPException(409,'Available widgets changed. Refresh the dashboard and try again.')
    db.merge(ProjectWidgetOrder(user_id=user.id,role=user.role,keys=keys))
    db.commit()
    return {'keys':keys}
