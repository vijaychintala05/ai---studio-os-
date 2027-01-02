"""Progressive project setup, invoice-derived project budgets, no-budget reminders, and financial controls.

Core rules:
- A project can be created with only a name; undecided budgets and contract values are stored as NULL
  (never ₹0), so early costs never produce false "Over budget" alerts.
- Post-creation project budgets are derived deterministically from approved, unreversed Client Sales Invoices
  (full pre-tax value or after a target margin %) and recorded in append-only ProjectBudgetRevision history.
- Logging an expense on a project with no approved budget is allowed and returns a clear non-blocking reminder.
- Owner-configurable project & invoice payment controls live in the settings table and change only via tickets.
"""
from __future__ import annotations

import datetime as dt
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import (
    Config,
    FinanceReversal,
    Project,
    ProjectBudgetRevision,
    SalesInvoice,
    add_audit,
    now,
)

PROJECT_STAGES = (
    'Enquiry',
    'Proposal',
    'Design and planning',
    'Commercial finalisation',
    'Execution',
    'Handover and closure',
    'Completed',
)
# A project in one of these stages is finished: it no longer counts as active (BOOKS_PROJECTS_GAPS D1, D2).
# Handover is still work (snags, last bills), so a project is finished only when somebody says so by moving it to Completed.
# The last stage, plus the words older projects used. Compare with is_closed_stage(), never with a literal.
CLOSED_PROJECT_STAGES = ('Completed', 'Closed', 'Cancelled')


def known_stage(text) -> str | None:
    """The real stage a person means, or None. A short name counts when only one stage starts with it ('Design')."""
    want = str(text or '').strip().casefold()
    names = dict.fromkeys(PROJECT_STAGES + CLOSED_PROJECT_STAGES)
    exact = next((s for s in names if s.casefold() == want), None)
    starts = [s for s in names if len(want) >= 4 and s.casefold().startswith(want + ' ')]
    return exact or (starts[0] if len(starts) == 1 else None)


def is_closed_stage(stage) -> bool:
    return str(stage or '').strip().casefold() in {s.casefold() for s in CLOSED_PROJECT_STAGES}


SERVICE_TYPES = (
    'To be decided',
    'Architecture',
    'Interior design',
    'Turnkey',
    'Design only',
    'PMC',
    'Landscape',
    'Renovation',
)
CONTRACT_STATUSES = ('not_decided', 'estimated', 'finalised')
BUDGET_STATUSES = ('not_decided', 'derived_from_invoice', 'approved', 'revised')

BUDGET_FROM_INVOICE_TYPE = 'project_budget_from_invoice'
PROJECT_CONTROLS_TYPE = 'project_controls_update'

PROJECT_BUDGET_TYPES = frozenset({BUDGET_FROM_INVOICE_TYPE, PROJECT_CONTROLS_TYPE})
PROJECT_BUDGET_FIELDS = {
    BUDGET_FROM_INVOICE_TYPE: {'project_id', 'invoice_id', 'basis', 'margin_bps', 'reason'},
    PROJECT_CONTROLS_TYPE: {
        'budget_from_invoice_only',
        'payments_require_invoice',
        'remind_no_project_budget',
        'default_margin_bps',
        'default_project_stage',
        'project_code_prefix',
        'dashboard_layouts',
    },
}

_CONTROLS_KEY = 'project_financial_controls'
DEFAULT_CONTROLS = {
    'budget_from_invoice_only': False,
    'payments_require_invoice': False,      # owner can switch ON to also block unlinked advances
    'remind_no_project_budget': True,
    'default_margin_bps': 2000,             # 20.00%
    'default_project_stage': 'Enquiry',
    'project_code_prefix': 'PRJ',
}


def widget_keys(role):
    from .project_page import sections_for
    sections = sections_for(role)
    mapping = {'progress': 'tasks', 'tasks': 'tasks', 'milestones': 'tasks', 'site': 'snags', 'money': 'money'}
    return [key for key, section in mapping.items() if section in sections]


def dashboard_layout(db, role):
    keys = widget_keys(role)
    configured = get_controls(db).get('dashboard_layouts', {}).get(role, [])
    allowed = [row for row in configured if row['key'] in keys]
    return allowed or [{'key': key, 'wide': False} for key in keys]


