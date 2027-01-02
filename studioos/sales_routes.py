"""Sales routes (M3): Quotes/Estimates, Client Invoices, Receipts & Retainers, Credit/Debit Notes."""
from __future__ import annotations

from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import visible_project_ids
from .tax_engine import DEFAULT_GST_RATE_BPS
from .chart_of_accounts import chart_rows
from .sales_invoices import ROUNDING_NAMES
from .quantity import line_milli, qty_number, quote_line_value
from .chart_rules import postable_clause
from .money_format import inr
from .db import (AccountingEntity, AccountingPolicy, FinanceReversal, FinanceTaxSetting, GLAccount, GLJournal,
                 Party, Project, SalesAdvance, SalesInvoice, SalesInvoiceLine, SalesQuote,
                 SalesCreditNote, SalesQuoteAcceptance, SalesQuoteLine, SalesReceipt, User)
from .deps import get_db
from .project_links import CLIENT_KINDS
from .settings_catalog import value as settings_value
from .security import FINANCE_READ, FINANCE_WRITE, permit
from .universal_engine import _today

router = APIRouter(prefix='/api/sales', tags=['Sales'])


TDS_RECEIVABLE = (('asset',), ('TDS_RECEIVABLE',), ('tds receivable',))      # kinds, codes, names


def _named_account(accounts, kinds, codes, names):
    eligible = [account for account in accounts if account.kind in kinds]
    configured = [account.id for account in eligible if account.code.upper() in codes]
    matches = configured or [account.id for account in eligible if account.name.strip().casefold() in names]
    return matches[0] if len(matches) == 1 else None


def _tds_account(db, invoice_id: int) -> int | None:
    """The invoice's company's one TDS Receivable account, as New, Client payment starts with."""
    invoice = db.get(SalesInvoice, invoice_id)
    accounts = db.scalars(select(GLAccount).where(postable_clause(), GLAccount.entity_id == invoice.entity_id)).all() if invoice else []
    return _named_account(accounts, *TDS_RECEIVABLE)


def _sole_account_of_type(chart, account_ids, account_type):
    """The one postable company-level account of this type (party-linked accounts excluded), or None."""
    found = [row['id'] for row in chart.values() if row['account_type'] == account_type and row['postable']
             and not row['party_id'] and row['id'] in account_ids]
    return found[0] if len(found) == 1 else None


def _choice(row):
    return {'id': row.id, 'name': row.name}


@router.get('/options')
def sales_options(user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """Return the minimum data needed to fill the Sales and Receipts forms."""
    allowed = visible_project_ids(db, user)
    projects = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name, Project.id)
    if allowed is not None:
        projects = projects.where(Project.id.in_(allowed))
    clients, vendors = [], []
    for party in db.scalars(select(Party).where(Party.deleted_at.is_(None),
            Party.kind.in_((*CLIENT_KINDS, 'vendor'))).order_by(Party.name, Party.id)):
        state_code = (getattr(party, 'state_code', '') or '').strip() or (party.gstin or '')[:2]
        choice = {**_choice(party),
                  'state_code': state_code if len(state_code) == 2 and state_code.isascii()
                  and state_code.isdecimal() else None}
        if party.kind in CLIENT_KINDS:
            # The invoice form starts on the client's own payment terms, as the bill form does for a supplier's.
            clients.append({**choice, 'payment_terms_days': party.payment_terms_days})
        if party.kind == 'vendor':
            vendors.append(choice)

    active_accounts = {}
    for account in db.scalars(select(GLAccount).where(postable_clause()).order_by(GLAccount.name, GLAccount.id)):
        active_accounts.setdefault(account.entity_id, []).append(account)
    tax_settings = {}
    for ts in db.scalars(select(FinanceTaxSetting).order_by(FinanceTaxSetting.id)).all():
        tax_settings[ts.entity_id] = ts
    policies = {row.entity_id: row for row in db.scalars(select(AccountingPolicy))}
    companies = []
    for entity in db.scalars(select(AccountingEntity).order_by(AccountingEntity.name, AccountingEntity.id)):
        accounts = active_accounts.get(entity.id, [])
        ids = {account.id for account in accounts}
        party_accounts = {}
        chart = chart_rows(db, entity.id)
        ar_fallback_rows = []
        for account in chart.values():
            if account['postable'] and account['party_id'] and account['kind'] in ('debtor', 'creditor'):
                party_accounts.setdefault((account['kind'], account['party_id']), []).append(account['id'])
            if account['postable'] and not account['party_id'] and (
                account.get('account_type') == 'accounts_receivable' or account.get('kind') == 'debtor'
            ):
                ar_fallback_rows.append(account)
        policy = policies.get(entity.id)
        income = [account.id for account in accounts if account.kind == 'income']
        design = _named_account(accounts, ('income',), ('DESIGN_FEES',), ('design fees', 'design consultancy fees'))
        turnkey = _named_account(accounts, ('income',), ('TURNKEY_REVENUE',), ('turnkey revenue', 'turnkey project revenue'))
        tax_kinds = ('output_tax', 'liability')
        receivable_default = (
            _named_account(accounts, ('asset', 'debtor'), ('ACCOUNTS_RECEIVABLE', 'AR_CONTROL'), ('accounts receivable',))
            or _sole_account_of_type(chart, ids, 'accounts_receivable')
        )
        if receivable_default is None and ar_fallback_rows:
            ar_fallback_rows.sort(key=lambda a: (str(a.get('code') or ''), int(a['id'])))
            receivable_default = ar_fallback_rows[0]['id']
        banks = [a.id for a in accounts if a.kind == 'bank']
        defaults = {
            'receivable': receivable_default,
            'design_income': design,
            'turnkey_income': turnkey,
            'income': income[0] if len(income) == 1 else None,
            'cgst': _named_account(accounts, tax_kinds, ('OUTPUT_CGST',), ('output cgst',)),
            'sgst': _named_account(accounts, tax_kinds, ('OUTPUT_SGST',), ('output sgst',)),
            'igst': _named_account(accounts, tax_kinds, ('OUTPUT_IGST',), ('output igst',)),
            'rounding': _named_account(accounts, ('expense', 'income'), ('ROUNDING_OFF',), ROUNDING_NAMES),
            'tds_receivable': _named_account(accounts, *TDS_RECEIVABLE),
            'client_advance': _named_account(accounts, ('liability',), ('CLIENT_ADVANCES',), ('client advances', 'advances from clients')),
            'payable': policy.payable_account_id if policy and policy.payable_account_id in ids else None,
            # With one bank account, a receipt starts there; with several (or only cash) the person picks.
            'deposit': banks[0] if len(banks) == 1 else None,
            'expense': policy.expense_account_id if policy and policy.expense_account_id in ids else None,
        }
        ts = tax_settings.get(entity.id)
        companies.append({**_choice(entity), 'state_code': ts.state_code if ts and ts.state_code else '',   # '' = not set yet; never assumed
                          'gstin': (ts.gstin or '').strip() if ts else '',
                          'tds_deductor_active': bool(ts.tds_deductor_active) if ts else False,
                          'accounts': defaults,
                          'client_accounts': {party: matches[0] for (kind, party), matches in party_accounts.items()
                                              if kind == 'debtor' and len(matches) == 1},
                          'vendor_accounts': {party: matches[0] for (kind, party), matches in party_accounts.items()
                                              if kind == 'creditor' and len(matches) == 1},
                          'deposit_accounts': [{**_choice(a), 'kind': a.kind} for a in accounts if a.kind in ('bank', 'cash')],
                          'input_tax_accounts': [_choice(a) for a in accounts if a.kind == 'input_tax'],
                          'output_tax_accounts': [_choice(a) for a in accounts if a.id in
                                                  (defaults['cgst'], defaults['sgst'], defaults['igst'])],
                          'income_accounts': [_choice(a) for a in accounts if a.kind == 'income']})
    return {'companies': companies, 'clients': clients, 'vendors': vendors,
            'projects': [{**_choice(project), 'company_id': project.company_id, 'client_id': project.client_id}
                         for project in db.scalars(projects)], 'today': _today().isoformat()}


