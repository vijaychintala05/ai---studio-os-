"""Bank period reconciliation, deposits and per-bank access (plan 14.5, 14.7, 14.8). All are approved ticket items.

A reconciled period is final until it is undone (only the newest can be): no match, un-match, exclusion or posting dated
inside it may touch that bank's account. Deposits move receipts held in Undeposited Funds into a bank in one journal."""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import (FinanceBankAccess, FinanceBankLineExclusion, FinanceBankPeriodRec, FinanceBankPeriodRecUndo, FinanceBankStatementLine,
                 FinanceDeposit, FinanceDepositPart, GLJournal, GLLine, RegisteredBank, User)

from .fixed_assets import ASSET_FIELDS, ASSET_TYPES
from .report_tags import TAG_FIELDS, TAG_TYPES

PERIOD_TYPES = frozenset({'finance_bank_period_reconcile', 'finance_bank_period_unreconcile', 'finance_deposit', 'finance_bank_access'}) | TAG_TYPES | ASSET_TYPES
PERIOD_FIELDS = {
    'finance_bank_period_reconcile': {'bank_id', 'date_from', 'date_to', 'statement_closing_paise', 'evidence_document_id'},
    'finance_bank_period_unreconcile': {'period_rec_id', 'reason'},
    'finance_deposit': {'bank_id', 'receipt_journal_ids', 'note'},
    'finance_bank_access': {'bank_id', 'user_ids', 'why'},
    **TAG_FIELDS,
    **ASSET_FIELDS,
}


def active_periods(db: Session, bank_id: int) -> list[FinanceBankPeriodRec]:
    undone = select(FinanceBankPeriodRecUndo.id).where(FinanceBankPeriodRecUndo.period_rec_id == FinanceBankPeriodRec.id).exists()
    return list(db.scalars(select(FinanceBankPeriodRec).where(FinanceBankPeriodRec.bank_id == bank_id, ~undone)
                           .order_by(FinanceBankPeriodRec.date_to)))


def check_bank_period_open(db: Session, bank_id: int, day) -> None:
    """Refuses a change dated inside a reconciled period of this bank. ``day`` None means no date to check."""
    if not day:
        return
    iso = day.isoformat() if hasattr(day, 'isoformat') else str(day)
    for p in active_periods(db, bank_id):
        if p.date_from <= iso <= p.date_to:
            raise ValueError(f'This bank is reconciled from {p.date_from} to {p.date_to}. Undo that reconciliation first, or date this later.')


def check_posting_dates(db: Session, account_ids, day) -> None:
    """Called for every posting: a line on a bank's own account may not fall inside a reconciled period."""
    if 'bank_periods_any' not in db.info:
        db.info['bank_periods_any'] = db.scalar(select(FinanceBankPeriodRec.id).limit(1)) is not None
    if not db.info['bank_periods_any']:
        return
    banks = db.scalars(select(RegisteredBank).where(RegisteredBank.gl_account_id.in_(list(account_ids)))).all()
    for b in banks:
        check_bank_period_open(db, b.id, day)


def _book_movement_on_bank(db: Session, bank: RegisteredBank, upto: str) -> int:
    """Net debit movement on the bank's ledger account up to a date (used for the book side of the check)."""
    total = 0
    for side, amt, edate, posted in db.execute(
            select(GLLine.side, GLLine.amount_paise, GLJournal.entry_date, GLJournal.posted_at).join(GLJournal, GLJournal.id == GLLine.journal_id)
            .where(GLLine.account_id == bank.gl_account_id, GLJournal.status == 'posted')):
        day = edate or (posted.date().isoformat() if posted else '')
        if day and day <= upto:
            total += amt if side == 'debit' else -amt
    return total


