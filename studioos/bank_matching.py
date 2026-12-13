"""Bank matching version 2 (plan 14.1): many statement lines to many books entries, with adjustments, in one approved item.

One reader, ``bank_match_state``, merges the old one-to-one table and the new match tables; every place that asks "is this
line or journal matched" goes through ``matched_line_ids`` / ``matched_journal_ids``. The old table is never changed.
Nothing here posts by itself: an adjustment journal is posted only when the ticket item is approved."""
from __future__ import annotations

from sqlalchemy import select, union_all
from sqlalchemy.orm import Session

from .chart_rules import account_is_postable
from .db import (FinanceBankLineExclusion, FinanceBankLineRestore, FinanceBankMatch, FinanceBankMatchPart, FinanceBankReconciliation, FinanceBankStatementLine,
                 FinanceBankUnmatch, FinanceBankUnreconcile, GLAccount, RegisteredBank)

from .bank_periods import PERIOD_FIELDS, PERIOD_TYPES

BANK_MATCH_TYPES = frozenset({'finance_bank_match', 'finance_bank_unmatch', 'finance_bank_line_exclude', 'finance_bank_line_restore'}) | PERIOD_TYPES
BANK_MATCH_FIELDS = {
    'finance_bank_match': {'bank_id', 'statement_line_ids', 'journal_ids', 'adjustments', 'note'},
    'finance_bank_unmatch': {'match_id', 'reason'},
    'finance_bank_line_exclude': {'bank_id', 'statement_line_ids', 'reason'},
    'finance_bank_line_restore': {'exclusion_ids', 'reason'},
    **PERIOD_FIELDS,
}
MAX_LINES = 50
MAX_JOURNALS = 50
MAX_ADJUSTMENTS = 5


def _old_matched(db: Session):
    undone = select(FinanceBankUnreconcile.id).where(FinanceBankUnreconcile.reconciliation_id == FinanceBankReconciliation.id).exists()
    return select(FinanceBankReconciliation.statement_line_id, FinanceBankReconciliation.journal_id).where(~undone)


def _new_matched(db: Session):
    undone = select(FinanceBankUnmatch.id).where(FinanceBankUnmatch.match_id == FinanceBankMatchPart.match_id).exists()
    return select(FinanceBankMatchPart.statement_line_id, FinanceBankMatchPart.journal_id, FinanceBankMatchPart.match_id).where(~undone)


def excluded_line_ids(db: Session) -> set[int]:
    """Statement lines set aside (wrong, duplicate or not ours) and not restored. They leave the feed and the reconciliation."""
    restored = select(FinanceBankLineRestore.id).where(FinanceBankLineRestore.exclusion_id == FinanceBankLineExclusion.id).exists()
    return set(db.scalars(select(FinanceBankLineExclusion.statement_line_id).where(~restored)))


def settled_line_ids(db: Session) -> set[int]:
    """Lines nobody needs to act on: matched or excluded."""
    return matched_line_ids(db) | excluded_line_ids(db)


def _matched_ids(db: Session, old_col, new_col) -> set[int]:
    """One query over both kinds of match, so a screen that asks pays for one round trip, not two."""
    old_undone = select(FinanceBankUnreconcile.id).where(FinanceBankUnreconcile.reconciliation_id == FinanceBankReconciliation.id).exists()
    new_undone = select(FinanceBankUnmatch.id).where(FinanceBankUnmatch.match_id == FinanceBankMatchPart.match_id).exists()
    both = union_all(select(old_col).where(~old_undone), select(new_col).where(~new_undone))
    return {i for i in db.scalars(both) if i is not None}


def matched_line_ids(db: Session) -> set[int]:
    """Every statement line that is matched now, by the old or the new kind of match."""
    return _matched_ids(db, FinanceBankReconciliation.statement_line_id, FinanceBankMatchPart.statement_line_id)


def matched_journal_ids(db: Session) -> set[int]:
    return _matched_ids(db, FinanceBankReconciliation.journal_id, FinanceBankMatchPart.journal_id)