def _next_doc_number(prefix: str, fy: str, existing: set[str]) -> str:
    """The next free number, for example INV/2026-27/004. The prefix is set in Settings > All settings."""
    stem = f'{prefix}/{fy}/'
    seq = 1
    for num in existing:
        if num.startswith(stem):
            tail = num[len(stem):]
            if tail.isdigit():
                seq = max(seq, int(tail) + 1)
    while f'{stem}{seq:03d}' in existing:
        seq += 1
    return f'{stem}{seq:03d}'


def doc_year(day) -> str:
    """The financial year a document date falls in, as numbers show it: 10 Feb 2024 is 23-24."""
    from .chart_of_accounts import fy_start
    start = fy_start(day).year
    return f'{start % 100:02d}-{(start + 1) % 100:02d}'


def next_doc_numbers(db: Session, entity_id: int, day) -> dict[str, str]:
    """The next free quote, invoice and credit note number for a document dated that day."""
    from .db import ApprovalTicketItem
    fy, out = doc_year(day), {}
    for key, setting, model, column, item_type, field in (
            ('quote', 'doc_prefix_quote', SalesQuote, SalesQuote.quote_number, 'sales_quote', 'quote_number'),
            ('invoice', 'doc_prefix_invoice', SalesInvoice, SalesInvoice.invoice_number, 'sales_invoice', 'invoice_number'),
            ('credit_note', 'doc_prefix_credit_note', SalesCreditNote, SalesCreditNote.note_number, 'sales_credit_note', 'note_number')):
        taken = set(db.scalars(select(column).where(model.entity_id == entity_id)).all())
        # A number on a draft still waiting for approval is taken too: suggesting it again made the second draft fail
        # at approval with "Duplicate invoice number" (Zoho reserves a number as soon as the draft is saved).
        for d in db.scalars(select(ApprovalTicketItem.after_data).where(
                ApprovalTicketItem.status == 'pending', ApprovalTicketItem.item_type == item_type)):
            if isinstance(d, dict) and d.get('entity_id') == entity_id and d.get(field):
                taken.add(str(d[field]).strip())
        out[key] = _next_doc_number(settings_value(setting, db), fy, taken)
    return out


