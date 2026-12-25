"""M3-0: Versioned client quotes / estimates (append-only, never posts to the ledger).
Once a quote version is accepted via an approved `sales_accept_quote` event, no newer
revision can supersede it.
"""
from __future__ import annotations


from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .number_input import gst_amounts, whole_number
from .quantity import line_value, parse_quantity, whole_part
from .project_links import project_client, project_for_company
from .db import (AccountingEntity, SalesQuote, SalesQuoteAcceptance,
                 SalesQuoteLine)

SALES_QUOTE_TYPES = frozenset({'sales_quote', 'sales_accept_quote', 'sales_decline_quote'})
SALES_QUOTE_FIELDS = {
    'sales_quote': {'entity_id', 'client_id', 'project_id', 'quote_number', 'quote_date',
                    'valid_until', 'lines', 'note'},
    'sales_accept_quote': {'quote_id', 'accepted_date', 'note'},
    'sales_decline_quote': {'quote_id', 'declined_date', 'reason'},
}


def _iso(val: str, label: str) -> str:
    from .sales_invoices import iso_day
    return iso_day(val, label)


def declined(db: Session, quote_ids=None) -> dict[int, dict]:
    """{quote id: {declined_date, reason}} for quotes a client said no to. The approved request is the record: it is
    append-only like every request, so nothing else is stored. A newer version of the quote starts open again."""
    from .db import ApprovalTicket, ApprovalTicketItem
    wanted = None if quote_ids is None else set(quote_ids)
    out = {}
    for data in db.scalars(select(ApprovalTicketItem.after_data).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
            ApprovalTicketItem.item_type == 'sales_decline_quote', ApprovalTicketItem.status == 'approved', ApprovalTicket.status == 'committed').order_by(ApprovalTicketItem.id)):
        qid = (data or {}).get('quote_id')
        if qid and (wanted is None or qid in wanted):
            out[qid] = {'declined_date': data.get('declined_date') or '', 'reason': data.get('reason') or ''}
    return out


