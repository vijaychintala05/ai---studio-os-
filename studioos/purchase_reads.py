"""Read-only answers about purchasing and the BOQ, for chat. Nothing here changes data.

Four reports (the owner's list of 9 Dec 2026): BOQ balance for a project, the last three rates for an item, the projects
touched by one supplier's open orders, and the orders not yet fully billed. Rules every one follows:
- only projects the person may see (access.visible_project_ids); an empty scope shows nothing;
- "still to bill" is the same number the Books screens use (direct_bills.po_billed_paise);
- item names are compared with po_rules_core.item_key, so "Plywood 18 mm" and "18mm plywood" are one item;
- missing details are asked for, never guessed. StudioOS tracks billing; it does not track delivery for most orders,
  and the answer says so.
"""
from __future__ import annotations

from sqlalchemy import func, select

from . import po_rules_core as core
from .access import visible_project_ids
from .db import FinancePurchaseOrder, Party, Project
from .direct_bills import po_billed_paise
from .money_format import inr_with_paise as rs
from .po_models import PoLine
from .work_mgmt_models import BoqItem

REPORTS = ('boq_balance', 'last_rates', 'supplier_exposure', 'open_orders')
LINES_SHOWN = 20


def _reply(text, questions=None):
    out = {'text': text, 'links': [{'label': 'Open Projects', 'view': 'projects', 'kind': 'screen'}]}
    if questions:
        out['questions'] = list(questions)
    return out


def _scope(db, user):
    """The project ids this person may see; None means all. An empty set shows nothing."""
    return visible_project_ids(db, user)


def _in_scope(query, column, allowed):
    return query if allowed is None else query.where(column.in_(allowed or {-1}))


def _project(db, allowed, name):
    query = _in_scope(select(Project).where(Project.deleted_at.is_(None)), Project.id, allowed)
    wanted = str(name).strip().casefold()
    return [p for p in db.scalars(query) if str(p.id) == wanted or p.name.casefold() == wanted]


def _supplier(db, name):
    wanted = str(name).strip().casefold()
    vendors = [p for p in db.scalars(select(Party).where(Party.kind == 'vendor', Party.deleted_at.is_(None)))]
    exact = [p for p in vendors if p.name.casefold() == wanted]
    return exact or [p for p in vendors if wanted in p.name.casefold()]


def _open_orders_rows(db, allowed, supplier_id=None, project_id=None):
    query = _in_scope(select(FinancePurchaseOrder).where(FinancePurchaseOrder.status == 'approved'),
                      FinancePurchaseOrder.project_id, allowed)
    if supplier_id is not None:
        query = query.where(FinancePurchaseOrder.supplier_id == supplier_id)
    if project_id is not None:
        query = query.where(FinancePurchaseOrder.project_id == project_id)
    rows = []
    for po in db.scalars(query.order_by(FinancePurchaseOrder.project_id, FinancePurchaseOrder.id)):
        left = max(0, po.amount_paise - po_billed_paise(db, po.id))
        if left > 0:
            rows.append((po, left))
    return rows


def _grouped(db, rows):
    names = {p.id: p.name for p in db.scalars(select(Project))}
    suppliers = {p.id: p.name for p in db.scalars(select(Party))}
    by_project = {}
    for po, left in rows:
        by_project.setdefault(po.project_id, []).append((po, left))
    lines = []
    shown = 0
    for project_id, items in by_project.items():
        lines.append(f"{names.get(project_id, 'Project')}: {len(items)} to bill, {rs(sum(left for _, left in items))} left")
        for po, left in items:
            if shown >= LINES_SHOWN:
                break
            lines.append(f"- {po.po_number} ({suppliers.get(po.supplier_id, 'supplier')}): {rs(left)} of {rs(po.amount_paise)} still to bill")
            shown += 1
    if len(rows) > shown:
        lines.append(f'The list is shortened: {len(rows) - shown} more orders.')
    return lines


def open_orders(db, user, project, supplier):
    allowed = _scope(db, user)
    project_id = None
    if project:
        found = _project(db, allowed, project)
        if len(found) != 1:
            return _reply('I could not find that project. Which project?', ['project'])
        project_id = found[0].id
    rows = _open_orders_rows(db, allowed, project_id=project_id)
    if not rows:
        return _reply('No approved orders are waiting to be billed.')
    total = sum(left for _, left in rows)
    head = f'{len(rows)} orders not yet fully billed, {rs(total)} still to bill.'
    return _reply('\n'.join([head, *_grouped(db, rows),
                             'StudioOS tracks billing, not delivery, for most orders, so "not billed" is not "not delivered".']))