def bank_match_state(db: Session, bank_id: int) -> dict:
    """{'lines': {line_id: {'kind': 'one_to_one'|'many', 'match_id': id, 'journal_id': ...}}, 'journals': {journal_id: line_id|match}}."""
    lines, journals = {}, {}
    line_ids = set(db.scalars(select(FinanceBankStatementLine.id).where(FinanceBankStatementLine.bank_id == bank_id)))
    for lid, jid in db.execute(_old_matched(db)):
        if lid in line_ids:
            lines[lid] = {'kind': 'one_to_one', 'journal_id': jid}
            journals[jid] = {'kind': 'one_to_one', 'line_id': lid}
    for lid, jid, mid in db.execute(_new_matched(db)):
        if lid is not None and lid in line_ids:
            lines[lid] = {'kind': 'many', 'match_id': mid}
        if jid is not None and db.scalar(select(FinanceBankMatch.id).where(FinanceBankMatch.id == mid, FinanceBankMatch.bank_id == bank_id)):
            journals[jid] = {'kind': 'many', 'match_id': mid}
    return {'lines': lines, 'journals': journals}


def _int_list(value, label, low, high):
    if not isinstance(value, list) or not low <= len(value) <= high or any(type(x) is not int for x in value) or len(set(value)) != len(value):
        raise ValueError(f'{label}: give {low} to {high} different ids')
    return value


def _clean_adjustments(db: Session, bank: RegisteredBank, raw) -> list[dict]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ADJUSTMENTS:
        raise ValueError(f'Use at most {MAX_ADJUSTMENTS} adjustment lines')
    out, accounts = [], set()
    for a in raw:
        if not isinstance(a, dict) or set(a) - {'account_id', 'side', 'amount_paise', 'project_id'} or not {'account_id', 'side', 'amount_paise'} <= set(a):
            raise ValueError('Each adjustment needs an account, a side and an amount')
        acc = db.get(GLAccount, a['account_id']) if type(a['account_id']) is int else None
        if acc is None or acc.entity_id != bank.entity_id or not account_is_postable(db, acc):
            raise ValueError('An adjustment account is inactive, a group, or belongs to another company')
        if acc.id == bank.gl_account_id or acc.id in accounts:
            raise ValueError('An adjustment cannot use the bank account itself or repeat an account')
        if a['side'] not in ('debit', 'credit') or type(a['amount_paise']) is not int or not 0 < a['amount_paise'] <= 9_000_000_000_000_000:
            raise ValueError('An adjustment needs a side and a positive amount in paise')
        accounts.add(acc.id)
        out.append({'account_id': acc.id, 'side': a['side'], 'amount_paise': a['amount_paise'], 'project_id': a.get('project_id')})
    if len({x['side'] for x in out}) > 1:
        raise ValueError('Adjustments must all go on the same side: charges on the debit side, interest and refunds on the credit side')
    return out


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = _validate(db, typ, d, actor)
    bank_id = clean.get('bank_id') if isinstance(clean, dict) else None
    if actor is not None and type(bank_id) is int:
        from .bank_periods import visible_bank_ids
        if bank_id not in visible_bank_ids(db, actor):
            raise ValueError('Choose a registered bank.')
    return clean