def get_controls(db: Session) -> dict:
    row = db.get(Config, _CONTROLS_KEY)
    stored = {}
    if row and row.value_text:
        try:
            parsed = json.loads(row.value_text)
            if isinstance(parsed, dict):
                stored = parsed
        except Exception:
            stored = {}
    return {**DEFAULT_CONTROLS, **stored}


def validate_controls(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError('Project control settings must be an object.')
    out = {}
    for k in ('budget_from_invoice_only', 'payments_require_invoice', 'remind_no_project_budget'):
        if k in data:
            if type(data[k]) is not bool:
                raise ValueError(f'{k} must be true or false.')
            out[k] = data[k]
    if 'dashboard_layouts' in data:
        from .roles import ALL_ROLES
        layouts = data['dashboard_layouts']
        if not isinstance(layouts, dict) or len(layouts) != 1:
            raise ValueError('Choose one role to update.')
        role, rows = next(iter(layouts.items()))
        if role not in ALL_ROLES or not isinstance(rows, list) or not rows:
            raise ValueError('Choose a role and at least one widget.')
        seen = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != {'key', 'wide'} or type(row['wide']) is not bool:
                raise ValueError('Choose a widget and its size.')
            if row['key'] not in widget_keys(role) or row['key'] in seen:
                raise ValueError('Each widget must be available for the selected role and used once.')
            seen.add(row['key'])
        out['dashboard_layouts'] = layouts
    if 'default_margin_bps' in data:
        v = data['default_margin_bps']
        if type(v) is not int or not (0 <= v <= 9000):
            raise ValueError('Default target margin must be between 0% and 90%.')
        out['default_margin_bps'] = v
    if 'default_project_stage' in data:
        stage = known_stage(data['default_project_stage'])
        if stage is None or is_closed_stage(stage):
            raise ValueError('Choose a valid default project stage.')
        out['default_project_stage'] = stage
    if 'project_code_prefix' in data:
        prefix = str(data['project_code_prefix'] or '').strip().upper()
        if not prefix or len(prefix) > 12 or not prefix.replace('-', '').isalnum():
            raise ValueError('Project code prefix must be 1 to 12 letters/numbers (for example PRJ).')
        out['project_code_prefix'] = prefix
    if not out:
        raise ValueError('Provide at least one setting to update.')
    return out


def apply_controls(db: Session, item, actor: str) -> dict:
    clean = validate_controls(item.after_data or {})
    existing = get_controls(db)
    merged = {**existing, **clean}
    if 'dashboard_layouts' in clean:
        merged['dashboard_layouts'] = {**existing.get('dashboard_layouts', {}), **clean['dashboard_layouts']}
    row = db.get(Config, _CONTROLS_KEY)
    if row is None:
        db.add(Config(key=_CONTROLS_KEY, value='json', value_text=json.dumps(merged)))
    else:
        row.value = 'json'
        row.value_text = json.dumps(merged)
    add_audit(db, 'project_controls_update', 'config', 0, 'Updated project & invoice budget controls', actor=actor)
    return {'type': 'project_controls', 'id': 0, 'controls': merged}


def next_project_code(db: Session, prefix: str | None = None) -> tuple[str, str]:
    """Generate the next sequential project code (e.g. PRJ-2026-001) and matching cost centre."""
    pref = (prefix or get_controls(db).get('project_code_prefix') or 'PRJ').strip().upper()
    from . import chart_of_accounts
    year = chart_of_accounts.local_today().year   # the firm's year, not the server's UTC year
    count = int(db.scalar(select(func.count(Project.id))) or 0) + 1
    while True:
        code = f'{pref}-{year}-{count:03d}'
        exists = db.scalar(select(Project.id).where(Project.project_code == code))
        if not exists:
            return code, f'CC-{code}'
        count += 1


def effective_budget_paise(project: Project | None) -> int | None:
    """Return the approved budget in paise, or None when undecided (never conflated with ₹0)."""
    if project is None:
        return None
    if project.approved_budget_paise is not None:
        return int(project.approved_budget_paise)
    if (project.budget_status or 'not_decided') != 'not_decided' and project.budget_paise:
        return int(project.budget_paise)
    return None


def set_approved_budget(db: Session, project: Project, amount: int | None, actor: str, *, status: str | None = None,
                        before: int | None | object = ...) -> None:
    """The one way an approved budget changes outside an invoice revision (BOOKS_PROJECTS_GAPS B1, B3, G1).
    The legacy column, the status, the audit row and the Work project budget all move with it."""
    from .money_format import inr

    before = effective_budget_paise(project) if before is ... else before
    if amount != before:
        project.budget_source_invoice_id = None   # a budget typed by hand no longer comes from an invoice
    project.approved_budget_paise = amount
    project.budget_paise = amount or 0
    project.budget_status = status or ('not_decided' if amount is None else ('revised' if before is not None else 'approved'))
    if amount != before:
        was = 'not decided' if before is None else inr(before)
        add_audit(db, 'budget_change', 'project', project.id,
                  f'Approved budget of {project.name} changed from {was} to {"not decided" if amount is None else inr(amount)}',
                  actor=actor)
    sync_work_budget(db, project, actor)


def sync_work_budget(db: Session, project: Project, actor: str):
    """Owner decision (BOOKS_PROJECTS_GAPS G1): the Work budget for the whole project is the approved budget, one figure.
    Called wherever the approved budget changes; returns the current project-scope Work budget row, if any."""
    from .budget_models import WorkBudget

    db.flush()
    target = effective_budget_paise(project)
    current = db.scalars(select(WorkBudget).where(WorkBudget.project_id == project.id, WorkBudget.scope == 'project',
                                                  WorkBudget.retired_at.is_(None))).all()
    if target is not None and target > 0 and len(current) == 1 and current[0].amount_paise == target:
        return current[0]
    for row in current:
        row.retired_at = now()
    if target is None or target <= 0:
        return None
    row = WorkBudget(project_id=project.id, scope='project', ref_id=0, amount_paise=target, set_by=actor)
    db.add(row)
    db.flush()
    from .budget_rules import log_breaches
    log_breaches(db, project.id)
    return row


def budget_position(project: Project | None, known_costs_paise: int) -> dict:
    """The one rule for "remaining" and "over budget" (BOOKS_PROJECTS_GAPS B2, G3, G5): known costs (posted expenses plus
    orders still to bill) against the approved budget. An undecided budget is never over and has nothing remaining."""
    approved = effective_budget_paise(project)
    known = int(known_costs_paise or 0)
    if approved is None:
        return {'approved_budget_paise': None, 'remaining_paise': None, 'over_budget': False, 'utilisation_pct': None}
    return {'approved_budget_paise': approved, 'remaining_paise': approved - known, 'over_budget': known > approved,
            'utilisation_pct': round(known * 100.0 / approved, 1) if approved > 0 else None}


def no_budget_reminder(db: Session, project_id: int | None) -> str | None:
    """Advisory reminder when an expense/bill/PO is logged for a project with no approved budget."""
    if project_id is None:
        return None
    controls = get_controls(db)
    if not controls.get('remind_no_project_budget', True):
        return None
    proj = db.get(Project, project_id)
    if not proj or proj.deleted_at:
        return None
    if effective_budget_paise(proj) is not None:
        return None
    return (
        f'Reminder: No approved budget is set for {proj.name} yet. '
        f'This cost will be tracked and included automatically once a budget is set.'
    )


def check_invoice_only_payment(db: Session, kind: str, data: dict) -> None:
    """When payments_require_invoice is enabled, refuse unlinked advances/payments without an invoice/bill."""
    if kind not in ('sales_advance', 'finance_advance', 'finance_supplier_cash_advance', 'finance_supplier_cash_payment'):
        return
    if not get_controls(db).get('payments_require_invoice', False):
        return
    if kind in ('sales_advance', 'finance_advance', 'finance_supplier_cash_advance'):
        raise ValueError(
            'Payments must be linked to an approved invoice or supplier bill. '
            'Create and approve the invoice/bill first, then record payment against it.'
        )
    if kind == 'finance_supplier_cash_payment' and not data.get('bill_id'):
        raise ValueError('Supplier payments must be linked to an approved supplier bill/invoice.')


def _reversed_journal_ids(db: Session, journal_ids: list[int]) -> set[int]:
    if not journal_ids:
        return set()
    return set(db.scalars(
        select(FinanceReversal.original_journal_id).where(FinanceReversal.original_journal_id.in_(journal_ids))
    ).all())


def job_value_of(db: Session, inv: SalesInvoice) -> tuple[int, str | None]:
    """What the whole job is worth before GST. An invoice for one stage of a quote bills only a part, so the quote it
    came from says what the job is worth. The second value is that quote's number, or None when the invoice stands alone."""
    from .db import SalesQuote

    pretax = int(inv.subtotal_paise or 0) or int(inv.total_paise or 0)
    quote = db.get(SalesQuote, inv.quote_id) if inv.quote_id else None
    if quote is not None and int(quote.subtotal_paise or 0) > pretax:
        return int(quote.subtotal_paise), quote.quote_number
    return pretax, None


def eligible_project_quotes(db: Session, project_id: int) -> list[dict]:
    """The newest version of every quote for this project: a budget can start from a quote before anything is billed."""
    from .db import SalesQuote, SalesQuoteAcceptance

    newest: dict[tuple[int, str], SalesQuote] = {}
    for quote in db.scalars(select(SalesQuote).where(SalesQuote.project_id == project_id).order_by(SalesQuote.version)):
        newest[(quote.entity_id, quote.quote_number)] = quote
    accepted = set(db.scalars(select(SalesQuoteAcceptance.quote_id).where(
        SalesQuoteAcceptance.quote_id.in_([q.id for q in newest.values()])))) if newest else set()
    return [{'id': q.id, 'quote_number': q.quote_number, 'quote_date': q.quote_date,
             'subtotal_paise': int(q.subtotal_paise), 'accepted': q.id in accepted}
            for q in sorted(newest.values(), key=lambda q: (q.id not in accepted, -q.id))]


def eligible_project_invoices(db: Session, project_id: int) -> list[dict]:
    """Posted, unreversed client sales invoices for this project that can derive a project budget."""
    rows = db.scalars(
        select(SalesInvoice)
        .where(SalesInvoice.project_id == project_id, SalesInvoice.journal_id.is_not(None))
        .order_by(SalesInvoice.id.desc())
    ).all()
    rev_jids = _reversed_journal_ids(db, [inv.journal_id for inv in rows if inv.journal_id is not None])
    out = []
    for inv in rows:
        if inv.journal_id in rev_jids:
            continue
        pretax = int(inv.subtotal_paise or 0) or int(inv.total_paise or 0)
        tax = int(inv.cgst_paise or 0) + int(inv.sgst_paise or 0) + int(inv.igst_paise or 0)
        job, quote_number = job_value_of(db, inv)
        out.append({
            'job_value_paise': job,
            'part_of_quote': quote_number,
            'id': inv.id,
            'invoice_number': inv.invoice_number,
            'invoice_date': inv.invoice_date,
            'due_date': inv.due_date,
            'subtotal_paise': pretax,
            'tax_paise': tax,
            'total_paise': int(inv.total_paise or 0),
        })
    return out


def validate_budget_from_invoice(db: Session, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError('Budget derivation details must be an object.')
    pid = data.get('project_id')
    iid = data.get('invoice_id')
    if type(pid) is not int or pid <= 0:
        raise ValueError('Choose a project.')
    if type(iid) is not int or iid <= 0:
        raise ValueError('A project budget must be derived from an approved client invoice.')
    proj = db.get(Project, pid)
    if not proj or proj.deleted_at:
        raise ValueError('Project not found.')
    inv = db.get(SalesInvoice, iid)
    if not inv or inv.journal_id is None:
        raise ValueError('Approved client sales invoice not found.')
    if inv.journal_id in _reversed_journal_ids(db, [inv.journal_id]):
        raise ValueError('Cannot derive a budget from a reversed invoice.')
    if inv.project_id != proj.id:
        raise ValueError('The selected invoice does not belong to this project.')

    basis = str(data.get('basis') or 'after_target_margin').strip().lower()
    if basis not in ('full_invoice', 'after_target_margin'):
        raise ValueError('Budget basis must be full_invoice or after_target_margin.')
    margin_bps = data.get('margin_bps', 0 if basis == 'full_invoice' else get_controls(db).get('default_margin_bps', 2000))
    if type(margin_bps) is not int or not (0 <= margin_bps <= 9000):
        raise ValueError('Target margin must be between 0% and 90%.')
    if basis == 'full_invoice':
        margin_bps = 0

    pretax_paise, quote_number = job_value_of(db, inv)
    if pretax_paise <= 0:
        raise ValueError('Invoice value must be positive to derive a budget.')
    derived_paise = (pretax_paise * (10000 - margin_bps) + 5000) // 10000
    if derived_paise <= 0:
        raise ValueError('Derived budget must be greater than ₹0.')

    reason = str(data.get('reason') or '').strip()[:300]
    if proj.approved_budget_paise is not None and len(reason) < 3:
        raise ValueError('Give a short reason (at least 3 characters) for revising the approved budget.')

    return {
        'project': proj,
        'invoice': inv,
        'basis': basis,
        'margin_bps': margin_bps,
        'pretax_paise': pretax_paise,
        'derived_paise': derived_paise,
        'reason': reason or (f'Worked out from quote {quote_number}, which invoice {inv.invoice_number} bills in part'
                             if quote_number else f'Derived from invoice {inv.invoice_number}'),
    }


def apply_budget_from_invoice(db: Session, item, actor: str) -> dict:
    clean = validate_budget_from_invoice(db, item.after_data or {})
    proj = clean['project']
    inv = clean['invoice']
    prev = effective_budget_paise(proj)
    new_amt = clean['derived_paise']
    rev = ProjectBudgetRevision(
        project_id=proj.id,
        source_invoice_id=inv.id,
        previous_budget_paise=prev,
        new_budget_paise=new_amt,
        basis=clean['basis'],
        margin_bps=clean['margin_bps'],
        reason=clean['reason'],
        ticket_id=item.ticket_id,
        approved_by=actor,
    )
    db.add(rev)
    proj.approved_budget_paise = new_amt
    proj.budget_paise = new_amt
    proj.budget_status = 'revised' if prev is not None else 'approved'
    proj.budget_source_invoice_id = inv.id
    if proj.contract_value_paise is None or (proj.contract_status != 'finalised'
                                             and clean['pretax_paise'] >= proj.contract_value_paise):
        # Contract value is before GST, the same basis as every cost and the Books profit; GST is owed to the government.
        # An invoice never lowers a value already on the project: one bill can be only a part of the job.
        proj.contract_value_paise = clean['pretax_paise']
        proj.contract_status = 'finalised'
    db.flush()
    sync_work_budget(db, proj, actor)
    add_audit(
        db,
        'project_budget_derived',
        'project',
        proj.id,
        f'Set project budget to ₹{new_amt / 100:,.2f} from invoice {inv.invoice_number} ({clean["reason"]})',
        actor=actor,
    )
    return {'type': 'project_budget_revision', 'id': rev.id, 'project_id': proj.id, 'new_budget_paise': new_amt}


def pending_setup_items(project: Project) -> list[dict]:
    """Non-blocking pending setup checklist for the Project Workspace Overview."""
    items = []
    if not (project.client or '').strip() and project.client_id is None:
        items.append({'key': 'client', 'label': 'Assign client', 'action': 'edit-project'})
    if not (project.manager or '').strip():
        items.append({'key': 'manager', 'label': 'Assign project manager', 'action': 'edit-project'})
    if not (project.service_type or '').strip() or (project.service_type or '').strip().lower() == 'to be decided':
        items.append({'key': 'service_type', 'label': 'Finalise scope / service type', 'action': 'edit-project'})
    if project.contract_value_paise is None or (project.contract_status or 'not_decided') == 'not_decided':
        items.append({'key': 'contract', 'label': 'Finalise client contract value', 'action': 'edit-project'})
    if effective_budget_paise(project) is None:
        items.append({'key': 'budget', 'label': 'Set the spending budget', 'action': 'derive-budget'})
    if not (project.end_date or '').strip():
        items.append({'key': 'end_date', 'label': 'Set target completion date', 'action': 'edit-project'})
    return items


def budget_revisions_for(db: Session, project_id: int) -> list[dict]:
    rows = db.execute(
        select(ProjectBudgetRevision, SalesInvoice.invoice_number)
        .outerjoin(SalesInvoice, SalesInvoice.id == ProjectBudgetRevision.source_invoice_id)
        .where(ProjectBudgetRevision.project_id == project_id)
        .order_by(ProjectBudgetRevision.id.desc())
    ).all()
    return [
        {
            'id': r.id,
            'source_invoice_id': r.source_invoice_id,
            'invoice_number': inv_no or f'Invoice #{r.source_invoice_id}',
            'previous_budget_paise': r.previous_budget_paise,
            'new_budget_paise': r.new_budget_paise,
            'basis': r.basis,
            'margin_bps': r.margin_bps,
            'reason': r.reason,
            'approved_by': r.approved_by,
            'created_at': r.created_at.isoformat() if r.created_at else '',
        }
        for r, inv_no in rows
    ]
