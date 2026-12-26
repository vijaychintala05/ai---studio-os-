"""M3-1: Approved client sales invoices with CGST §170 nearest-₹1 rounding,
balanced GL posting (Dr AR / Cr Revenue + Output GST ± Rounding Off),
append-only reversal, and ReportLab Tax Invoice PDF.
"""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO

from sqlalchemy import select
from sqlalchemy.orm import Session

from .number_input import gst_amounts, whole_number
from .quantity import line_value, parse_quantity, whole_part
from .project_links import project_client, project_for_company
from .chart_rules import account_is_postable
from .validators import day_or_none
from .money_format import inr
from .db import (AccountingEntity, ClosedAccountingPeriod, FinanceReversal, GLAccount, GLJournal, GLLine,
                 SalesInvoice, SalesInvoiceLine, SalesQuote, SalesQuoteAcceptance, add_audit)


def assert_period_open(db: Session, entity_id: int, ym: str) -> None:
    if db.scalar(select(ClosedAccountingPeriod.id).where(
            ClosedAccountingPeriod.entity_id == entity_id,
            ClosedAccountingPeriod.year_month == ym)):
        raise ValueError(f'Accounting period {ym} is closed for this company.')


def assert_dated_open(db: Session, entity_id: int, day: str, *areas: str) -> None:
    """The month must not be closed, and none of the given areas (sales, purchases, bank) may be locked for
    that month. A reversal carries its original's date, so it is checked against the original's day."""
    assert_period_open(db, entity_id, day[:7])
    from . import period_rules
    for area in areas:
        period_rules.check_document_date(db, entity_id, area, day)

SALES_INVOICE_TYPES = frozenset({'sales_invoice', 'sales_reverse_invoice'})
SALES_INVOICE_FIELDS = {
    'sales_invoice': {'entity_id', 'client_id', 'project_id', 'quote_id', 'invoice_number',
                      'invoice_date', 'due_date', 'place_of_supply', 'supply_type',
                      'ar_account_id', 'cgst_account_id', 'sgst_account_id', 'igst_account_id',
                      'rounding_account_id', 'lines', 'note', 'expense_ids', 'time_entry_ids', 'retention_paise', 'retention_due_date'},
    'sales_reverse_invoice': {'invoice_id', 'reason'},
}


def iso_day(val, label: str) -> str:
    """A real calendar day written as YYYY-MM-DD. date.fromisoformat alone also takes week dates such as
    2026-W48-1 (stored as typed, so they broke every date comparison) and refuses a bad day in Python's words."""
    day = day_or_none(str(val or ''))
    if day is None:
        raise ValueError(f'{label} must be a real day written as YYYY-MM-DD, like 2026-11-30.')
    return day.isoformat()


def _iso(val: str, label: str) -> str:
    return iso_day(val, label)


