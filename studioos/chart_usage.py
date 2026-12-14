"""Where an account is in use: the one reader that answers "can I make this inactive / change its type / merge it?".

Every blocker is one entry of ``chart_rules.WHERE_USED``. The chart screen, the account page, the chat and the
validators all call ``where_used`` so they can never disagree (plan 5.N). Reads only; nothing here writes.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .chart_rules import WHERE_USED
from .db import (ApprovalTicketItem, FinanceAccountBudget, FinanceAccountBudgetClear, FinanceBankRule, FinanceBankRuleStop,
                 FinanceDefaultAccount, FinanceExpenseCategory, FinanceRecurringEntry, FinanceRecurringEntryStop, GLAccount, GLLine,
                 GLPostingRecipe, RegisteredBank)

from .chart_of_accounts import PENDING_ITEM_STATES as PENDING_STATES   # the one list of undecided item states


def _walk(value, found: set):
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(v, int) and not isinstance(v, bool) and str(k).endswith('account_id'):
                found.add(v)
            _walk(v, found)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _walk(v, found)


def _recipe_codes(value, found: set):
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ('code', 'default') and isinstance(v, str):
                found.add(v)
            _recipe_codes(v, found)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _recipe_codes(v, found)


def _item(key: str, count: int) -> dict:
    return {'key': key, 'count': int(count), 'text': WHERE_USED[key]}


def where_used(db: Session, entity_id: int, account_id: int, rows: dict | None = None) -> list[dict]:
    """The reasons this account is in use, each ``{'key','count','text'}``. Empty means nothing holds it."""
    from .chart_of_accounts import chart_rows, _posted_balance
    rows = rows if rows is not None else chart_rows(db, entity_id)
    row = rows.get(account_id)
    if row is None:
        return []
    out: list[dict] = []
    if _posted_balance(db, account_id):
        out.append(_item('balance', 1))
    kids = sum(1 for r in rows.values() if r['parent'] == account_id and r['active'])
    if kids:
        out.append(_item('sub_accounts', kids))
    # default accounts: the newest row for each purpose decides
    newest = {}
    for d in db.scalars(select(FinanceDefaultAccount).where(FinanceDefaultAccount.entity_id == entity_id).order_by(FinanceDefaultAccount.id)):
        newest[d.purpose] = d.account_id
    n = sum(1 for a in newest.values() if a == account_id)
    if n:
        out.append(_item('default_account', n))
    n = db.scalar(select(func.count()).select_from(FinanceExpenseCategory).where(
        FinanceExpenseCategory.entity_id == entity_id, FinanceExpenseCategory.expense_account_id == account_id,
        FinanceExpenseCategory.retired.is_(False))) or 0
    if n:
        out.append(_item('expense_category', n))
    stopped = set(db.scalars(select(FinanceRecurringEntryStop.recurring_entry_id)))
    n = 0
    for r in db.scalars(select(FinanceRecurringEntry).where(FinanceRecurringEntry.entity_id == entity_id, FinanceRecurringEntry.active.is_(True))):
        if r.id in stopped:
            continue
        found: set = set()
        _walk(r.payload_json or {}, found)
        n += account_id in found
    if n:
        out.append(_item('recurring_template', n))
    # a budget counts while its newest event for the month is a budget, not a removal
    clears = {}
    for c in db.scalars(select(FinanceAccountBudgetClear).where(FinanceAccountBudgetClear.entity_id == entity_id, FinanceAccountBudgetClear.account_id == account_id)):
        clears[c.year_month] = max(clears.get(c.year_month, c.created_at), c.created_at)
    latest = {}
    for b in db.scalars(select(FinanceAccountBudget).where(FinanceAccountBudget.entity_id == entity_id, FinanceAccountBudget.account_id == account_id).order_by(FinanceAccountBudget.id)):
        latest[b.year_month] = b
    n = sum(1 for ym, b in latest.items() if not (ym in clears and clears[ym] >= b.created_at))
    if n:
        out.append(_item('budget', n))
    stopped_rules = set(db.scalars(select(FinanceBankRuleStop.rule_id)))
    n = sum(1 for r in db.scalars(select(FinanceBankRule).where(FinanceBankRule.entity_id == entity_id,
            FinanceBankRule.suggested_account_id == account_id, FinanceBankRule.active.is_(True))) if r.id not in stopped_rules)
    if n:
        out.append(_item('bank_rule', n))
    codes: set = set()
    newest_recipe = {}
    for rec in db.scalars(select(GLPostingRecipe).where(GLPostingRecipe.entity_id == entity_id).order_by(GLPostingRecipe.version)):
        newest_recipe[rec.key] = rec
    for rec in newest_recipe.values():
        _recipe_codes(rec.definition, codes)
    if row['code'] in codes:
        out.append(_item('recipe', 1))
    n = db.scalar(select(func.count()).select_from(RegisteredBank).where(RegisteredBank.entity_id == entity_id, RegisteredBank.gl_account_id == account_id)) or 0
    if n:
        out.append(_item('bank_account', n))
    n = 0
    for it in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.status.in_(PENDING_STATES),
                                                          ApprovalTicketItem.item_type.like('finance_%'))):
        found = set()
        _walk(it.after_data or {}, found)
        data = it.after_data or {}
        if data.get('entity_id') == entity_id and (account_id in found or data.get('parent_id') == account_id):
            n += 1
    if n:
        out.append(_item('pending_ticket', n))
    return out


def blockers_text(reasons: list[dict], keys: tuple[str, ...] | None = None) -> str:
    """Plain-English list for a refusal message. ``keys`` limits it to the reasons that matter for this change."""
    picked = [r for r in reasons if keys is None or r['key'] in keys]
    return '; '.join(f'{r["text"]}' + (f' ({r["count"]})' if r['count'] > 1 else '') for r in picked)