def line_discount(ln: dict, rate: int, idx: int) -> tuple[int | None, int | None]:
    """A line's discount (basis points) and its rate before the discount, or (None, None) for a line without one.
    The saved rate is the rate after the discount, rounded to the paisa, so the two must agree."""
    raw_disc, raw_list = ln.get('discount_bps'), ln.get('list_rate_paise')
    if raw_disc in (None, '', 0) and raw_list in (None, ''):
        return None, None
    disc = whole_number(raw_disc, f'Line {idx}: discount (basis points)')
    list_rate = whole_number(raw_list, f'Line {idx}: rate before discount (paise)')
    if not 0 < disc < 10000:
        raise ValueError(f'Line {idx}: a discount is more than 0% and less than 100%.')
    if list_rate <= 0 or (list_rate * (10000 - disc) + 5000) // 10000 != rate:
        raise ValueError(f'Line {idx}: the rate after discount does not match the rate and discount. Check the line.')
    return disc, list_rate


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ == 'sales_quote':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        proj_id = d.get('project_id')
        project = project_for_company(db, proj_id, ent_id, actor)
        client = project_client(db, project, d.get('client_id'))
        qno = str(d.get('quote_number') or '').strip()
        if not qno or len(qno) > 80:
            raise ValueError('Quote number is required (up to 80 characters).')
        # Refuse creating a new revision if an earlier version of this quote_number was accepted
        existing_ids = list(db.scalars(select(SalesQuote.id).where(
            SalesQuote.entity_id == ent_id, SalesQuote.quote_number == qno)).all())
        if existing_ids:
            acc = db.scalar(select(SalesQuoteAcceptance.id).where(
                SalesQuoteAcceptance.quote_id.in_(existing_ids)))
            if acc:
                raise ValueError(f'Quote {qno} is already accepted and cannot be revised.')
            # A revision stays with its client and project; the same number for someone else would be filed as a
            # new version of their quote and replace it on the Quotes list.
            first = db.get(SalesQuote, min(existing_ids))
            if first.client_id != client.id:
                raise ValueError(f'Quote number {qno} is already used for another client. Choose a new quote number.')
            if proj_id is not None and first.project_id is not None and first.project_id != proj_id:
                raise ValueError(f'Quote {qno} is for another project. Choose a new quote number for this project.')
            if proj_id is None and first.project_id is not None:   # leaving the project out would quietly drop it
                raise ValueError(f'Quote {qno} is for a project, and a revision stays on that project. Choose the project again.')
        qdate = _iso(d.get('quote_date'), 'Quote date')
        valid_until = _iso(d.get('valid_until'), 'Valid until date')
        if valid_until < qdate:
            raise ValueError('Valid until date cannot be earlier than quote date.')
        raw_lines = d.get('lines') or []
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ValueError('Add at least one line item to the quote.')
        lines = []
        subtotal = 0
        tax_total = 0
        for idx, ln in enumerate(raw_lines, start=1):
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
            base_amt = line_value(milli, rate, disc, list_rate)
            if base_amt <= 0:
                raise ValueError(f'Line {idx}: quantity times rate comes to less than one paisa.')
            tax_amt = sum(gst_amounts(base_amt, bps))   # the same paise the invoice made from this quote will charge
            subtotal += base_amt
            tax_total += tax_amt
            lines.append({
                'description': desc[:250],
                'sac_hsn': str(ln.get('sac_hsn') or '').strip()[:20],
                'quantity': whole_part(milli),
                'quantity_milli': milli,
                'rate_paise': rate,
                'tax_rate_bps': bps,
                'line_total_paise': base_amt + tax_amt,
                'discount_bps': disc,
                'list_rate_paise': list_rate,
            })
        return {
            'entity_id': ent_id,
            'client_id': client.id,
            'project_id': proj_id,
            'quote_number': qno,
            'quote_date': qdate,
            'valid_until': valid_until,
            'lines': lines,
            'subtotal_paise': subtotal,
            'tax_paise': tax_total,
            'total_paise': subtotal + tax_total,
            'note': str(d.get('note') or '').strip()[:400],
        }

    if typ == 'sales_accept_quote':
        qid = int(d.get('quote_id') or 0)
        q = db.get(SalesQuote, qid)
        if not q:
            raise ValueError('Quote not found.')
        # Check neither this version nor any sibling version of same quote_number is already accepted
        sibling_ids = list(db.scalars(select(SalesQuote.id).where(
            SalesQuote.entity_id == q.entity_id, SalesQuote.quote_number == q.quote_number)).all())
        if db.scalar(select(SalesQuoteAcceptance.id).where(SalesQuoteAcceptance.quote_id.in_(sibling_ids))):
            raise ValueError(f'Quote {q.quote_number} is already accepted.')
        # Only the newest version can be accepted: accepting an older one would lock the client to prices and items
        # that were already replaced, and the newer version could then never be accepted or revised.
        latest = int(db.scalar(select(func.max(SalesQuote.version)).where(
            SalesQuote.entity_id == q.entity_id, SalesQuote.quote_number == q.quote_number)) or q.version)
        if q.version < latest:
            raise ValueError(f'Quote {q.quote_number} has a newer version (version {latest}). Accept that version instead.')
        adate = _iso(d.get('accepted_date'), 'Accepted date')
        if adate < q.quote_date:
            raise ValueError(f'Accepted date cannot be earlier than the quote date ({q.quote_date}).')
        from .chart_of_accounts import local_today
        if adate > local_today().isoformat():
            raise ValueError('Accepted date cannot be in the future. Record the acceptance on the day the client accepts.')
        return {'quote_id': q.id, 'accepted_date': adate, 'note': str(d.get('note') or '').strip()[:300]}

    if typ == 'sales_decline_quote':
        q = db.get(SalesQuote, int(d.get('quote_id') or 0))
        if not q:
            raise ValueError('Quote not found.')
        siblings = list(db.execute(select(SalesQuote.id, SalesQuote.version).where(
            SalesQuote.entity_id == q.entity_id, SalesQuote.quote_number == q.quote_number)))
        if db.scalar(select(SalesQuoteAcceptance.id).where(SalesQuoteAcceptance.quote_id.in_([i for i, _ in siblings]))):
            raise ValueError(f'Quote {q.quote_number} is already accepted.')
        if q.version < max(v for _, v in siblings):
            raise ValueError(f'Quote {q.quote_number} has a newer version. Mark that version instead.')
        if q.id in declined(db, [q.id]):
            raise ValueError(f'Quote {q.quote_number} is already marked declined.')
        day = _iso(d.get('declined_date'), 'Declined date')
        from .chart_of_accounts import local_today
        if day < q.quote_date or day > local_today().isoformat():
            raise ValueError(f'The declined date must be from the quote date ({q.quote_date}) to today.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 3:
            raise ValueError('Say in a few words why the client declined.')
        return {'quote_id': q.id, 'declined_date': day, 'reason': reason[:300]}

    raise ValueError(f'Unknown sales quote item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    if typ == 'sales_quote':
        return {'summary': f"Quote {clean['quote_number']} (total ₹{clean['total_paise'] / 100:,.2f}) — does not post to the ledger",
                'lines': []}
    if typ == 'sales_decline_quote':
        q = db.get(SalesQuote, clean['quote_id'])
        return {'summary': f'Quote {q.quote_number} declined by the client on {clean["declined_date"]}. Nothing goes to the books.', 'lines': []}
    return {'summary': f"Accept quote #{clean['quote_id']} on {clean['accepted_date']} — does not post to the ledger", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    from .finance_helpers import finance_submitter

    sub = finance_submitter(db, item)
    clean = validate(db, typ, item.after_data, sub)
    ent_id = clean.get('entity_id')
    if ent_id is None and clean.get('quote_id'):
        q_ref = db.get(SalesQuote, clean['quote_id'])
        ent_id = q_ref.entity_id if q_ref else None
    if ent_id is not None:
        db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == ent_id).with_for_update())
        clean = validate(db, typ, item.after_data, sub)
    if typ == 'sales_quote':
        max_ver = int(db.scalar(select(func.coalesce(func.max(SalesQuote.version), 0)).where(
            SalesQuote.entity_id == clean['entity_id'],
            SalesQuote.quote_number == clean['quote_number'],
        )) or 0)
        from .project_links import adopt_client
        adopt_client(db, clean['project_id'], clean['client_id'], getattr(actor, 'username', actor))
        q = SalesQuote(
            entity_id=clean['entity_id'],
            client_id=clean['client_id'],
            project_id=clean['project_id'],
            quote_number=clean['quote_number'],
            version=max_ver + 1,
            quote_date=clean['quote_date'],
            valid_until=clean['valid_until'],
            subtotal_paise=clean['subtotal_paise'],
            tax_paise=clean['tax_paise'],
            total_paise=clean['total_paise'],
            note=clean['note'],
            ticket_id=item.ticket_id,
        )
        db.add(q)
        db.flush()
        for ln in clean['lines']:
            db.add(SalesQuoteLine(quote_id=q.id, **ln))
        db.flush()
        return {'record_type': 'sales_quote', 'id': q.id, 'version': q.version}

    if typ == 'sales_accept_quote':
        acc = SalesQuoteAcceptance(
            quote_id=clean['quote_id'],
            accepted_date=clean['accepted_date'],
            note=clean['note'],
            ticket_id=item.ticket_id,
        )
        db.add(acc)
        db.flush()
        return {'record_type': 'sales_quote_acceptance', 'id': acc.id}

    if typ == 'sales_decline_quote':
        return {'record_type': 'sales_quote', 'id': clean['quote_id']}      # the approved request itself is the record

    raise ValueError(f'Unknown sales quote item type: {typ}')