def round_nearest_rupee_paise(raw_paise: int) -> tuple[int, int]:
    """CGST Section 170 nearest-₹1 rounding (half-up). Returns (rounded_paise, rounding_diff_paise)."""
    rounded = ((raw_paise + 50) // 100) * 100
    return rounded, rounded - raw_paise


def _gst_acc(acc, side, label):
    from .tax_engine import check_gst_account
    return check_gst_account(acc, side, label)


def _posting_acc(db: Session, ent_id: int, acc_id: int | None, label: str) -> GLAccount:
    acc = db.get(GLAccount, int(acc_id or 0))
    if not acc or acc.entity_id != ent_id or not account_is_postable(db, acc):
        raise ValueError(f'Choose an active posting account for {label}.')
    return acc


ROUNDING_NAMES = ('rounding off', 'round off', 'rounding', 'rounding account', 'rounded off')


def _client_account(db: Session, ent_id: int, client) -> int | None:
    """The account this client's invoices go to: their own one, or the company's one receivables account. None when the
    company has neither yet; approving the invoice then opens the client's account."""
    from .chart_of_accounts import chart_rows
    rows = [r for r in chart_rows(db, ent_id).values() if r['postable']]
    own = [r['id'] for r in rows if r['kind'] == 'debtor' and r['party_id'] == client.id]
    if len(own) == 1:
        return own[0]
    shared = sorted((str(r.get('code') or ''), r['id']) for r in rows if not r['party_id']
                    and (r.get('account_type') == 'accounts_receivable' or r['kind'] == 'debtor'))
    return shared[0][1] if shared else None


def _rounding_account(db: Session, ent_id: int) -> int | None:
    for acc in db.scalars(select(GLAccount).where(GLAccount.entity_id == ent_id, GLAccount.kind.in_(('expense', 'income'))).order_by(GLAccount.id)):
        if (acc.code == 'ROUNDING_OFF' or acc.name.strip().casefold() in ROUNDING_NAMES) and account_is_postable(db, acc):
            return acc.id
    return None


def _open_account(db: Session, item, actor, payload: dict) -> GLAccount:
    """Open one account as part of approving this invoice, by the same rules and with the same record as opening it by hand."""
    from types import SimpleNamespace
    from . import chart_of_accounts as coa
    made = db.info.get('finance_created')
    kept = dict(made) if made else {}
    coa.validate(db, 'finance_open_account', payload, item.ticket_id)
    result = coa.apply(db, SimpleNamespace(id=item.id, ticket_id=item.ticket_id, item_type='finance_open_account',
                                           after_data=payload), getattr(actor, 'username', actor))
    db.info['finance_created'] = kept
    return db.get(GLAccount, result['id'])


def _open_client_account(db: Session, item, actor, ent_id: int, client) -> int:
    from .chart_of_accounts import _same_name, chart_rows
    from .db import GLAccountProfile
    name = client.name.strip()[:160]
    if _same_name(chart_rows(db, ent_id), name):
        name = f'{name} (client)'
    account = _open_account(db, item, actor, {'entity_id': ent_id, 'name': name, 'account_type': 'accounts_receivable'})
    profile = db.scalar(select(GLAccountProfile).where(GLAccountProfile.account_id == account.id))
    if profile is not None and profile.party_id is None:
        profile.party_id = client.id
        db.flush()
    return account.id


def opens_accounts_note(db: Session, data: dict) -> str | None:
    """The line a reviewer sees when approving this invoice also opens an account in Books."""
    from .db import Party
    ent_id, client = data.get('entity_id'), db.get(Party, data['client_id']) if type(data.get('client_id')) is int else None
    if type(ent_id) is not int or client is None or data.get('ar_account_id') or _client_account(db, ent_id, client):
        return None
    return f'Approving this invoice also opens an account for {client.name} in Books.'


# "Wall panelling, per sq ft": the unit is part of a quote line's words (sales.js), and a stage of it is a sum, not a quantity.
UNIT_WORDS = re.compile(r', per [a-z ]{2,10}$')


def stage_codes(db: Session, billing: dict, lines_map: dict) -> dict[int, str]:
    """The SAC or HSN typed for a quote line on an earlier stage invoice, for a quote that was saved without one.
    A stage invoice line carries the quote line's words followed by its share, such as "(30% stage)"."""
    latest = {inv['id']: quote for quote, row in billing.items() for inv in row['invoices']}
    if not latest:
        return {}
    typed: dict[tuple[int, str], str] = {}
    for x in db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id.in_(latest)).order_by(SalesInvoiceLine.invoice_id, SalesInvoiceLine.id)):
        if x.sac_hsn:
            typed[latest[x.invoice_id], x.description.rsplit(' (', 1)[0]] = x.sac_hsn
    return {line.id: code for quote, lines in lines_map.items() for line in lines
            if not line.sac_hsn and (code := typed.get((quote, UNIT_WORDS.sub('', line.description)[:230])))}


def quote_billing(db: Session, quote_ids) -> dict[int, dict]:
    """For each quote: the live invoices raised from it and how much of its value before GST they have taken.

    A quote may be billed in stages. Recharged expenses on a stage invoice are not part of the quote, so they do not
    count against it. Reversed invoices free their share again."""
    from .db import FinanceExpense, FinanceExpenseBilling
    from .expense_billing import billed_amount, cost_before_tax
    ids, out = list(quote_ids), {}
    if not ids:
        return out
    invoices = []
    for start in range(0, len(ids), 900):
        invoices += db.scalars(select(SalesInvoice).where(
            SalesInvoice.quote_id.in_(ids[start:start + 900]), SalesInvoice.journal_id.is_not(None),
            SalesInvoice.journal_id.not_in(select(FinanceReversal.original_journal_id))).order_by(SalesInvoice.id)).all()
    recharged: dict[int, int] = {}
    for start in range(0, len(invoices), 900):
        chunk = [i.id for i in invoices[start:start + 900]]
        for link, expense in db.execute(select(FinanceExpenseBilling, FinanceExpense).join(
                FinanceExpense, FinanceExpense.id == FinanceExpenseBilling.expense_id).where(
                FinanceExpenseBilling.invoice_id.in_(chunk))):
            recharged[link.invoice_id] = recharged.get(link.invoice_id, 0) + billed_amount(cost_before_tax(expense), expense.markup_bps)
    for inv in invoices:
        row = out.setdefault(inv.quote_id, {'billed_paise': 0, 'invoices': []})
        row['billed_paise'] += inv.subtotal_paise - recharged.get(inv.id, 0)
        row['invoices'].append({'id': inv.id, 'invoice_number': inv.invoice_number})
    return out