@router.get('/next-numbers')
def sales_next_numbers(entity_id: int, day: date, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """The next free numbers for a document date, so an invoice dated in another financial year takes that year's number."""
    if db.get(AccountingEntity, entity_id) is None:
        raise HTTPException(404, 'Company not found.')
    return next_doc_numbers(db, entity_id, day)


@router.get('/summary')
def sales_summary(entity_id: int, include_details: bool = False, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    from .db import ApprovalTicket, ApprovalTicketItem

    if db.get(AccountingEntity, entity_id) is None:
        raise HTTPException(404, 'Company not found.')
    today = _today()
    month = today.isoformat()[:7] + '-%'

    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    receipts = db.scalar(select(func.sum(SalesReceipt.amount_paise))
                         .join(SalesInvoice, SalesInvoice.id == SalesReceipt.invoice_id)
                         .where(SalesInvoice.entity_id == entity_id, SalesReceipt.receipt_date.like(month),
                                SalesReceipt.journal_id.is_not(None), ~select(FinanceReversal.id).where(
                                    FinanceReversal.original_journal_id == SalesReceipt.journal_id).exists()))
    advances = db.scalars(select(SalesAdvance).where(SalesAdvance.entity_id == entity_id,
        SalesAdvance.journal_id.is_not(None), ~select(FinanceReversal.id).where(
            FinanceReversal.original_journal_id == SalesAdvance.journal_id).exists())).all()

    # What each retainer has already been applied to, in one query for all of them (same rule as advance_remaining).
    from .db import SalesAdvanceAllocation
    from .sales_receipts import _reversed_subq
    from .db import SalesClientRefund
    used = dict(db.execute(select(SalesAdvanceAllocation.advance_id, func.sum(SalesAdvanceAllocation.amount_paise))
                           .where(SalesAdvanceAllocation.advance_id.in_([a.id for a in advances] or [-1]),
                                  ~_reversed_subq(SalesAdvanceAllocation.journal_id))
                           .group_by(SalesAdvanceAllocation.advance_id)).all())
    refunded = dict(db.execute(select(SalesClientRefund.source_id, func.sum(SalesClientRefund.amount_paise))
                               .where(SalesClientRefund.source_kind == 'advance',
                                      SalesClientRefund.source_id.in_([a.id for a in advances] or [-1]),
                                      SalesClientRefund.journal_id.is_not(None),
                                      ~_reversed_subq(SalesClientRefund.journal_id))
                               .group_by(SalesClientRefund.source_id)).all()) if advances else {}
    base = {
        'collected_paise': (receipts or 0) + sum(a.amount_paise for a in advances if a.receipt_date.startswith(month[:7])),
        # A retainer refunded to the client (v87) is no longer money held for them.
        'unallocated_advance_paise': sum(max(0, a.amount_paise - used.get(a.id, 0) - refunded.get(a.id, 0)) for a in advances),
    }
    if not include_details:
        return base

    cn_rows = db.scalars(
        select(SalesCreditNote).where(SalesCreditNote.entity_id == entity_id, SalesCreditNote.journal_id.is_not(None))
        .order_by(SalesCreditNote.id.desc())
    ).all()
    client_names = {p.id: p.name for p in db.scalars(select(Party).where(Party.deleted_at.is_(None))).all()}
    inv_map = {inv.id: inv.invoice_number for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.entity_id == entity_id)).all()}
    credit_notes = [{
        'id': cn.id, 'entity_id': cn.entity_id, 'client_id': cn.client_id,
        'client_name': client_names.get(cn.client_id, ''),
        'invoice_id': cn.invoice_id, 'invoice_number': inv_map.get(cn.invoice_id, '') if cn.invoice_id else '',
        'note_number': cn.note_number, 'note_date': cn.note_date,
        'taxable_paise': cn.taxable_paise, 'tax_paise': cn.tax_paise, 'total_paise': cn.total_paise,
        'reason': cn.reason, 'reversed': cn.journal_id in rev_ids,
    } for cn in cn_rows]

    pending_drafts = []
    # The company is inside each draft's data, so drafts are read newest first until 30 for this company are found.
    # Before, only the newest 30 drafts of every company were read, so a busy second company hid this one's drafts.
    drafts_q = (select(ApprovalTicket, ApprovalTicketItem)
                .join(ApprovalTicketItem, ApprovalTicketItem.ticket_id == ApprovalTicket.id)
                .where(ApprovalTicketItem.status == 'pending',
                       ApprovalTicketItem.item_type.in_(('sales_quote', 'sales_invoice', 'sales_credit_note')))
                .order_by(ApprovalTicket.id.desc(), ApprovalTicketItem.id.desc()))
    offset = 0
    while len(pending_drafts) < 30:
        page = db.execute(drafts_q.offset(offset).limit(200)).all()
        for ticket, item in page:
            d = item.after_data or {}
            if d.get('entity_id') == entity_id and len(pending_drafts) < 30:
                pending_drafts.append({
                    'ticket_id': ticket.id, 'kind': item.item_type,
                    'number': d.get('quote_number') or d.get('invoice_number') or d.get('note_number') or f'#{ticket.id}',
                })
        if len(page) < 200:
            break
        offset += 200

    return {
        **base,
        'next_numbers': next_doc_numbers(db, entity_id, today),
        'credit_notes': credit_notes,
        'pending_drafts': pending_drafts,
    }


class QuoteLineIn(BaseModel):
    description: str = Field(min_length=1, max_length=250)
    sac_hsn: str = Field(default='', max_length=20)
    quantity: int | float = Field(gt=0)   # up to three decimals, such as 2.5 sqft (v88)
    rate_paise: int = Field(gt=0)
    tax_rate_bps: int = Field(default=DEFAULT_GST_RATE_BPS, ge=0, le=2800)
    discount_bps: int | None = Field(default=None, ge=1, le=9999)   # v102: kept with the rate before it
    list_rate_paise: int | None = Field(default=None, gt=0)


class QuoteIn(BaseModel):
    entity_id: int
    client_id: int | None = None
    project_id: int | None = None
    quote_number: str = Field(min_length=1, max_length=80)
    quote_date: str = Field(min_length=10, max_length=10)
    valid_until: str = Field(min_length=10, max_length=10)
    lines: list[QuoteLineIn] = Field(min_length=1, max_length=100)
    note: str = Field(default='', max_length=400)
    request_key: str | None = Field(default=None, max_length=120)


