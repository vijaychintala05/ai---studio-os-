"""Which project each rupee of a supplier bill belongs to. Read-only; whole paise.

A ledger entry holds one line per account, so a bill that puts two projects on the same account posts one line with no
project, and a bill's payment never names a project. The bill's own lines always keep the project, so the projects are
worked out from them here. Entries already saved read correctly too, and no posted entry is ever changed.
Every report that reads costs or cash by project must use this module, never `GLLine.project_id` alone.
"""
from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from sqlalchemy import Integer, cast, func, null, select, union_all
from sqlalchemy.orm import aliased

from .db import (
    FinanceDirectBill, FinanceDirectBillLine, FinanceDirectBillPayment, FinanceEntryMove, FinanceReversal, GLAccount,
    GLJournal, GLLine,
)

BATCH = 900   # ids in one query


def share(total: int, weights: dict) -> dict:
    """Split paise in proportion to the weights. The parts always add up to the total."""
    whole = sum(weights.values())
    out, before = {}, 0
    if whole <= 0:
        return out
    for key in sorted(weights, key=lambda k: (k is None, k or 0)):
        after = before + weights[key]
        out[key] = total * after // whole - total * before // whole
        before = after
    return out


def _batches(ids):
    ids = sorted(ids)
    return (ids[i:i + BATCH] for i in range(0, len(ids), BATCH))


def bill_weights(db, bill_ids) -> dict[int, dict]:
    """{bill: {project or None: paise of its lines}}."""
    out: dict[int, dict] = defaultdict(dict)
    line = FinanceDirectBillLine
    for part in _batches(set(bill_ids)):
        for bill, project, paise in db.execute(select(line.bill_id, line.project_id, func.sum(line.amount_paise))
                                               .where(line.bill_id.in_(part)).group_by(line.bill_id, line.project_id)):
            out[bill][project] = int(paise)
    return out


class SplitCost(NamedTuple):
    line: GLLine
    journal: GLJournal
    account: GLAccount
    parts: dict          # {project or None: paise}, adding up to the line

    def net(self, project_id):
        """Debit is a cost, credit gives it back (a reversed bill)."""
        paise = self.parts.get(project_id, 0)
        return paise if self.line.side == 'debit' else -paise

    @property
    def day(self):
        return self.journal.entry_date or self.journal.posted_at.date().isoformat()


def split_costs(db, *conditions, project_id=None) -> list[SplitCost]:
    """Posted bill lines (and their reversals) that carry no project although the bill names one for that account.
    `conditions` narrow GLLine, GLJournal or GLAccount; with `project_id`, only lines that project shares in."""
    item, bill = aliased(FinanceDirectBillLine), FinanceDirectBill
    # Every entry that carries a bill's cost, in one read: the bill, its reversal, and an entry that moved one of its
    # lines to another account later (chart_moves), which has the parts of the account the line came from.
    origin = union_all(
        select(bill.journal_id.label('journal_id'), bill.id.label('bill_id'), cast(null(), Integer).label('account_id'))
        .where(bill.journal_id.is_not(None)),
        select(FinanceReversal.reversal_journal_id, bill.id, cast(null(), Integer))
        .join(bill, bill.journal_id == FinanceReversal.original_journal_id),
        select(FinanceEntryMove.correcting_journal_id, bill.id, FinanceEntryMove.from_account_id)
        .join(GLLine, GLLine.id == FinanceEntryMove.original_line_id).join(bill, bill.journal_id == GLLine.journal_id),
    ).subquery()
    billed_to = func.coalesce(origin.c.account_id, GLLine.account_id)
    named = select(item.id).where(
        item.bill_id == origin.c.bill_id, item.account_id == billed_to,
        item.project_id == project_id if project_id is not None else item.project_id.is_not(None)).exists()
    rows = db.execute(select(GLLine, GLJournal, GLAccount, origin.c.bill_id, billed_to)
                      .join(GLJournal, GLJournal.id == GLLine.journal_id).join(GLAccount, GLAccount.id == GLLine.account_id)
                      .join(origin, origin.c.journal_id == GLLine.journal_id)
                      .where(GLJournal.status == 'posted', GLLine.project_id.is_(None), named, *conditions)
                      .order_by(GLLine.id)).all()
    parts: dict = defaultdict(dict)
    for batch in _batches({row[3] for row in rows}):
        for bill_id, account, project, paise in db.execute(
                select(item.bill_id, item.account_id, item.project_id, func.sum(item.amount_paise))
                .where(item.bill_id.in_(batch)).group_by(item.bill_id, item.account_id, item.project_id)):
            parts[(bill_id, account)][project] = int(paise)
    return [SplitCost(line, journal, account, share(line.amount_paise, parts[(bill_id, source)]))
            for line, journal, account, bill_id, source in rows]


def payment_cash(db, project_id, *conditions) -> list[tuple[GLLine, GLJournal, GLAccount, int]]:
    """Bank and cash lines of supplier bill payments (and their reversals), with this project's share of each."""
    pay, item, undo = FinanceDirectBillPayment, FinanceDirectBillLine, aliased(FinanceReversal)
    base = (select(GLLine, GLJournal, GLAccount, pay.bill_id)
            .join(GLJournal, GLJournal.id == GLLine.journal_id).join(GLAccount, GLAccount.id == GLLine.account_id))
    rows = []
    for query in (base.join(pay, pay.journal_id == GLJournal.id),
                  base.join(undo, undo.reversal_journal_id == GLJournal.id).join(pay, pay.journal_id == undo.original_journal_id)):
        rows += db.execute(query.where(
            GLJournal.status == 'posted', GLLine.project_id.is_(None), GLAccount.kind.in_(('bank', 'cash')),
            pay.bill_id.in_(select(item.bill_id).where(item.project_id == project_id)), *conditions).order_by(GLLine.id)).all()
    weights = bill_weights(db, {row[3] for row in rows})
    return [(line, journal, account, share(line.amount_paise, weights[bill]).get(project_id, 0))
            for line, journal, account, bill in rows]


def project_bills(db, project_id) -> dict:
    """This project's share of its posted supplier bills: billed, paid by bank or cash, and still owed."""
    from .direct_bills import direct_bills_outstanding

    undone = select(FinanceReversal.original_journal_id)
    item, pay = FinanceDirectBillLine, FinanceDirectBillPayment
    bills = dict(db.execute(
        select(FinanceDirectBill.id, FinanceDirectBill.amount_paise)
        .join(GLJournal, GLJournal.id == FinanceDirectBill.journal_id)
        .where(GLJournal.status == 'posted', GLJournal.id.not_in(undone),
               FinanceDirectBill.id.in_(select(item.bill_id).where(item.project_id == project_id)))).all())
    weights, owed = bill_weights(db, bills), direct_bills_outstanding(db, bills)
    paid = 0
    for part in _batches(bills):
        for bill, paise in db.execute(select(pay.bill_id, pay.amount_paise).join(GLJournal, GLJournal.id == pay.journal_id)
                                      .where(pay.bill_id.in_(part), GLJournal.status == 'posted', GLJournal.id.not_in(undone))):
            paid += share(paise, weights[bill]).get(project_id, 0)
    mine = lambda totals: sum(share(paise, weights[bill]).get(project_id, 0) for bill, paise in totals.items())
    return {'billed_paise': mine(bills), 'paid_paise': paid, 'owed_paise': mine(owed)}