def _iso(value, label):
    try:
        d = date.fromisoformat(value)
        if d.isoformat() != value:
            raise ValueError
        return d
    except (ValueError, TypeError):
        raise ValueError(f'{label} must be a date as YYYY-MM-DD')


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in TAG_TYPES:
        from . import report_tags
        return report_tags.validate(db, typ, d, actor)
    if typ in ASSET_TYPES:
        from . import fixed_assets
        return fixed_assets.validate(db, typ, d, actor)
    if not isinstance(d, dict) or set(d) - PERIOD_FIELDS[typ]:
        raise ValueError('Unrecognised details for this bank change')
    if typ == 'finance_bank_period_unreconcile':
        rec = db.get(FinanceBankPeriodRec, d.get('period_rec_id')) if type(d.get('period_rec_id')) is int else None
        if rec is None:
            raise ValueError('Reconciled period not found.')
        live = active_periods(db, rec.bank_id)
        if not live or live[-1].id != rec.id:
            raise ValueError('Only the latest reconciled period can be undone.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for undoing the reconciliation.')
        return {'period_rec_id': rec.id, 'reason': reason[:300]}
    bank = db.get(RegisteredBank, d.get('bank_id')) if type(d.get('bank_id')) is int else None
    if bank is None:
        raise ValueError('Choose a registered bank.')
    if typ == 'finance_bank_access':
        ids = d.get('user_ids')
        if not isinstance(ids, list) or len(ids) > 50 or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('Name the people who may see this bank (at most 50).')
        if any(db.get(User, i) is None for i in ids):
            raise ValueError('A named person was not found.')
        return {'bank_id': bank.id, 'user_ids': sorted(ids), 'why': str(d.get('why') or '').strip()[:300]}
    if typ == 'finance_bank_period_reconcile':
        start, end = _iso(d.get('date_from'), 'Start'), _iso(d.get('date_to'), 'End')
        from .chart_of_accounts import local_today
        if end < start or end > local_today():
            raise ValueError('The period must end on or after it starts, and not in the future.')
        closing = d.get('statement_closing_paise')
        if type(closing) is not int:
            raise ValueError("Enter the statement's closing balance in paise.")
        live = active_periods(db, bank.id)
        prev_close = live[-1].statement_closing_paise if live else None
        if live and start.isoformat() != (date.fromisoformat(live[-1].date_to) + timedelta(days=1)).isoformat():
            raise ValueError(f'The next period must start the day after the last reconciled one ({live[-1].date_to}).')
        from .bank_matching import settled_line_ids, excluded_line_ids
        settled, excluded = settled_line_ids(db), excluded_line_ids(db)
        lines = [l for l in db.scalars(select(FinanceBankStatementLine).where(
            FinanceBankStatementLine.bank_id == bank.id, FinanceBankStatementLine.booking_date >= start.isoformat(),
            FinanceBankStatementLine.booking_date <= end.isoformat())) if l.id not in excluded]
        open_lines = [l for l in lines if l.id not in settled]
        if open_lines:
            raise ValueError(f'{len(open_lines)} statement lines in this period are not matched or set aside yet.')
        period_total = sum(l.signed_amount_paise for l in lines)
        opening = prev_close if prev_close is not None else closing - period_total
        cleared = opening + period_total
        if cleared != closing:
            raise ValueError(f'The difference is not zero: lines add up to {period_total} from an opening of {opening}, but the statement closes at {closing}.')
        return {'bank_id': bank.id, 'date_from': start.isoformat(), 'date_to': end.isoformat(), 'statement_closing_paise': closing,
                'cleared_paise': cleared, 'evidence_document_id': d.get('evidence_document_id')}
    # deposit
    from .chart_rules import account_is_postable
    ids = d.get('receipt_journal_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError('Choose 1 to 50 receipts to bank together.')
    undep = undeposited_account(db, bank.entity_id)
    if undep is None:
        raise ValueError('This company has no Undeposited Funds account. Install the latest chart of accounts first.')
    done = set(db.scalars(select(FinanceDepositPart.receipt_journal_id)))
    total = 0
    for jid in ids:
        j = db.get(GLJournal, jid)
        if j is None or j.entity_id != bank.entity_id or j.status != 'posted':
            raise ValueError('A receipt was not found in this company.')
        if jid in done:
            raise ValueError('A receipt has already been banked.')
        amt = db.scalar(select(GLLine.amount_paise).where(GLLine.journal_id == jid, GLLine.account_id == undep.id, GLLine.side == 'debit'))
        if not amt:
            raise ValueError('A chosen receipt was not received into Undeposited Funds.')
        total += amt
    return {'bank_id': bank.id, 'receipt_journal_ids': ids, 'note': str(d.get('note') or '').strip()[:300], 'total_paise': total}


def undeposited_account(db: Session, entity_id: int):
    from .chart_of_accounts import chart_rows
    from .db import GLAccount
    for aid, row in chart_rows(db, entity_id).items():
        if row.get('system_key') == 'undeposited_funds':
            return db.get(GLAccount, aid)
    return None


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in TAG_TYPES:
        from . import report_tags
        return report_tags.preview(db, typ, d, actor)
    if typ in ASSET_TYPES:
        from . import fixed_assets
        return fixed_assets.preview(db, typ, d, actor)
    c = validate(db, typ, d, actor)
    if typ == 'finance_bank_period_reconcile':
        return {'summary': f"Reconcile {c['date_from']} to {c['date_to']} (closing {c['statement_closing_paise']} paise, difference zero)", 'lines': []}
    if typ == 'finance_bank_period_unreconcile':
        return {'summary': f"Undo reconciled period #{c['period_rec_id']} ({c['reason']})", 'lines': []}
    if typ == 'finance_bank_access':
        return {'summary': f"Only {len(c['user_ids'])} named people (and the Admin) may see this bank" if c['user_ids'] else 'Every finance role may see this bank', 'lines': []}
    return {'summary': f"Bank {len(c['receipt_journal_ids'])} receipts together ({c['total_paise']} paise)", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    if typ in TAG_TYPES:
        from . import report_tags
        return report_tags.apply(db, item, actor)
    if typ in ASSET_TYPES:
        from . import fixed_assets
        return fixed_assets.apply(db, item, actor)
    c = validate(db, typ, item.after_data, actor)
    if typ == 'finance_bank_period_unreconcile':
        row = FinanceBankPeriodRecUndo(period_rec_id=c['period_rec_id'], reason=c['reason'], ticket_id=item.ticket_id)
        db.add(row); db.flush()
        return {'record_type': typ, 'id': row.id}
    if typ == 'finance_bank_access':
        row = FinanceBankAccess(bank_id=c['bank_id'], user_ids=c['user_ids'], ticket_id=item.ticket_id)
        db.add(row); db.flush()
        return {'record_type': typ, 'id': row.id}
    if typ == 'finance_bank_period_reconcile':
        db.info.pop('bank_periods_any', None)
        row = FinanceBankPeriodRec(bank_id=c['bank_id'], date_from=c['date_from'], date_to=c['date_to'],
                                   statement_closing_paise=c['statement_closing_paise'], cleared_paise=c['cleared_paise'],
                                   evidence_document_id=c.get('evidence_document_id'), ticket_id=item.ticket_id)
        db.add(row); db.flush()
        return {'record_type': typ, 'id': row.id}
    from .accounting_kernel import _post_lines
    bank = db.get(RegisteredBank, c['bank_id'])
    undep = undeposited_account(db, bank.entity_id)
    from .chart_of_accounts import local_today
    day = local_today().isoformat()
    journal = _post_lines(db, entity_id=bank.entity_id, event_kind='BANK_DEPOSIT', event_key=f'bank-deposit:{item.id}', source_id=item.id,
                          lines=[(bank.gl_account_id, 'debit', c['total_paise'], None), (undep.id, 'credit', c['total_paise'], None)],
                          ticket_id=item.ticket_id, policy_version=1, entry_date=day)
    dep = FinanceDeposit(bank_id=bank.id, journal_id=journal.id, total_paise=c['total_paise'], note=c['note'], ticket_id=item.ticket_id)
    db.add(dep); db.flush()
    for jid in c['receipt_journal_ids']:
        amt = db.scalar(select(GLLine.amount_paise).where(GLLine.journal_id == jid, GLLine.account_id == undep.id, GLLine.side == 'debit'))
        db.add(FinanceDepositPart(deposit_id=dep.id, receipt_journal_id=jid, amount_paise=amt))
    db.flush()
    return {'record_type': typ, 'id': dep.id, 'journal_id': journal.id}


# ---------------------------------------------------------------- who may see a bank

def visible_bank_ids(db: Session, user) -> set[int]:
    """The banks this person may see. No access row for a bank = every finance role; with a row = the people named, plus Admin."""
    all_banks = list(db.scalars(select(RegisteredBank.id)))
    if getattr(user, 'role', None) == 'admin':
        return set(all_banks)
    newest = {}
    for row in db.scalars(select(FinanceBankAccess).order_by(FinanceBankAccess.id)):
        newest[row.bank_id] = row.user_ids or []
    return {b for b in all_banks if b not in newest or not newest[b] or user.id in newest[b]}


def require_bank_visible(db: Session, user, bank_id: int) -> None:
    from fastapi import HTTPException
    if getattr(user, 'role', None) == 'admin':
        return   # Admin always sees every bank; a missing bank is reported by the route itself
    if bank_id not in visible_bank_ids(db, user):
        raise HTTPException(404, 'Bank account not found.')
