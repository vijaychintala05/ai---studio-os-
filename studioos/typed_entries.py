"""Money sentences typed to the assistant ("Invoiced Mr Mehta 10,000", "Bought cement on credit") post real journals,
but they have no invoice or bill record. Reports built from those records read typed entries from here, so GSTR-1 and
the two "who owes" reports agree with the ledger, GSTR-3B and the Balance Sheet."""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .db import (AccountingEntity, ApprovalTicket, FinanceReversal, FinanceTextEntry, GLAccount, GLJournal, GLLine, GLPostingRecipe,
                 Party, Project, User)
from .money_format import account_label

OWED_KINDS = {'client': ('debtor', 'debit'), 'vendor': ('creditor', 'credit')}   # account kind, side that raises it


def _live_entries(entity_id: int, *, date_from: str | None = None, date_to: str | None = None):
    """Typed entries still standing in the books: posted and not reversed."""
    stmt = (select(FinanceTextEntry).join(GLJournal, GLJournal.id == FinanceTextEntry.journal_id)
            .where(FinanceTextEntry.entity_id == entity_id, GLJournal.status == 'posted',
                   ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == GLJournal.id).exists()))
    if date_from:
        stmt = stmt.where(FinanceTextEntry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(FinanceTextEntry.entry_date <= date_to)
    return stmt.order_by(FinanceTextEntry.entry_date, FinanceTextEntry.id)


def typed_number(entry) -> str:
    """The invoice or bill number that was typed, or a name that leads back to the entry."""
    return (entry.reference or '').strip() or f'Typed entry {entry.id}'


def typed_sales(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    """Sales typed as a sentence, with the value and GST their journals carry."""
    from .tax_engine import gst_column, gst_purpose_heads
    entries = db.scalars(_live_entries(entity_id, date_from=date_from, date_to=date_to).join(
        GLPostingRecipe, GLPostingRecipe.id == FinanceTextEntry.recipe_id).where(
        GLPostingRecipe.key == 'client_invoice')).all()
    if not entries:
        return []
    heads = gst_purpose_heads(db, entity_id)
    lines: dict[int, list] = {}
    for journal_id, side, amount, account in db.execute(
            select(GLLine.journal_id, GLLine.side, GLLine.amount_paise, GLAccount)
            .join(GLAccount, GLAccount.id == GLLine.account_id)
            .where(GLLine.journal_id.in_([e.journal_id for e in entries]))):
        lines.setdefault(journal_id, []).append((side, amount, account))
    out = []
    for entry in entries:
        row = {'taxable_paise': 0, 'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0}
        for side, amount, account in lines.get(entry.journal_id, []):
            if side != 'credit':
                continue
            is_tax = account.kind == 'output_tax' or (heads.get(account.id) or ('',))[0] == 'output'
            row[gst_column(heads, account.id, account.code, account.name) if is_tax else 'taxable_paise'] += amount
        out.append({'entry': entry, **row, 'total_paise': sum(row.values())})
    return out


def typed_owed(db: Session, entity_id: int, kind: str, *, as_of: str | None = None) -> dict[int, dict]:
    """What typed entries leave owed by each client or to each supplier: {party id: {'open': [(day, paise)], 'over': paise}}.
    Payments settle the oldest typed bills first. 'over' is what was paid beyond them, which pays for bills made on the form."""
    account_kind, raises = OWED_KINDS[kind]
    entries = _live_entries(entity_id, date_to=as_of).subquery()
    bills: dict[int, list] = {}
    paid: dict[int, int] = {}
    for party_id, day, side, amount in db.execute(
            select(GLLine.party_id, entries.c.entry_date, GLLine.side, GLLine.amount_paise)
            .join(entries, entries.c.journal_id == GLLine.journal_id)
            .join(GLAccount, GLAccount.id == GLLine.account_id)
            .where(GLAccount.kind == account_kind, GLLine.party_id.is_not(None))
            .order_by(entries.c.entry_date, entries.c.id)):
        if side == raises:
            bills.setdefault(party_id, []).append((day, amount))
        else:
            paid[party_id] = paid.get(party_id, 0) + amount
    out = {}
    for party_id in {*bills, *paid}:
        left, still = paid.get(party_id, 0), []
        for day, amount in bills.get(party_id, []):
            used = min(left, amount)
            left -= used
            if amount > used:
                still.append((day, amount - used))
        out[party_id] = {'open': still, 'over': left}
    return out


def add_typed_owed(db: Session, entity_id: int, kind: str, by_party: dict, today, new_record, *, as_of: str | None = None) -> int:
    """Add typed amounts to an ageing report's records, one per party, in place. A typed bill has no due date, so it is
    due on its own day. Typed payments beyond the typed bills come off the party's most overdue amounts.
    Returns what was paid beyond everything that party is owed: with it the report comes to the same sum as the books."""
    from .ageing import AGEING_KEYS, ageing_bucket, days_overdue, due_day
    ahead = 0
    for party_id, typed in typed_owed(db, entity_id, kind, as_of=as_of).items():
        rec = by_party.get(party_id)
        if rec is None:
            if not typed['open']:
                ahead += typed['over']
                continue
            rec = by_party[party_id] = new_record(party_id)
        for day, amount in typed['open']:
            rec[ageing_bucket(days_overdue(today, due_day(None, day)))] += amount
            rec['total_paise'] += amount
        over = typed['over']
        for key in reversed(AGEING_KEYS):
            used = min(over, rec[key])
            rec[key] -= used
            rec['total_paise'] -= used
            over -= used
        ahead += over
        if rec['total_paise'] <= 0:
            by_party.pop(party_id)
    return ahead


def typed_project_totals(db: Session, project_id: int, entity_id: int | None) -> dict:
    """What typed sales and purchases on credit add to one project: billed and settled, for clients and for suppliers."""
    out = {'invoiced_paise': 0, 'collected_paise': 0, 'bills_paise': 0, 'bills_paid_paise': 0}
    if entity_id is None:
        return out
    entries = _live_entries(entity_id).subquery()
    named = {('debtor', 'debit'): 'invoiced_paise', ('debtor', 'credit'): 'collected_paise',
             ('creditor', 'credit'): 'bills_paise', ('creditor', 'debit'): 'bills_paid_paise'}
    for kind, side, amount in db.execute(
            select(GLAccount.kind, GLLine.side, func.sum(GLLine.amount_paise)).join(entries, entries.c.journal_id == GLLine.journal_id)
            .join(GLAccount, GLAccount.id == GLLine.account_id)
            .where(GLLine.project_id == project_id, GLAccount.kind.in_(('debtor', 'creditor'))).group_by(GLAccount.kind, GLLine.side)):
        out[named[kind, side]] += int(amount)
    return out


def _spent():
    """Money spent at once: an expense, or a purchase paid by bank or cash. A purchase on credit is a bill, not an expense."""
    how = FinanceTextEntry.slots['settlement'].as_string()
    return or_(GLPostingRecipe.key == 'expense', and_(GLPostingRecipe.key == 'purchase', how.in_(('bank', 'cash'))))


def typed_expense_rows(db: Session, *, entity_id=None, project_id=None, allowed=None, date_from=None, date_to=None, words='',
                       include_reversed=False, limit=200, only=None) -> list[dict]:
    """Expenses typed as a sentence, in the shape of the Expenses page's own rows. The id is the entry's number below zero, so it
    can never be taken for a form expense; such an entry is corrected by undoing it, not by the expense form."""
    from .bank_matching import matched_journal_ids
    from .expense_list import in_parts, pick
    stmt = (select(FinanceTextEntry).join(GLJournal, GLJournal.id == FinanceTextEntry.journal_id)
            .join(GLPostingRecipe, GLPostingRecipe.id == FinanceTextEntry.recipe_id).where(GLJournal.status == 'posted', _spent()))
    for column, value in ((FinanceTextEntry.entity_id, entity_id), (FinanceTextEntry.project_id, project_id), (FinanceTextEntry.id, only)):
        if value is not None:
            stmt = stmt.where(column == value)
    if allowed is not None:
        stmt = stmt.where(FinanceTextEntry.project_id.in_(allowed))
    if date_from:
        stmt = stmt.where(FinanceTextEntry.entry_date >= date_from)
    if date_to:
        stmt = stmt.where(FinanceTextEntry.entry_date <= date_to)
    if words:
        stmt = stmt.where(FinanceTextEntry.narration.ilike('%' + words.replace('%', '').replace('_', '') + '%'))
    if not include_reversed:
        stmt = stmt.where(~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == GLJournal.id).exists())
    entries = list(db.scalars(stmt.order_by(FinanceTextEntry.entry_date.desc(), FinanceTextEntry.id.desc()).limit(limit)))
    if not entries:
        return []
    lines: dict[int, list] = {}
    gone = set()
    for part in in_parts(e.journal_id for e in entries):
        gone.update(db.scalars(select(FinanceReversal.original_journal_id).where(FinanceReversal.original_journal_id.in_(part))))
        for journal_id, side, amount, account in db.execute(
                select(GLLine.journal_id, GLLine.side, GLLine.amount_paise, GLAccount).join(GLAccount, GLAccount.id == GLLine.account_id)
                .where(GLLine.journal_id.in_(part)).order_by(GLLine.id)):
            lines.setdefault(journal_id, []).append((side, amount, account))
    companies, parties = pick(db, AccountingEntity, [e.entity_id for e in entries]), pick(db, Party, [e.party_id for e in entries])
    projects, tickets = pick(db, Project, [e.project_id for e in entries]), pick(db, ApprovalTicket, [e.ticket_id for e in entries])
    people = pick(db, User, [t.submitter_id for t in tickets.values()])
    matched = matched_journal_ids(db)
    out = []
    for e in entries:
        mine = lines.get(e.journal_id, [])
        spent = next((a for side, _, a in mine if side == 'debit' and a.kind != 'input_tax'), None)
        paid = next((a for side, _, a in mine if side == 'credit'), None)
        reversed_entry = e.journal_id in gone
        person = people.get(tickets[e.ticket_id].submitter_id) if e.ticket_id in tickets else None
        out.append({
            'id': -e.id, 'typed': True, 'text_entry_id': e.id, 'entity_id': e.entity_id, 'date': e.entry_date, 'note': e.narration,
            'company': companies[e.entity_id].name if e.entity_id in companies else '',
            'vendor': parties[e.party_id].name if e.party_id in parties else '', 'vendor_id': e.party_id, 'no_vendor_name': '',
            'category': '', 'project': projects[e.project_id].name if e.project_id in projects else '', 'project_id': e.project_id,
            'paid_through': account_label(paid) if paid else '', 'paid_through_id': paid.id if paid else None, 'staff_claim': False,
            'amount_paise': e.total_paise, 'tax_paise': sum(n for side, n, a in mine if side == 'debit' and a.kind == 'input_tax'),
            'reference_number': e.reference or '', 'billing': '', 'expense_account': spent.name if spent else '',
            'expense_account_id': spent.id if spent else None, 'customer': '', 'customer_id': None, 'billable_flag': False,
            'tax_bps': None, 'tax_lines': 0, 'submitted_by_id': person.id if person else None,
            'submitted_by': (person.display_name or person.username) if person else '', 'has_receipt': False,
            'reversed': reversed_entry, 'matched': e.journal_id in matched, 'can_reverse': False,
            'can_undo': not reversed_entry and e.journal_id not in matched,
            'blocked_reason': 'Already reversed.' if reversed_entry else 'Matched to the bank statement. Undo the match first.'
            if e.journal_id in matched else 'It was typed as a sentence. To correct it, undo it here and enter it again.'})
    return out


def typed_expense_detail(db: Session, entry_id: int, allowed=None) -> dict | None:
    """One typed expense opened on the Expenses page: its journal entry and what happened to it."""
    from .expense_list import _step, pick
    entry = db.get(FinanceTextEntry, entry_id)
    rows = typed_expense_rows(db, allowed=allowed, include_reversed=True, limit=1, only=entry_id) if entry else []
    if not rows:
        return None
    from .money_words import rupees_in_words
    from .pdf_branding import load_brand
    row, brand = rows[0], load_brand(db)
    reversal = db.scalar(select(FinanceReversal).where(FinanceReversal.original_journal_id == entry.journal_id))
    journals = [entry.journal_id] + ([reversal.reversal_journal_id] if reversal else [])
    entries = db.execute(select(GLLine, GLAccount.name, GLAccount.kind).join(GLAccount, GLAccount.id == GLLine.account_id)
                         .where(GLLine.journal_id.in_(journals)).order_by(GLLine.journal_id, GLLine.id)).all()
    ticket = db.get(ApprovalTicket, entry.ticket_id)
    who = pick(db, User, [ticket.submitter_id if ticket else None])
    name = next((u.display_name or u.username for u in who.values()), '')
    history = [_step('Typed as a sentence and approved', name, entry.created_at, entry.ticket_id)]
    if reversal:
        history.append(_step(f'Reversed: {reversal.reason}', '', reversal.created_at, reversal.ticket_id))
    net = [(line, account) for line, account, kind in entries if line.journal_id == entry.journal_id and line.side == 'debit' and kind != 'input_tax']
    return {
        'voucher': {'company': brand['display_name'] or row['company'], 'address': brand['address'], 'contact': brand['contact'],
                    'logo': brand['logo_png_base64'], 'gstin': '', 'supplier_gstin': '', 'amount_words': rupees_in_words(entry.total_paise)},
        'expense': row,
        'lines': [{'account': account, 'description': '', 'net_paise': line.amount_paise, 'tax_bps': 0, 'tax_paise': row['tax_paise']}
                  for line, account in net],
        'journal': [{'journal_id': line.journal_id, 'account': account, 'side': line.side, 'amount_paise': line.amount_paise}
                    for line, account, _ in entries],
        'receipts': [], 'documents': [], 'history': history}