def _validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in PERIOD_TYPES:
        from . import bank_periods
        return bank_periods.validate(db, typ, d, actor)
    from .accounting_kernel import _bank_movement, _check_dated_posting
    if not isinstance(d, dict) or set(d) - BANK_MATCH_FIELDS[typ]:
        raise ValueError('Unrecognised details for this bank match')
    if typ == 'finance_bank_line_exclude':
        bank = db.get(RegisteredBank, d.get('bank_id')) if type(d.get('bank_id')) is int else None
        if bank is None:
            raise ValueError('Choose a registered bank.')
        ids = _int_list(d.get('statement_line_ids'), 'Statement lines', 1, 200)
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for setting these lines aside.')
        lines = [db.get(FinanceBankStatementLine, i) for i in ids]
        if any(l is None or l.bank_id != bank.id for l in lines):
            raise ValueError('Every statement line must belong to this bank.')
        if any(i in settled_line_ids(db) for i in ids):
            raise ValueError('A line is already matched or set aside.')
        _check_reconciled_period(db, bank.id, [l.booking_date for l in lines])
        return {'bank_id': bank.id, 'statement_line_ids': ids, 'reason': reason[:300]}
    if typ == 'finance_bank_line_restore':
        ids = _int_list(d.get('exclusion_ids'), 'Exclusions', 1, 200)
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for putting these lines back.')
        rows = [db.get(FinanceBankLineExclusion, i) for i in ids]
        if any(r is None for r in rows):
            raise ValueError('An exclusion was not found.')
        if any(db.scalar(select(FinanceBankLineRestore.id).where(FinanceBankLineRestore.exclusion_id == r.id)) for r in rows):
            raise ValueError('A line was already put back.')
        return {'exclusion_ids': ids, 'reason': reason[:300]}
    if typ == 'finance_bank_unmatch':
        match = db.get(FinanceBankMatch, d.get('match_id')) if type(d.get('match_id')) is int else None
        if match is None:
            raise ValueError('Bank match not found.')
        if db.scalar(select(FinanceBankUnmatch.id).where(FinanceBankUnmatch.match_id == match.id)):
            raise ValueError('This bank match has already been undone.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for undoing the match.')
        days = [db.get(FinanceBankStatementLine, p).booking_date for p in db.scalars(
            select(FinanceBankMatchPart.statement_line_id).where(FinanceBankMatchPart.match_id == match.id, FinanceBankMatchPart.statement_line_id.is_not(None)))]
        _check_reconciled_period(db, match.bank_id, days)
        return {'match_id': match.id, 'reason': reason[:300]}
    bank = db.get(RegisteredBank, d.get('bank_id')) if type(d.get('bank_id')) is int else None
    if bank is None:
        raise ValueError('Choose a registered bank.')
    line_ids = _int_list(d.get('statement_line_ids'), 'Statement lines', 1, MAX_LINES)
    journal_ids = _int_list(d.get('journal_ids') or [], 'Entries', 0, MAX_JOURNALS)
    adjustments = _clean_adjustments(db, bank, d.get('adjustments'))
    if not journal_ids and not adjustments:
        raise ValueError('Choose at least one entry or one adjustment to match the lines to.')
    lines = [db.get(FinanceBankStatementLine, i) for i in line_ids]
    if any(l is None or l.bank_id != bank.id for l in lines):
        raise ValueError('Every statement line must belong to this bank.')
    taken_lines, taken_journals = settled_line_ids(db), matched_journal_ids(db)
    if any(i in taken_lines for i in line_ids):
        raise ValueError('A statement line is already matched.')
    if any(i in taken_journals for i in journal_ids):
        raise ValueError('An entry is already matched to a statement line.')
    statement_total = sum(l.signed_amount_paise for l in lines)
    books_total = sum(_bank_movement(db, bank.id, j) for j in journal_ids)
    adj_effect = -sum(a['amount_paise'] for a in adjustments if a['side'] == 'debit') + sum(a['amount_paise'] for a in adjustments if a['side'] == 'credit')
    if statement_total != books_total + adj_effect:
        raise ValueError(f'The amounts do not agree to the paisa: statement lines {statement_total}, entries {books_total}, adjustments {adj_effect}.')
    last_day = max(l.booking_date for l in lines)
    _check_reconciled_period(db, bank.id, [l.booking_date for l in lines])
    if adjustments:
        from datetime import date
        _check_dated_posting(db, bank.entity_id, 'bank', date.fromisoformat(last_day), 'Adjustment date')
    return {'bank_id': bank.id, 'statement_line_ids': line_ids, 'journal_ids': journal_ids, 'adjustments': adjustments,
            'note': str(d.get('note') or '').strip()[:300]}


def _check_reconciled_period(db: Session, bank_id: int, days: list[str]) -> None:
    """Hook for plan 14.5: a reconciled period refuses changes. Installed by bank_periods when that step lands."""
    from .bank_periods import check_bank_period_open
    for day in days or [None]:
        check_bank_period_open(db, bank_id, day)


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in PERIOD_TYPES:
        from . import bank_periods
        return bank_periods.preview(db, typ, d, actor)
    clean = validate(db, typ, d, actor)
    if typ == 'finance_bank_line_exclude':
        return {'summary': f"Set aside {len(clean['statement_line_ids'])} bank lines ({clean['reason']})", 'lines': []}
    if typ == 'finance_bank_line_restore':
        return {'summary': f"Put back {len(clean['exclusion_ids'])} bank lines ({clean['reason']})", 'lines': []}
    if typ == 'finance_bank_unmatch':
        return {'summary': f"Undo bank match #{clean['match_id']} ({clean['reason']})", 'lines': []}
    adj = clean['adjustments']
    return {'summary': f"Match {len(clean['statement_line_ids'])} statement lines to {len(clean['journal_ids'])} entries"
                       + (f" with {len(adj)} adjustment lines" if adj else ''),
            'lines': [{'account_id': a['account_id'], 'side': a['side'], 'amount_paise': a['amount_paise']} for a in adj]}