class AcceptQuoteIn(BaseModel):
    accepted_date: str = Field(min_length=10, max_length=10)
    note: str = Field(default='', max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


class DeclineQuoteIn(BaseModel):
    declined_date: str = Field(min_length=10, max_length=10)
    reason: str = Field(min_length=3, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.get('/quotes')
def list_quotes(entity_id: int | None = None, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """M3-0: List all versioned quotes with acceptance status."""
    stmt = select(SalesQuote).order_by(SalesQuote.id.desc())
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(SalesQuote.project_id.in_(allowed))
    if entity_id is not None:
        stmt = stmt.where(SalesQuote.entity_id == entity_id)
    quotes = db.scalars(stmt).all()
    quote_ids = [q.id for q in quotes]
    # Acceptances and lines are read for the listed quotes in a few queries, not one per quote, so the Sales
    # screen stays quick as quotes pile up (and another company's acceptances are never read).
    acc_map, lines_map = {}, {}
    for start in range(0, len(quote_ids), 900):
        chunk = quote_ids[start:start + 900]
        acc_map.update({a.quote_id: a for a in db.scalars(select(SalesQuoteAcceptance).where(SalesQuoteAcceptance.quote_id.in_(chunk)))})
        for line in db.scalars(select(SalesQuoteLine).where(SalesQuoteLine.quote_id.in_(chunk)).order_by(SalesQuoteLine.id)):
            lines_map.setdefault(line.quote_id, []).append(line)
    from .sales_invoices import quote_billing, stage_codes
    billing = quote_billing(db, quote_ids)
    from .sales_quotes import declined
    lost = declined(db, quote_ids)
    codes = stage_codes(db, billing, lines_map)
    out = []
    for q in quotes:
        lines = lines_map.get(q.id, [])
        acc = acc_map.get(q.id)
        taken = billing.get(q.id) or {'billed_paise': 0, 'invoices': []}
        linked_inv = taken['invoices'][-1] if taken['invoices'] else None
        out.append({
            'id': q.id, 'entity_id': q.entity_id, 'client_id': q.client_id, 'project_id': q.project_id,
            'quote_number': q.quote_number, 'version': q.version,
            'quote_date': q.quote_date, 'valid_until': q.valid_until,
            'subtotal_paise': q.subtotal_paise, 'tax_paise': q.tax_paise, 'total_paise': q.total_paise,
            'accepted': acc is not None, 'accepted_date': acc.accepted_date if acc else None,
            'declined': q.id in lost, 'declined_date': lost.get(q.id, {}).get('declined_date'), 'decline_reason': lost.get(q.id, {}).get('reason'),
            'invoice_id': linked_inv['id'] if linked_inv else None,
            'invoice_number': linked_inv['invoice_number'] if linked_inv else None,
            'invoices': taken['invoices'], 'billed_paise': taken['billed_paise'],
            'left_paise': (left := max(q.subtotal_paise - taken['billed_paise'], 0) if linked_inv else q.subtotal_paise),
            'left_total_paise': round(left * q.total_paise / q.subtotal_paise) if q.subtotal_paise else left,      # with GST, like the quote's total
            'note': q.note,
            'lines': [{'description': l.description, 'sac_hsn': l.sac_hsn, 'billed_sac_hsn': codes.get(l.id, ''), 'quantity': qty_number(line_milli(l)),
                       'rate_paise': l.rate_paise, 'tax_rate_bps': l.tax_rate_bps,
                       'discount_bps': l.discount_bps, 'list_rate_paise': l.list_rate_paise,
                       'taxable_paise': quote_line_value(l), 'line_total_paise': l.line_total_paise} for l in lines],
        })
    from .client_mail import ready
    return {'quotes': out, 'client_email': ready(db)}


@router.post('/quotes')
def create_quote_draft(v: QuoteIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-0: Draft a versioned quote for approval (never posts to the ledger)."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'sales_quote', payload,
                             evidence='Client quote drafted in Sales', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/quotes/{quote_id}/accept')
def accept_quote_draft(quote_id: int, v: AcceptQuoteIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-0: Draft accepting a quote version (locks further revisions; never posts to the ledger)."""
    from .main import _manual_draft
    payload = {'quote_id': quote_id, 'accepted_date': v.accepted_date, 'note': v.note}
    try:
        return _manual_draft(db, user, 'sales_accept_quote', payload,
                             evidence='Client quote acceptance drafted in Sales', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/quotes/{quote_id}/decline')
def decline_quote_draft(quote_id: int, v: DeclineQuoteIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Draft marking a quote declined by the client. It leaves the open quotes; a revision opens it again."""
    from .main import _manual_draft
    payload = {'quote_id': quote_id, 'declined_date': v.declined_date, 'reason': v.reason}
    try:
        return _manual_draft(db, user, 'sales_decline_quote', payload,
                             evidence='Client declined the quote', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


class InvoiceLineIn(BaseModel):
    income_account_id: int
    description: str = Field(min_length=1, max_length=250)
    sac_hsn: str = Field(default='', max_length=20)
    quantity: int | float = Field(gt=0)   # up to three decimals, such as 2.5 sqft (v88)
    rate_paise: int = Field(gt=0)
    tax_rate_bps: int = Field(default=DEFAULT_GST_RATE_BPS, ge=0, le=2800)
    discount_bps: int | None = Field(default=None, ge=1, le=9999)   # as on a quote line: taken off the whole line
    list_rate_paise: int | None = Field(default=None, gt=0)


class InvoiceIn(BaseModel):
    entity_id: int
    client_id: int | None = None
    project_id: int | None = None
    quote_id: int | None = None
    invoice_number: str = Field(min_length=1, max_length=80)
    invoice_date: str = Field(min_length=10, max_length=10)
    due_date: str = Field(min_length=10, max_length=10)
    place_of_supply: str = Field(default='', max_length=40)
    supply_type: str = Field(default='intra', max_length=10)
    ar_account_id: int | None = None     # empty: the client's account, opened on approval when there is none yet
    cgst_account_id: int | None = None
    sgst_account_id: int | None = None
    igst_account_id: int | None = None
    rounding_account_id: int | None = None
    lines: list[InvoiceLineIn] = Field(min_length=1, max_length=100)
    note: str = Field(default='', max_length=400)
    time_entry_ids: list[int] | None = Field(default=None, max_length=2000)
    retention_paise: int | None = Field(default=None, gt=0)
    retention_due_date: str | None = Field(default=None, max_length=10)
    request_key: str | None = Field(default=None, max_length=120)
    expense_ids: list[int] = Field(default_factory=list, max_length=100)


def _invoice_dict(db: Session, inv: SalesInvoice, reversed_ids: set[int], lines=None) -> dict:
    if lines is None:
        lines = db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv.id).order_by(SalesInvoiceLine.id)).all()
    ent = db.get(AccountingEntity, inv.entity_id)
    client = db.get(Party, inv.client_id)
    return {
        'id': inv.id, 'entity_id': inv.entity_id, 'company_name': ent.name if ent else '',
        'client_id': inv.client_id, 'client_name': client.name if client else '',
        'client_gstin': client.gstin if client else None, 'client_address': ' '.join((client.billing_address or '').split()) if client else '',
        'project_id': inv.project_id, 'quote_id': inv.quote_id,
        'invoice_number': inv.invoice_number, 'invoice_date': inv.invoice_date,
        'due_date': inv.due_date, 'place_of_supply': inv.place_of_supply,
        'supply_type': inv.supply_type, 'subtotal_paise': inv.subtotal_paise,
        'cgst_paise': inv.cgst_paise, 'sgst_paise': inv.sgst_paise, 'igst_paise': inv.igst_paise,
        'rounding_paise': inv.rounding_paise, 'total_paise': inv.total_paise,
        'reversed': inv.journal_id in reversed_ids, 'journal_id': inv.journal_id, 'note': inv.note,
        'lines': [{'income_account_id': l.income_account_id, 'description': l.description,
                   'sac_hsn': l.sac_hsn, 'quantity': qty_number(line_milli(l)), 'rate_paise': l.rate_paise,
                   'taxable_paise': l.taxable_paise, 'tax_rate_bps': l.tax_rate_bps,
                   'cgst_paise': l.cgst_paise, 'sgst_paise': l.sgst_paise,
                   'igst_paise': l.igst_paise, 'line_total_paise': l.line_total_paise} for l in lines],
    }


@router.get('/invoices')
def list_invoices(entity_id: int | None = None, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """M3-1: List posted client sales invoices. What is owed, the lines, companies and clients are read in a few
    queries for the whole list, not several per invoice, so the Sales screen stays quick as invoices pile up."""
    from collections import defaultdict
    from .sales_receipts import _invoice_owed_expr

    stmt = (select(SalesInvoice, _invoice_owed_expr()).join(GLJournal, GLJournal.id == SalesInvoice.journal_id)
            .where(GLJournal.status == 'posted').order_by(SalesInvoice.id.desc()))
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(SalesInvoice.project_id.in_(allowed))
    if entity_id is not None:
        stmt = stmt.where(SalesInvoice.entity_id == entity_id)
    rows = db.execute(stmt).all()
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    lines = defaultdict(list)
    ids = [inv.id for inv, _ in rows]
    for start in range(0, len(ids), 900):
        for line in db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id.in_(ids[start:start + 900]))
                               .order_by(SalesInvoiceLine.id)):
            lines[line.invoice_id].append(line)
    # Load every company and client on the list once and keep them held, so _invoice_dict finds them in the
    # session without another query.
    kept = [*db.scalars(select(AccountingEntity).where(AccountingEntity.id.in_({inv.entity_id for inv, _ in rows} or {-1}))),
            *db.scalars(select(Party).where(Party.id.in_({inv.client_id for inv, _ in rows} or {-1})))]
    from .retention import held, terms
    retention, today = terms(db, 'sales_invoice', [inv for inv, _ in rows]), _today().isoformat()
    from .books_extras import live_write_off
    from .db import SalesInvoiceWriteOff
    from sqlalchemy import func
    written_off = {i: int(total or 0) for i, total in db.execute(select(
        SalesInvoiceWriteOff.invoice_id, func.sum(SalesInvoiceWriteOff.amount_paise)).where(live_write_off())
        .group_by(SalesInvoiceWriteOff.invoice_id))}
    return {'invoices': [{**_invoice_dict(db, inv, rev_ids, lines.get(inv.id, [])), 'owed_paise': max(0, int(owed or 0)),
                          'written_off_paise': written_off.get(inv.id, 0),
                          **({'retention_paise': retention[inv.id][0], 'retention_due_date': retention[inv.id][1],
                              'retention_held_paise': held(max(0, int(owed or 0)), retention[inv.id], today)}
                             if inv.id in retention else {})}
                         for inv, owed in rows]}


@router.post('/invoices')
def create_invoice_draft(v: InvoiceIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-1: Draft a client sales invoice for approval (posts balanced GL on approval)."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    for key in ('expense_ids', 'time_entry_ids', 'retention_paise', 'retention_due_date'):
        if not payload.get(key):
            payload.pop(key, None)
    try:
        return _manual_draft(db, user, 'sales_invoice', payload,
                             evidence='Client sales invoice drafted in Sales', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/invoices/{invoice_id}/pdf')
def sales_invoice_pdf(invoice_id: int, payments: bool | None = Query(None),
                      user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """M3-1: Download A4 GST Tax Invoice PDF. ?payments=true adds the payment history
    (left out, it follows the default chosen in Settings)."""
    inv = db.get(SalesInvoice, invoice_id)
    if not inv:
        raise HTTPException(404, 'Invoice not found.')
    name, pdf = invoice_pdf(db, inv, payments)
    return Response(content=pdf, media_type='application/pdf', headers={'Content-Disposition': f'inline; filename="{name}"'})


def invoice_pdf(db: Session, inv: SalesInvoice, payments: bool | None = None) -> tuple[str, bytes]:
    """(file name, PDF) for one invoice, as downloaded and as emailed."""
    from .pdf_branding import invoice_payment_history, load_brand
    from .sales_invoices import render_sales_invoice_pdf
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    brand = load_brand(db)
    history = invoice_payment_history(db, inv.id)
    data = _invoice_dict(db, inv, rev_ids)
    data['owed_paise'] = history['owed_paise']
    from .retention import invoice_position
    now = invoice_position(db, inv, history['owed_paise'], _today().isoformat())   # retention has its own amount and day on the page
    data.update(held_paise=now['held_paise'], held_until=now['held_until'], pay_by=now['due_date'])
    data['company_gstin'] = (db.scalar(select(FinanceTaxSetting.gstin).where(FinanceTaxSetting.entity_id == inv.entity_id)
                                       .order_by(FinanceTaxSetting.id.desc()).limit(1)) or '').strip()
    show = brand['show_payments_default'] if payments is None else payments
    pdf = render_sales_invoice_pdf(data, brand, history if show else None)
    safe = ''.join(c if c.isalnum() or c in ('-', '_') else '_' for c in inv.invoice_number)[:40] or 'invoice'
    return f'invoice_{safe}.pdf', pdf


def _send_to_client(db: Session, user: User, entity_type: str, record_id: int, what: str, client, subject, body, name, pdf):
    from . import client_mail
    from .db import add_audit
    try:
        to = client_mail.send_document(db, client, subject, body, name, pdf)
    except client_mail.NotReady as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except Exception:
        raise HTTPException(502, 'The mail server did not accept the email. Ask the owner to check the mail settings.') from None
    add_audit(db, 'client_email', entity_type, record_id, f'Emailed {what} to the client', actor=user.username)
    db.commit()
    return {'sent': True, 'to': to}


@router.post('/invoices/{invoice_id}/email')
def email_sales_invoice(invoice_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Email this invoice to the client as a PDF. Only when the Admin has switched client email on."""
    from .client_mail import invoice_email
    from .pdf_branding import invoice_payment_history
    inv = db.get(SalesInvoice, invoice_id)
    if not inv or inv.journal_id is None or inv.journal_id in set(db.scalars(select(FinanceReversal.original_journal_id))):
        raise HTTPException(404, 'Invoice not found.')
    history = invoice_payment_history(db, inv.id)
    client, subject, body = invoice_email(db, inv, history['owed_paise'], history['total_paise'], _today())
    return _send_to_client(db, user, 'sales_invoice', inv.id, f'invoice {inv.invoice_number}', client, subject, body,
                           *invoice_pdf(db, inv))


@router.get('/invoices/{invoice_id}/payment-history')
def sales_invoice_payment_history(invoice_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """Every receipt, advance, TDS deduction and credit note applied to one invoice, with how many part-payments came in."""
    from .bookkeeping_share import compose_message, share_block
    from .client_mail import can_send
    from .document_details import invoice_details
    from .pdf_branding import invoice_payment_history, load_brand
    inv = db.get(SalesInvoice, invoice_id)
    if not inv:
        raise HTTPException(404, 'Invoice not found.')
    hist = invoice_payment_history(db, invoice_id)
    client = db.get(Party, inv.client_id)
    company = db.get(AccountingEntity, inv.entity_id)
    from .retention import invoice_position
    now = invoice_position(db, inv, hist['owed_paise'], _today().isoformat())
    subject, body = compose_message('invoice', party=client.name if client else '', company=company.name if company else '',
                                    number=inv.invoice_number, total=hist['total_paise'], owed=now['due_paise'], due_date=now['due_date'],
                                    today=_today().isoformat(), held=now['held_paise'], held_until=now['held_until'])
    accounts = [{'id': a.id, 'name': a.name, 'kind': a.kind} for a in db.scalars(select(GLAccount).where(
        GLAccount.entity_id == inv.entity_id, GLAccount.kind.in_(('bank', 'cash')), postable_clause()).order_by(GLAccount.name))]
    # v88: expense accounts a bad debt can be written off to, the likeliest (named bad debt) first.
    expense = sorted(db.scalars(select(GLAccount).where(
        GLAccount.entity_id == inv.entity_id, GLAccount.kind == 'expense', postable_clause())), key=lambda a: ('bad debt' not in (a.name or '').lower(), a.name or ''))
    return {**hist, 'due_now_paise': now['due_paise'], 'held_paise': now['held_paise'], 'held_until': now['held_until'],
            'show_by_default': load_brand(db)['show_payments_default'], 'entity_id': inv.entity_id,
            'expense_accounts': [{'id': a.id, 'name': a.name} for a in expense],
            'accounts': accounts, 'today': _today().isoformat(),
            'share': {**share_block(client, subject, body), 'can_send': can_send(db, client)},
            'details': invoice_details(db, inv),
            'doc_date': inv.invoice_date}   # the receipt form's earliest date: a receipt can't predate its invoice


def _entity_look(db: Session, entity_id: int, doc_type: str = ''):
    from .pdf_branding import load_brand
    from .pdf_templates import Look
    ent = db.get(AccountingEntity, entity_id)
    gstin = (db.scalar(select(FinanceTaxSetting.gstin).where(FinanceTaxSetting.entity_id == entity_id)
                       .order_by(FinanceTaxSetting.id.desc()).limit(1)) or '').strip()
    return Look(load_brand(db), ent.name if ent else '', gstin, doc_type)


def _pdf(content: bytes, name: str) -> Response:
    safe = ''.join(c if c.isalnum() or c in ('-', '_') else '_' for c in name)[:60] or 'document'
    return Response(content=content, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="{safe}.pdf"'})


def receipt_balance_after(db: Session, rec: SalesReceipt, inv: SalesInvoice) -> int:
    """What the invoice still owed right after this receipt, on the receipt's own date. Before, a receipt PDF
    printed what the invoice owes today, so the receipt for a first part-payment said 'Balance due Rs 0' once the
    client had paid the rest. Later receipts on the same day are added back so each receipt shows its own step."""
    from .sales_receipts import _invoice_owed_expr, _reversed_subq
    owed = int(db.scalar(select(_invoice_owed_expr(rec.receipt_date)).where(SalesInvoice.id == inv.id)) or 0)
    later = db.scalar(select(func.coalesce(func.sum(SalesReceipt.amount_paise + SalesReceipt.tds_paise), 0)).where(
        SalesReceipt.invoice_id == inv.id, SalesReceipt.receipt_date == rec.receipt_date, SalesReceipt.id > rec.id,
        SalesReceipt.journal_id.is_not(None), ~_reversed_subq(SalesReceipt.journal_id)))
    return max(0, owed + int(later or 0))


@router.get('/receipts/{receipt_id}/pdf')
def sales_receipt_pdf(receipt_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """A4 payment receipt for one posted client receipt."""
    rec = db.get(SalesReceipt, receipt_id)
    inv = db.get(SalesInvoice, rec.invoice_id) if rec else None
    if rec is None or inv is None or not rec.journal_id:
        raise HTTPException(404, 'Posted receipt not found.')
    return _pdf(*reversed(receipt_pdf(db, rec, inv)))


def receipt_pdf(db: Session, rec: SalesReceipt, inv: SalesInvoice) -> tuple[str, bytes]:
    """(file name without .pdf, PDF) for one posted client receipt."""
    from .pdf_templates import render_receipt
    client = db.get(Party, inv.client_id)
    deposit = db.get(GLAccount, rec.deposit_account_id)
    data = {'reference': rec.reference, 'client_name': client.name if client else '', 'client_gstin': client.gstin if client and client.gstin else '',
            'amount_paise': rec.amount_paise, 'tds_paise': rec.tds_paise, 'receipt_date': rec.receipt_date,
            'deposit_account': deposit.name if deposit else '', 'invoice_number': inv.invoice_number,
            'invoice_total_paise': inv.total_paise, 'invoice_balance_paise': receipt_balance_after(db, rec, inv),
            'reversed': bool(db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == rec.journal_id)))}
    return f'receipt_{rec.reference}', render_receipt(data, _entity_look(db, inv.entity_id, 'payment_receipt'))


@router.get('/payments-received')
def payments_received(entity_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """Every client payment and retainer this company received, across all clients, newest first (Zoho's
    Payments Received list). Before, a payment could only be found by first picking the right client."""
    if db.get(AccountingEntity, entity_id) is None:
        raise HTTPException(404, 'Company not found.')
    allowed = visible_project_ids(db, user)
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    rec_q = (select(SalesReceipt, SalesInvoice).join(SalesInvoice, SalesInvoice.id == SalesReceipt.invoice_id)
             .where(SalesInvoice.entity_id == entity_id, SalesReceipt.journal_id.is_not(None)))
    adv_q = select(SalesAdvance).where(SalesAdvance.entity_id == entity_id, SalesAdvance.journal_id.is_not(None))
    if allowed is not None:
        rec_q = rec_q.where(SalesInvoice.project_id.in_(allowed))
        adv_q = adv_q.where(SalesAdvance.project_id.in_(allowed))
    receipts = db.execute(rec_q).all()
    advances = db.scalars(adv_q).all()
    client_ids = {inv.client_id for _, inv in receipts} | {a.client_id for a in advances}
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.id.in_(client_ids or {-1})))}
    rows = [{'kind': 'payment', 'id': rec.id, 'date': rec.receipt_date, 'client_id': inv.client_id,
             'client_name': names.get(inv.client_id, ''), 'reference': rec.reference,
             'invoice_id': inv.id, 'invoice_number': inv.invoice_number, 'amount_paise': rec.amount_paise,
             'tds_paise': rec.tds_paise, 'reversed': rec.journal_id in rev_ids} for rec, inv in receipts]
    rows += [{'kind': 'retainer', 'id': a.id, 'date': a.receipt_date, 'client_id': a.client_id,
              'client_name': names.get(a.client_id, ''), 'reference': a.reference, 'invoice_id': None,
              'invoice_number': '', 'amount_paise': a.amount_paise, 'tds_paise': 0,
              'reversed': a.journal_id in rev_ids} for a in advances]
    rows.sort(key=lambda r: (r['date'], r['kind'] == 'payment', r['id']), reverse=True)
    live = [r for r in rows if not r['reversed']]
    return {'payments': rows[:500], 'total': len(rows),
            'received_paise': sum(r['amount_paise'] for r in live), 'tds_paise': sum(r['tds_paise'] for r in live)}


def credit_note_balances(db: Session, note: SalesCreditNote, inv: SalesInvoice) -> dict:
    """What the invoice owed just before and just after this credit note, on the note's own date. Before, the PDF
    used what the invoice owes today, so a payment that came in later made the note say the balance before it was
    only the note's own amount. An undone note never counted, so both figures are the same."""
    from .sales_receipts import _invoice_owed_expr
    after = max(0, int(db.scalar(select(_invoice_owed_expr(note.note_date)).where(SalesInvoice.id == inv.id)) or 0))
    undone = bool(db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == note.journal_id)))
    return {'balance_after_paise': after, 'balance_before_paise': after if undone else after + int(note.total_paise)}


def _note_gst_split(note) -> dict:
    """CGST and SGST for a credit note split in half (v88), so the PDF shows both; empty for one GST account."""
    from .credit_debit_notes import tax_parts
    parts = tax_parts(note)
    return {'cgst_paise': parts[0][1], 'sgst_paise': parts[1][1]} if len(parts) == 2 else {}


@router.get('/credit-notes/{note_id}/pdf')
def sales_credit_note_pdf(note_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """A4 credit note for one posted client credit note."""
    from .pdf_templates import render_credit_note
    note = db.get(SalesCreditNote, note_id)
    if note is None or not note.journal_id:
        raise HTTPException(404, 'Posted credit note not found.')
    inv = db.get(SalesInvoice, note.invoice_id) if note.invoice_id else None
    client = db.get(Party, note.client_id)
    effect = {} if inv is None else {'invoice_date': inv.invoice_date, 'invoice_total_paise': inv.total_paise,
                                     **credit_note_balances(db, note, inv)}
    data = {**effect, 'journal_id': note.journal_id, 'ticket_id': getattr(note, 'ticket_id', None), 'note_number': note.note_number, 'note_date': note.note_date, 'client_name': client.name if client else '',
            'client_gstin': client.gstin if client and client.gstin else '', 'invoice_number': inv.invoice_number if inv else '',
            'reason': note.reason, 'taxable_paise': note.taxable_paise, 'tax_paise': note.tax_paise, 'total_paise': note.total_paise,
            **_note_gst_split(note),
            'reversed': bool(db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == note.journal_id)))}
    return _pdf(render_credit_note(data, _entity_look(db, note.entity_id, 'credit_note')), f'credit_note_{note.note_number}')


@router.get('/quotes/{quote_id}/pdf')
def sales_quote_pdf(quote_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """A4 quotation for one quote version."""
    q = db.get(SalesQuote, quote_id)
    if q is None:
        raise HTTPException(404, 'Quote not found.')
    return _pdf(*reversed(quote_pdf(db, q)))


@router.post('/quotes/{quote_id}/email')
def email_sales_quote(quote_id: int, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """Email this quote version to the client as a PDF. Only when the Admin has switched client email on."""
    q = db.get(SalesQuote, quote_id)
    if q is None:
        raise HTTPException(404, 'Quote not found.')
    client, company = db.get(Party, q.client_id), db.get(AccountingEntity, q.entity_id)
    studio = company.name if company else 'our studio'
    name, pdf = quote_pdf(db, q)
    body = (f'Hello {client.name if client else ""},\n\nQuote {q.quote_number} is attached. '
            f'It is valid until {q.valid_until}.\n\nRegards,\n{studio}')
    return _send_to_client(db, user, 'sales_quote', q.id, f'quote {q.quote_number} version {q.version}', client,
                           f'Quote {q.quote_number} from {studio}', body, f'{name}.pdf', pdf)


def quote_pdf(db: Session, q: SalesQuote) -> tuple[str, bytes]:
    """(file name without .pdf, PDF) for one quote version."""
    from .pdf_templates import render_quote
    client = db.get(Party, q.client_id)
    proj = db.get(Project, q.project_id) if q.project_id else None
    lines = db.scalars(select(SalesQuoteLine).where(SalesQuoteLine.quote_id == q.id).order_by(SalesQuoteLine.id)).all()
    data = {'quote_number': q.quote_number, 'version': q.version, 'quote_date': q.quote_date, 'valid_until': q.valid_until,
            'client_name': client.name if client else '', 'client_gstin': client.gstin if client and client.gstin else '',
            'project_name': proj.name if proj else '', 'subtotal_paise': q.subtotal_paise, 'tax_paise': q.tax_paise,
            'total_paise': q.total_paise, 'note': q.note,
            'accepted': db.scalar(select(SalesQuoteAcceptance.id).where(SalesQuoteAcceptance.quote_id == q.id)) is not None,
            'lines': [{'description': l.description, 'sac_hsn': l.sac_hsn, 'quantity': qty_number(line_milli(l)), 'rate_paise': l.rate_paise,
                       'tax_rate_bps': l.tax_rate_bps, 'discount_bps': l.discount_bps, 'list_rate_paise': l.list_rate_paise,
                       'taxable_paise': quote_line_value(l), 'line_total_paise': l.line_total_paise} for l in lines]}
    return f'quote_{q.quote_number}_v{q.version}', render_quote(data, _entity_look(db, q.entity_id, 'quote'))


class SalesReceiptIn(BaseModel):
    invoice_id: int
    deposit_account_id: int
    tds_account_id: int | None = None
    amount_paise: int = Field(gt=0)
    tds_paise: int = Field(default=0, ge=0)
    receipt_date: str = Field(min_length=10, max_length=10)
    reference: str = Field(default='', max_length=120)   # may be empty for cash
    note: str = Field(default='', max_length=500)
    receipt_ids: list[int] = Field(default_factory=list, max_length=5)
    request_key: str | None = Field(default=None, max_length=120)


class SalesAdvanceIn(BaseModel):
    entity_id: int
    client_id: int | None = None
    project_id: int | None = None
    deposit_account_id: int
    advance_account_id: int
    amount_paise: int = Field(gt=0)
    receipt_date: str = Field(min_length=10, max_length=10)
    reference: str = Field(default='', max_length=120)   # may be empty for cash
    request_key: str | None = Field(default=None, max_length=120)


class SalesAdvanceAllocateIn(BaseModel):
    advance_id: int
    invoice_id: int
    amount_paise: int = Field(gt=0)
    allocation_date: str = Field(min_length=10, max_length=10)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/receipts')
def create_sales_receipt_draft(v: SalesReceiptIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-2: Draft a client receipt (with optional TDS) against a sales invoice."""
    import uuid
    from .main import _manual_draft
    key = v.request_key or uuid.uuid4().hex
    payload = v.model_dump(exclude={'request_key'} | {k for k in ('note', 'receipt_ids') if not getattr(v, k)})
    payload['idempotency_key'] = f'srec:{user.id}:{key}'[:120]
    if v.tds_paise and not v.tds_account_id:       # the short form on the invoice itself has no box for it
        payload['tds_account_id'] = _tds_account(db, v.invoice_id)
    try:
        return _manual_draft(db, user, 'sales_receipt', payload,
                             evidence='Client receipt drafted in Sales', request_key=key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/advances')
def create_sales_advance_draft(v: SalesAdvanceIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-2: Draft a client retainer / advance posted to Client Advances liability."""
    import uuid
    from .main import _manual_draft
    key = v.request_key or uuid.uuid4().hex
    payload = v.model_dump(exclude={'request_key'})
    payload['idempotency_key'] = f'sadv:{user.id}:{key}'[:120]
    try:
        return _manual_draft(db, user, 'sales_advance', payload,
                             evidence='Client advance drafted in Sales', request_key=key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/advances/allocate')
def allocate_sales_advance_draft(v: SalesAdvanceAllocateIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-2: Draft applying a client advance to a sales invoice."""
    import uuid
    from .main import _manual_draft
    key = v.request_key or uuid.uuid4().hex
    payload = v.model_dump(exclude={'request_key'})
    payload['idempotency_key'] = f'salloc:{user.id}:{key}'[:120]
    try:
        return _manual_draft(db, user, 'sales_allocate_advance', payload,
                             evidence='Client advance allocation drafted in Sales', request_key=key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


def _statement_period(date_from: str | None, date_to: str | None) -> None:
    from datetime import date as _date
    for label, day in (('From', date_from), ('To', date_to)):
        if day:
            try:
                ok = len(day) == 10 and _date.fromisoformat(day).isoformat() == day
            except ValueError:
                ok = False
            if not ok:
                raise HTTPException(422, f'The {label} date must be a real day written as YYYY-MM-DD, like 2026-11-30.')
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, 'The From date must be on or before the To date.')


@router.get('/clients/{client_id}/statement')
def get_customer_statement(client_id: int, entity_id: int | None = None, date_from: str | None = None,
                           date_to: str | None = None, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """M3-2: Customer statement showing invoices, open receivable, and unallocated retainers, plus the client's
    account for a period: the balance at the start, each item with the balance after it, and the balance at the end."""
    from .sales_receipts import customer_statement
    _statement_period(date_from, date_to)
    try:
        return customer_statement(db, client_id, entity_id=entity_id, date_from=date_from or None, date_to=date_to or None)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.get('/clients/{client_id}/statement.pdf')
def get_customer_statement_pdf(client_id: int, entity_id: int | None = None, date_from: str | None = None,
                               date_to: str | None = None, user: User = Depends(permit(*FINANCE_READ)),
                               db: Session = Depends(get_db)):
    """A4 client statement of account (same figures as the Customer statement screen), with the account for the
    period when From or To is given."""
    from .pdf_templates import render_client_statement
    from .sales_receipts import customer_statement
    _statement_period(date_from, date_to)
    try:
        data = customer_statement(db, client_id, entity_id=entity_id, date_from=date_from or None, date_to=date_to or None)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    company = entity_id or db.scalar(select(SalesInvoice.entity_id).where(SalesInvoice.client_id == client_id).limit(1))
    look = _entity_look(db, company or db.scalar(select(AccountingEntity.id).order_by(AccountingEntity.id).limit(1)), 'client_statement')
    return _pdf(render_client_statement(data, look), f"statement_{data['client']['name']}")


class VendorCreditIn(BaseModel):
    entity_id: int
    supplier_id: int
    project_id: int | None = None
    note_number: str = Field(min_length=1, max_length=80)
    note_date: str = Field(min_length=10, max_length=10)
    ap_account_id: int
    expense_account_id: int
    tax_account_id: int | None = None
    sgst_account_id: int | None = None   # v88: set to split the GST into CGST (tax account) and SGST
    taxable_paise: int = Field(gt=0)
    tax_paise: int = Field(default=0, ge=0)
    reason: str = Field(min_length=3, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


class SalesCreditNoteIn(BaseModel):
    entity_id: int
    client_id: int | None = None
    invoice_id: int | None = None
    project_id: int | None = None
    note_number: str = Field(min_length=1, max_length=80)
    note_date: str = Field(min_length=10, max_length=10)
    ar_account_id: int
    income_account_id: int
    tax_account_id: int | None = None
    sgst_account_id: int | None = None   # v88: set to split the GST into CGST (tax account) and SGST
    taxable_paise: int = Field(gt=0)
    tax_paise: int = Field(default=0, ge=0)
    reason: str = Field(min_length=3, max_length=300)
    request_key: str | None = Field(default=None, max_length=120)


@router.post('/vendor-credits')
def create_vendor_credit_draft(v: VendorCreditIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-3: Draft a vendor credit / purchase return for approval."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'finance_vendor_credit', payload,
                             evidence='Supplier credit drafted in Books/Sales', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.post('/credit-notes')
def create_sales_credit_note_draft(v: SalesCreditNoteIn, user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """M3-3: Draft a client credit note / sales return for approval."""
    from .main import _manual_draft
    payload = v.model_dump(exclude={'request_key'})
    try:
        return _manual_draft(db, user, 'sales_credit_note', payload,
                             evidence='Client credit note drafted in Sales', request_key=v.request_key)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get('/unbilled-time')
def unbilled_time(project_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """Approved hours on this project that are not on an active invoice yet. Hours only: no staff cost."""
    from .access import require_project_access
    from .time_billing import unbilled
    require_project_access(db, user, project_id)
    return {'people': unbilled(db, project_id)}


@router.get('/unbilled-expenses')
def unbilled_expenses(entity_id: int, client_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    """Billable Books expenses for this client that are not on an active invoice yet."""
    from .expense_billing import unbilled
    return {'expenses': unbilled(db, entity_id, client_id)}
