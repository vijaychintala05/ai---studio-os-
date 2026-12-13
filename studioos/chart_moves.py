"""Move entries between accounts and merge two accounts (plan 5.G and 5.H).

Posted history is never edited. A move posts a *correcting journal* for each chosen line (credit the old account, debit the new
one, or the opposite for a credit line, with the same amount, project, contact and supplier) and records it in
``finance_entry_moves``. A line can be moved only once; to put it back, move the correcting line the other way.

One correcting journal per line (not per original journal) because the ledger refuses an account on both sides of one journal.
Control accounts (bank, cash, receivable, payable, stock, tax, advances, locked accounts) are refused, because their sub-ledgers
(bills, invoices, bank lines) would stop agreeing with them.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .chart_rules import account_is_postable
from .db import FinanceEntryMove, FinanceReversal, GLAccount, GLJournal, GLLine, add_audit

MAX_MOVE_LINES = 500
CONTROL_TYPES = ('bank', 'cash', 'accounts_receivable', 'accounts_payable', 'stock', 'input_tax', 'output_tax', 'credit_card', 'payment_clearing')
CONTROL_KINDS = ('bank', 'cash', 'creditor', 'debtor', 'inventory', 'grni', 'advance', 'input_tax', 'output_tax', 'credit_card', 'payable')
DATE_RULES = ('original', 'today')


def is_control(row: dict) -> bool:
    return bool(row['locked'] or row['account_type'] in CONTROL_TYPES or row['kind'] in CONTROL_KINDS)


def _check_accounts(rows: dict, src_id, dst_id, merging: bool = False):
    src = rows.get(src_id) if type(src_id) is int else None
    dst = rows.get(dst_id) if type(dst_id) is int else None
    if src is None or dst is None:
        raise ValueError('Choose two accounts of this company')
    if src['id'] == dst['id']:
        raise ValueError('Choose two different accounts')
    if src['is_group'] or dst['is_group']:
        raise ValueError('Entries are moved between accounts, not groups')
    for row, role in ((src, 'from'), (dst, 'to')):
        if is_control(row):
            raise ValueError(f'"{row["name"]}" is a control account (bank, cash, receivable, payable, stock, tax or a system account); '
                             'its entries cannot be moved or merged, because the bills, invoices or bank lines behind it would stop agreeing.')
    if src['nature'] != dst['nature']:
        raise ValueError(f'"{src["name"]}" and "{dst["name"]}" are different kinds of account ({src["nature"]} and {dst["nature"]})')
    return src, dst


def _day_of(journal) -> date:
    from .finance_assurance import _entry_day
    return _entry_day(journal)


def _chosen_lines(db: Session, entity_id: int, src: dict, line_ids: list, include_reversed: bool, actor=None):
    if not isinstance(line_ids, list) or not line_ids or len(line_ids) > MAX_MOVE_LINES or len(set(line_ids)) != len(line_ids) \
            or any(type(i) is not int for i in line_ids):
        raise ValueError(f'Choose between 1 and {MAX_MOVE_LINES} entries to move')
    rows = db.execute(select(GLLine, GLJournal).join(GLJournal, GLJournal.id == GLLine.journal_id).where(GLLine.id.in_(line_ids))).all()
    if len(rows) != len(line_ids):
        raise ValueError('One of the chosen entries does not exist')
    already = set(db.scalars(select(FinanceEntryMove.original_line_id).where(FinanceEntryMove.original_line_id.in_(line_ids))))
    reversed_journals = set(db.scalars(select(FinanceReversal.original_journal_id).where(
        FinanceReversal.original_journal_id.in_({j.id for _, j in rows}))))
    allowed = None
    if actor is not None and hasattr(actor, 'role'):
        from .access import visible_project_ids
        allowed = visible_project_ids(db, actor)
    out = []
    for line, journal in sorted(rows, key=lambda r: r[0].id):
        if journal.entity_id != entity_id or line.account_id != src['id'] or journal.status != 'posted':
            raise ValueError('Every chosen entry must be a posted entry of the "from" account in this company')
        if line.id in already:
            raise ValueError('One of the chosen entries has already been moved. Move its correcting entry instead if you want it back.')
        if journal.id in reversed_journals and not include_reversed:
            raise ValueError('One of the chosen entries belongs to a journal that was reversed; there is nothing to correct there.')
        if allowed is not None and (line.project_id is None or line.project_id not in allowed):
            raise ValueError('One of the chosen entries belongs to a project you cannot see')
        out.append((line, journal))
    return out


def validate_move(db: Session, d: dict, actor=None, merging: bool = False) -> dict:
    from .chart_of_accounts import _check_open_day, chart_rows, local_today, _entity
    _entity(db, d['entity_id'])
    rows = chart_rows(db, d['entity_id'])
    src_id = d.get('from_account_id')
    dst_id = d.get('into_account_id') if merging else d.get('to_account_id')
    src, dst = _check_accounts(rows, src_id, dst_id, merging)
    if not account_is_postable(db, db.get(GLAccount, dst['id'])):
        raise ValueError(f'"{dst["name"]}" is inactive or a group, so entries cannot be moved into it')
    if merging:
        from .chart_usage import where_used, blockers_text
        blocked = [r for r in where_used(db, d['entity_id'], src['id'], rows) if r['key'] not in ('balance', 'pending_ticket')]
        if blocked:
            raise ValueError(f'"{src["name"]}" cannot be merged yet: {blockers_text(blocked)}.')
    if d.get('date_rule', 'original') not in DATE_RULES:
        raise ValueError('The date rule is "original" or "today"')
    reason = d.get('reason')
    if not isinstance(reason, str) or not 10 <= len(reason.strip()) <= 400:
        raise ValueError('Give a reason of 10 to 400 characters')
    if merging:
        line_ids = list(db.scalars(select(GLLine.id).join(GLJournal, GLJournal.id == GLLine.journal_id).where(
            GLLine.account_id == src['id'], GLJournal.status == 'posted').order_by(GLLine.id)))
        moved = set(db.scalars(select(FinanceEntryMove.original_line_id).where(FinanceEntryMove.original_line_id.in_(line_ids)))) if line_ids else set()
        line_ids = [i for i in line_ids if i not in moved]
        if len(line_ids) > MAX_MOVE_LINES:
            raise ValueError(f'"{src["name"]}" has {len(line_ids)} entries. A merge moves at most {MAX_MOVE_LINES}; move them in batches first.')
    else:
        line_ids = d.get('line_ids')
    lines = _chosen_lines(db, d['entity_id'], src, line_ids, include_reversed=merging, actor=actor) if line_ids else []
    today = local_today()
    for line, journal in lines:
        day = today if d.get('date_rule', 'original') == 'today' else _day_of(journal)
        _check_open_day(db, d['entity_id'], day, 'The entry date')
    return {'src': src, 'dst': dst, 'lines': lines, 'reason': reason.strip()}


def apply_move(db: Session, item, actor: str, merging: bool = False) -> dict:
    from .accounting_kernel import _post_lines
    from .chart_of_accounts import local_today
    d = item.after_data
    plan = validate_move(db, d, None, merging)
    src, dst, lines = plan['src'], plan['dst'], plan['lines']
    today = local_today().isoformat()
    journals = []
    for line, journal in lines:
        day = today if d.get('date_rule', 'original') == 'today' else _day_of(journal).isoformat()
        back = 'credit' if line.side == 'debit' else 'debit'
        new = _post_lines(db, entity_id=d['entity_id'], event_kind='ENTRY_MOVED', event_key=f'move:{line.id}', source_id=line.id,
                          ticket_id=item.ticket_id, policy_version=1, entry_date=day, supplier_id=line.supplier_id, party_id=line.party_id,
                          lines=[(src['id'], back, line.amount_paise, line.project_id), (dst['id'], line.side, line.amount_paise, line.project_id)])
        db.add(FinanceEntryMove(entity_id=d['entity_id'], original_line_id=line.id, from_account_id=src['id'], to_account_id=dst['id'],
                                correcting_journal_id=new.id, reason=plan['reason'][:300], ticket_id=item.ticket_id))
        db.flush()
        journals.append(new.id)
    add_audit(db, 'finance_merge_accounts' if merging else 'finance_move_entries', 'gl_account', src['id'],
              f'Ticket #{item.ticket_id}: {len(lines)} entries moved from "{src["name"]}" to "{dst["name"]}": {plan["reason"][:200]}', actor=actor)
    return {'type': 'entry_moves', 'id': journals[0] if journals else None, 'item_id': item.id, 'journal_id': journals[0] if journals else None,
            'moved': len(journals), 'journal_ids': journals}


def apply_merge(db: Session, item, actor: str) -> dict:
    """Move every entry of the old account into the other one, then make the old account inactive and keep its name as an
    other name of the account that remains, so words typed in the old name still find the right account."""
    from .chart_of_accounts import next_profile_for_update
    out = apply_move(db, item, actor, merging=True)
    d = item.after_data
    from .chart_of_accounts import chart_rows
    rows = chart_rows(db, d['entity_id'])
    old, keep = rows[d['from_account_id']], rows[d['into_account_id']]
    db.add(next_profile_for_update(db, old['id'], item.ticket_id, is_active=False))
    names = {n.casefold() for n in keep['aliases']} | {keep['name'].casefold()}
    if old['name'].casefold() not in names:
        db.add(next_profile_for_update(db, keep['id'], item.ticket_id, aliases=[*keep['aliases'], old['name']]))
    db.flush()
    return out