def supplier_exposure(db, user, supplier):
    if not supplier or not str(supplier).strip():
        return _reply('Which supplier should I check?', ['supplier'])
    found = _supplier(db, supplier)
    if len(found) != 1:
        return _reply('I could not find that supplier. Which supplier?', ['supplier'])
    allowed = _scope(db, user)
    rows = _open_orders_rows(db, allowed, supplier_id=found[0].id)
    if not rows:
        return _reply(f'{found[0].name} has no open orders on the projects you can see.')
    projects = {po.project_id for po, _ in rows}
    head = (f'{found[0].name}: {len(rows)} open orders on {len(projects)} project(s), '
            f'{rs(sum(left for _, left in rows))} still to bill. A delay from this supplier touches:')
    return _reply('\n'.join([head, *_grouped(db, rows)]))


def last_rates(db, user, item):
    if not item or not str(item).strip():
        return _reply('Which item should I look up?', ['item'])
    wanted = set(core.item_key(item).split())
    allowed = _scope(db, user)
    query = _in_scope(select(PoLine, FinancePurchaseOrder).join(FinancePurchaseOrder, FinancePurchaseOrder.id == PoLine.po_id)
                      .where(FinancePurchaseOrder.status == 'approved'), FinancePurchaseOrder.project_id, allowed)
    matches = [(line, po) for line, po in db.execute(query.order_by(PoLine.po_id.desc(), PoLine.id.desc()))
               if wanted <= set(core.item_key(line.item).split())][:3]
    if not matches:
        return _reply(f'No earlier order lists "{str(item).strip()}" on the projects you can see.')
    suppliers = {p.id: p.name for p in db.scalars(select(Party))}
    lines = [f'Last {len(matches)} rates for {str(item).strip()}:']
    lines += [f"- {rs(line.unit_rate_paise)} each for {line.item}, {line.qty} on {po.po_number} ({suppliers.get(po.supplier_id, 'supplier')})"
              for line, po in matches]
    return _reply('\n'.join(lines))


def boq_balance(db, user, project):
    if not project or not str(project).strip():
        return _reply('Which project should I check the BOQ for?', ['project'])
    found = _project(db, _scope(db, user), project)
    if len(found) != 1:
        return _reply('I could not find that project. Which project?', ['project'])
    items = list(db.scalars(select(BoqItem).where(BoqItem.project_id == found[0].id).order_by(BoqItem.id)))
    if not items:
        return _reply(f'{found[0].name} has no BOQ items yet.')
    ordered = {row[0]: row[1] for row in db.execute(select(PoLine.boq_item_id, func.coalesce(func.sum(PoLine.qty), 0)).join(
        FinancePurchaseOrder, FinancePurchaseOrder.id == PoLine.po_id).where(
        PoLine.boq_item_id.in_([b.id for b in items]), FinancePurchaseOrder.status == 'approved').group_by(PoLine.boq_item_id))}
    lines = [f'BOQ for {found[0].name} (quantities ordered on approved orders):']
    for b in items[:LINES_SHOWN]:
        got = int(ordered.get(b.id, 0))
        limit = b.planned_qty * (100 + core.BOQ_ALLOWANCE_PERCENT) / 100
        lines.append(f"- {b.item_code} {b.description}: {got:g} ordered of {b.planned_qty:g} {b.unit} planned, "
                     f"{max(0.0, b.planned_qty - got):g} left ({limit:g} is the most, with the {core.BOQ_ALLOWANCE_PERCENT}% allowance)")
    if len(items) > LINES_SHOWN:
        lines.append(f'The list is shortened: {len(items) - LINES_SHOWN} more items.')
    return _reply('\n'.join(lines))


def answer(db, user, fields):
    fields = fields or {}
    report = str(fields.get('report') or '').strip().casefold().replace(' ', '_')
    if report == 'boq_balance':
        return boq_balance(db, user, fields.get('project'))
    if report == 'last_rates':
        return last_rates(db, user, fields.get('item'))
    if report == 'supplier_exposure':
        return supplier_exposure(db, user, fields.get('supplier'))
    if report == 'open_orders':
        return open_orders(db, user, fields.get('project'), None)
    return _reply('Which report: the BOQ balance of a project, the last rates for an item, the open orders of a supplier, '
                  'or the orders not yet fully billed?', ['report'])