def _check_stage(db: Session, quote: SalesQuote, amount_paise: int) -> None:
    so_far = quote_billing(db, [quote.id]).get(quote.id)
    if not so_far:
        return   # the first invoice may differ from the quote, as before
    left = quote.subtotal_paise - so_far['billed_paise']
    if left <= 0:
        raise ValueError(f'Quote {quote.quote_number} was already turned into invoice {so_far["invoices"][-1]["invoice_number"]}. '
                         'Reverse that invoice first if it needs to be raised again.')
    if amount_paise > left:
        raise ValueError(f'Only {inr(left, always_decimals=True)} before GST of quote {quote.quote_number} is left to bill.')


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ == 'sales_invoice':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        proj_id = d.get('project_id')
        project = project_for_company(db, proj_id, ent_id, actor)
        client = project_client(db, project, d.get('client_id'))
        client_id = client.id
        quote_id = d.get('quote_id')
        accept_quote = False
        if quote_id is not None:
            q = db.get(SalesQuote, int(quote_id))
            if not q or (q.entity_id, q.client_id, q.project_id) != (ent_id, client_id, proj_id):
                raise ValueError('Choose a quote for this company, client, and project.')
            # A quote that is not accepted yet is accepted by approving its invoice, on the invoice date, so a sale
            # needs one approval fewer. The acceptance's own checks run once the invoice date is known (below).
            accepted_on = db.scalar(select(SalesQuoteAcceptance.accepted_date).where(SalesQuoteAcceptance.quote_id == q.id))
            accept_quote = not accepted_on
            quote_id = q.id
        inv_no = str(d.get('invoice_number') or '').strip()
        if not inv_no or len(inv_no) > 80:
            raise ValueError('Invoice number is required (up to 80 characters).')
        from .doc_numbers import taken_number
        taken = taken_number(db, SalesInvoice.invoice_number, inv_no, SalesInvoice.entity_id == ent_id)
        if taken:   # our own numbers are never reused, even after a reversal
            raise ValueError(f'Duplicate invoice number {taken} in this company.')
        inv_date = _iso(d.get('invoice_date'), 'Invoice date')
        if accept_quote:
            from .sales_quotes import validate as _validate_quote
            _validate_quote(db, 'sales_accept_quote', {'quote_id': quote_id, 'accepted_date': inv_date}, actor)
        due_date = _iso(d.get('due_date'), 'Due date')
        if due_date < inv_date:
            raise ValueError('Due date cannot be earlier than invoice date.')
        if quote_id is not None and accepted_on and inv_date < accepted_on:
            # A quote is billed once the client accepts it; an earlier invoice date is a typing slip.
            raise ValueError(f'The invoice date cannot be earlier than the day quote {q.quote_number} was accepted ({accepted_on}).')
        assert_dated_open(db, ent_id, inv_date, 'sales')
        supply_type = str(d.get('supply_type') or 'intra').strip().lower()
        if supply_type not in ('intra', 'inter'):
            raise ValueError('Supply type must be intra or inter.')
        place_of_supply = str(d.get('place_of_supply') or '').strip()[:40]
        from .expense_lines import company_state
        home = company_state(db, ent_id)
        if not home:
            from .expense_lines import STATE_NOT_SET
            raise ValueError(STATE_NOT_SET)
        if not place_of_supply:   # no place given: the supply is in the company's own state
            if supply_type != 'intra':
                raise ValueError('Choose the place of supply (the state where the work is done) for an inter-state invoice.')
            from .gst_states import place_label
            place_of_supply = place_label(home)
        code = re.search(r'\((\d{2})\)', place_of_supply)
        if code and (code.group(1) == home) != (supply_type == 'intra'):
            raise ValueError(f'Place of supply {place_of_supply} is '
                             + ('in this company\'s own state, so charge CGST and SGST (supply type intra).'
                                if code.group(1) == home else
                                'in another state, so charge IGST (supply type inter).'))
        ar_id = d.get('ar_account_id') or _client_account(db, ent_id, client)
        ar_acc = _posting_acc(db, ent_id, ar_id, 'Accounts Receivable') if ar_id else None   # None: opened on approval

        raw_lines = d.get('lines') or []
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ValueError('Add at least one invoice line.')
        from .sales_quotes import line_discount
        lines = []
        subtotal = cgst_tot = sgst_tot = igst_tot = 0
        for idx, ln in enumerate(raw_lines, start=1):
            inc_acc = _posting_acc(db, ent_id, ln.get('income_account_id'), f'line {idx} income account')
            if inc_acc.kind not in ('income', 'revenue'):
                raise ValueError(f'Line {idx}: {inc_acc.name} is not an income account. Choose an income account, '
                                 'so the sale shows in Profit and Loss.')
            desc = str(ln.get('description') or '').strip()
            if not desc:
                raise ValueError(f'Line {idx}: description is required.')
            milli = parse_quantity(ln.get('quantity'), f'Line {idx}: quantity')
            rate = whole_number(ln.get('rate_paise'), f'Line {idx}: rate (paise)')
            bps = whole_number(ln.get('tax_rate_bps'), f'Line {idx}: tax rate (basis points)')
            if rate <= 0:
                raise ValueError(f'Line {idx}: quantity and rate must be positive.')
            from .tax_engine import check_gst_rate
            check_gst_rate(bps, f'Line {idx}: GST rate')   # the one rate list, as bills and expenses use
            disc, list_rate = line_discount(ln, rate, idx)
            taxable = line_value(milli, rate, disc, list_rate)
            if disc:      # the invoice keeps the rate after discount, so its words say what was taken off
                words = f' ({disc / 100:g}% off {inr(list_rate, always_decimals=True)})'
                desc = desc[:250 - len(words)] + words
            if taxable <= 0:
                raise ValueError(f'Line {idx}: quantity times rate comes to less than one paisa.')
            cgst, sgst, igst = gst_amounts(taxable, bps, inter=supply_type != 'intra')
            subtotal += taxable
            cgst_tot += cgst
            sgst_tot += sgst
            igst_tot += igst
            lines.append({
                'income_account_id': inc_acc.id,
                'description': desc[:250],
                'sac_hsn': str(ln.get('sac_hsn') or '').strip()[:20],
                'quantity': whole_part(milli),
                'quantity_milli': milli,
                'rate_paise': rate,
                'taxable_paise': taxable,
                'tax_rate_bps': bps,
                'cgst_paise': cgst,
                'sgst_paise': sgst,
                'igst_paise': igst,
                'line_total_paise': taxable + cgst + sgst + igst,
            })

        from .expense_billing import billed_amount, check_for_invoice, cost_before_tax
        billed = check_for_invoice(db, ent_id, client.id, d.get('expense_ids'))
        recharged = sum(billed_amount(cost_before_tax(e), e.markup_bps) for e in billed or [])
        if billed and subtotal < recharged:
            raise ValueError('The invoice is less than the billable expenses put on it. Add a line for each expense.')
        if quote_id is not None:
            _check_stage(db, q, subtotal - recharged)   # approval checks again, so two drafts cannot both take the rest

        raw_total = subtotal + cgst_tot + sgst_tot + igst_tot
        total_paise, rounding_paise = round_nearest_rupee_paise(raw_total)
        if total_paise <= 0:
            raise ValueError('Invoice total must be positive.')

        cgst_acc_id = _gst_acc(_posting_acc(db, ent_id, d.get('cgst_account_id'), 'Output CGST'), 'output', 'Output CGST').id if cgst_tot > 0 else None
        sgst_acc_id = _gst_acc(_posting_acc(db, ent_id, d.get('sgst_account_id'), 'Output SGST'), 'output', 'Output SGST').id if sgst_tot > 0 else None
        igst_acc_id = _gst_acc(_posting_acc(db, ent_id, d.get('igst_account_id'), 'Output IGST'), 'output', 'Output IGST').id if igst_tot > 0 else None
        round_acc_id = None
        if rounding_paise != 0 and (given := d.get('rounding_account_id') or _rounding_account(db, ent_id)):
            round_acc_id = _posting_acc(db, ent_id, given, 'Rounding Off').id   # else opened on approval

        from .retention import check as check_retention
        check_retention(d, total_paise, due_date)
        from .time_billing import check as check_time
        check_time(db, proj_id, d.get('time_entry_ids'))   # again at approval, so two drafts cannot bill the same hours
        return {
            'entity_id': ent_id, 'client_id': client.id, 'project_id': proj_id, 'quote_id': quote_id,
            'invoice_number': inv_no, 'invoice_date': inv_date, 'due_date': due_date,
            'place_of_supply': place_of_supply, 'supply_type': supply_type,
            'ar_account_id': ar_acc.id if ar_acc else None, 'cgst_account_id': cgst_acc_id,
            'sgst_account_id': sgst_acc_id, 'igst_account_id': igst_acc_id,
            'rounding_account_id': round_acc_id,
            'lines': lines, 'subtotal_paise': subtotal, 'cgst_paise': cgst_tot,
            'sgst_paise': sgst_tot, 'igst_paise': igst_tot,
            'rounding_paise': rounding_paise, 'total_paise': total_paise,
            'note': str(d.get('note') or '').strip()[:400],
            'expense_ids': [e.id for e in billed],
            'accept_quote': accept_quote,
        }

    if typ == 'sales_reverse_invoice':
        inv_id = int(d.get('invoice_id') or 0)
        inv = db.get(SalesInvoice, inv_id)
        if not inv or not inv.journal_id:
            raise ValueError('Posted sales invoice not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == inv.journal_id)):
            raise ValueError('This sales invoice has already been reversed.')
        from .sales_receipts import invoice_outstanding
        if invoice_outstanding(db, inv.id) < inv.total_paise:
            raise ValueError('First reverse every receipt, applied advance, credit note and bad debt write-off on this invoice (Reverse buttons in its details), then reverse the invoice.')
        # The approved budget of a project can be worked out from one invoice (project_budget.apply_budget_from_invoice).
        # Reversing that invoice would leave the budget resting on a sale that no longer exists, so it is set again first.
        from .db import Project
        based = db.scalar(select(Project.name).where(Project.budget_source_invoice_id == inv.id,
                                                     Project.deleted_at.is_(None)).limit(1))
        if based:
            raise ValueError(f'Invoice {inv.invoice_number} sets the approved budget of {based}. Set that budget again, '
                             'from another invoice or by hand, then reverse this invoice.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for reversing the invoice.')
        assert_dated_open(db, inv.entity_id, inv.invoice_date, 'sales')
        return {'invoice_id': inv.id, 'reason': reason[:300]}

    raise ValueError(f'Unknown sales invoice item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    if typ == 'sales_invoice':
        return {'summary': f"Sales invoice {clean['invoice_number']} for ₹{clean['total_paise'] / 100:,.2f} (rounding {clean['rounding_paise']} paise)",
                'lines': []}
    return {'summary': f"Reverse sales invoice #{clean['invoice_id']} ({clean['reason']})", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    from .finance_helpers import finance_submitter

    sub = finance_submitter(db, item)
    clean = validate(db, typ, item.after_data, sub)
    ent_id = clean.get('entity_id')
    if ent_id is not None:
        db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == ent_id).with_for_update())
        db.info.pop('_period_locks', None)
        clean = validate(db, typ, item.after_data, sub)
    if typ == 'sales_invoice':
        from .project_links import adopt_client
        adopt_client(db, clean['project_id'], clean['client_id'], getattr(actor, 'username', actor))
        if clean['ar_account_id'] is None:
            from .db import Party
            clean['ar_account_id'] = _open_client_account(db, item, actor, clean['entity_id'], db.get(Party, clean['client_id']))
        if clean['rounding_paise'] and clean['rounding_account_id'] is None:
            clean['rounding_account_id'] = _open_account(db, item, actor, {
                'entity_id': clean['entity_id'], 'name': 'Rounding Off', 'account_type': 'other_expense', 'code': 'ROUNDING_OFF',
                'description': 'Paise added or taken off to bring an invoice to a whole rupee'}).id
        inv = SalesInvoice(
            entity_id=clean['entity_id'], client_id=clean['client_id'],
            project_id=clean['project_id'], quote_id=clean['quote_id'],
            invoice_number=clean['invoice_number'], invoice_date=clean['invoice_date'],
            due_date=clean['due_date'], place_of_supply=clean['place_of_supply'],
            supply_type=clean['supply_type'], ar_account_id=clean['ar_account_id'],
            subtotal_paise=clean['subtotal_paise'], cgst_paise=clean['cgst_paise'],
            sgst_paise=clean['sgst_paise'], igst_paise=clean['igst_paise'],
            rounding_paise=clean['rounding_paise'], total_paise=clean['total_paise'],
            note=clean['note'], ticket_id=item.ticket_id,
        )
        db.add(inv)
        db.flush()
        if clean.get('accept_quote'):
            db.add(SalesQuoteAcceptance(quote_id=clean['quote_id'], accepted_date=clean['invoice_date'],
                                        note=f"Accepted when invoice {clean['invoice_number']} was approved",
                                        ticket_id=item.ticket_id))
        for ln in clean['lines']:
            db.add(SalesInvoiceLine(invoice_id=inv.id, **ln))
        if clean['expense_ids']:
            from .expense_billing import link as _link_billed
            from .db import FinanceExpense as _FE
            _link_billed(db, inv.id, [db.get(_FE, i) for i in clean['expense_ids']])

        j = GLJournal(
            entity_id=clean['entity_id'],
            source_event='SALES_INVOICE_POSTED',
            event_key=f'sales_invoice:{inv.id}',
            source_id=inv.id,
            ticket_id=item.ticket_id,
            entry_date=clean['invoice_date'],
            status='posted',
        )
        db.add(j)
        db.flush()
        cid = clean['client_id']
        gl_lines = [
            GLLine(journal_id=j.id, account_id=clean['ar_account_id'], side='debit',
                   amount_paise=clean['total_paise'], project_id=clean['project_id'], party_id=cid),
        ]
        for ln in clean['lines']:
            gl_lines.append(GLLine(journal_id=j.id, account_id=ln['income_account_id'], side='credit',
                                   amount_paise=ln['taxable_paise'], project_id=clean['project_id'], party_id=cid))
        if clean['cgst_paise'] > 0:
            gl_lines.append(GLLine(journal_id=j.id, account_id=clean['cgst_account_id'], side='credit',
                                   amount_paise=clean['cgst_paise'], project_id=clean['project_id'], party_id=cid))
        if clean['sgst_paise'] > 0:
            gl_lines.append(GLLine(journal_id=j.id, account_id=clean['sgst_account_id'], side='credit',
                                   amount_paise=clean['sgst_paise'], project_id=clean['project_id'], party_id=cid))
        if clean['igst_paise'] > 0:
            gl_lines.append(GLLine(journal_id=j.id, account_id=clean['igst_account_id'], side='credit',
                                   amount_paise=clean['igst_paise'], project_id=clean['project_id'], party_id=cid))
        if clean['rounding_paise'] > 0:
            gl_lines.append(GLLine(journal_id=j.id, account_id=clean['rounding_account_id'], side='credit',
                                   amount_paise=clean['rounding_paise'], project_id=clean['project_id'], party_id=cid))
        elif clean['rounding_paise'] < 0:
            gl_lines.append(GLLine(journal_id=j.id, account_id=clean['rounding_account_id'], side='debit',
                                   amount_paise=abs(clean['rounding_paise']), project_id=clean['project_id'], party_id=cid))
        db.add_all(gl_lines)
        inv.journal_id = j.id
        db.flush()
        actor_name = actor if isinstance(actor, str) else getattr(actor, 'username', 'system')
        add_audit(db, 'sales_invoice', 'sales_invoice', inv.id,
                  f'Posted sales invoice {inv.invoice_number} (journal #{j.id})', actor=actor_name)
        return {'record_type': 'sales_invoice', 'id': inv.id, 'journal_id': j.id}

    if typ == 'sales_reverse_invoice':
        from .accounting_kernel import _reverse_posted
        inv = db.get(SalesInvoice, clean['invoice_id'])
        rj = _reverse_posted(db, inv.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        return {'record_type': 'sales_reverse_invoice', 'id': inv.id, 'journal_id': rj.id}

    raise ValueError(f'Unknown sales invoice item type: {typ}')


def render_sales_invoice_pdf(data: dict, brand: dict | None = None, history: dict | None = None) -> bytes:
    """A4 GST Tax Invoice in the saved brand. `history` (from pdf_branding.invoice_payment_history) adds the payments block."""
    from .pdf_templates import Look, render_invoice
    return render_invoice(data, Look(brand, data.get('company_name') or '', data.get('company_gstin') or '', 'sales_invoice'), history)


def quote_acceptance_note(db: Session, data: dict) -> str | None:
    """The line a reviewer sees when approving this invoice will also mark its quote accepted."""
    qid = data.get('quote_id')
    if type(qid) is not int or db.scalar(select(SalesQuoteAcceptance.id).where(SalesQuoteAcceptance.quote_id == qid)):
        return None
    q = db.get(SalesQuote, qid)
    return f'Approving this invoice also marks quote {q.quote_number} accepted on the invoice date.' if q else None