def apply(db: Session, item, actor) -> dict:
    from .accounting_kernel import _post_lines
    typ = item.item_type
    if typ in PERIOD_TYPES:
        from . import bank_periods
        return bank_periods.apply(db, item, actor)
    clean = validate(db, typ, item.after_data, actor)
    if typ == 'finance_bank_line_exclude':
        for lid in clean['statement_line_ids']:
            db.add(FinanceBankLineExclusion(bank_id=clean['bank_id'], statement_line_id=lid, reason=clean['reason'], ticket_id=item.ticket_id))
        db.flush()
        return {'record_type': 'finance_bank_line_exclude', 'id': clean['statement_line_ids'][0]}
    if typ == 'finance_bank_line_restore':
        for eid in clean['exclusion_ids']:
            db.add(FinanceBankLineRestore(exclusion_id=eid, reason=clean['reason'], ticket_id=item.ticket_id))
        db.flush()
        return {'record_type': 'finance_bank_line_restore', 'id': clean['exclusion_ids'][0]}
    if typ == 'finance_bank_unmatch':
        row = FinanceBankUnmatch(match_id=clean['match_id'], reason=clean['reason'], ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        return {'record_type': 'finance_bank_unmatch', 'id': row.id}
    bank = db.get(RegisteredBank, clean['bank_id'])
    adj = clean['adjustments']
    journal = None
    if adj:
        side = adj[0]['side']
        total = sum(a['amount_paise'] for a in adj)
        last_day = max(db.get(FinanceBankStatementLine, i).booking_date for i in clean['statement_line_ids'])
        lines = [(a['account_id'], a['side'], a['amount_paise'], a.get('project_id')) for a in adj]
        lines.append((bank.gl_account_id, 'credit' if side == 'debit' else 'debit', total, None))
        journal = _post_lines(db, entity_id=bank.entity_id, event_kind='BANK_MATCH_ADJUSTMENT', event_key=f'bank-match:{item.id}',
                              source_id=item.id, lines=lines, ticket_id=item.ticket_id, policy_version=1, entry_date=last_day)
    match = FinanceBankMatch(bank_id=bank.id, ticket_id=item.ticket_id, note=clean['note'],
                             adjustment_journal_id=journal.id if journal else None)
    db.add(match)
    db.flush()
    for lid in clean['statement_line_ids']:
        db.add(FinanceBankMatchPart(match_id=match.id, statement_line_id=lid, journal_id=None,
                                    amount_paise=db.get(FinanceBankStatementLine, lid).signed_amount_paise))
    for jid in clean['journal_ids']:
        from .accounting_kernel import _bank_movement
        db.add(FinanceBankMatchPart(match_id=match.id, statement_line_id=None, journal_id=jid, amount_paise=_bank_movement(db, bank.id, jid)))
    if journal is not None:
        db.add(FinanceBankMatchPart(match_id=match.id, statement_line_id=None, journal_id=journal.id,
                                    amount_paise=sum(a['amount_paise'] if a['side'] == 'credit' else -a['amount_paise'] for a in adj)))
    db.flush()
    return {'record_type': 'finance_bank_match', 'id': match.id}


def active_matches(db: Session, bank_id: int) -> list[dict]:
    """Every standing many-to-many match of a bank: its lines, its entries (adjustment journal included) and the day each side exists."""
    from .db import GLJournal
    out = []
    undone = select(FinanceBankUnmatch.id).where(FinanceBankUnmatch.match_id == FinanceBankMatch.id).exists()
    for m in db.scalars(select(FinanceBankMatch).where(FinanceBankMatch.bank_id == bank_id, ~undone).order_by(FinanceBankMatch.id)):
        parts = list(db.scalars(select(FinanceBankMatchPart).where(FinanceBankMatchPart.match_id == m.id)))
        line_ids = [p.statement_line_id for p in parts if p.statement_line_id is not None]
        journal_ids = [p.journal_id for p in parts if p.journal_id is not None]
        days = [db.get(FinanceBankStatementLine, i).booking_date for i in line_ids]
        for jid in journal_ids:
            j = db.get(GLJournal, jid)
            days.append(j.entry_date or (j.posted_at.date().isoformat() if j.posted_at else ''))
        out.append({'match_id': m.id, 'line_ids': line_ids, 'journal_ids': journal_ids, 'last_day': max([d for d in days if d] or [''])})
    return out
