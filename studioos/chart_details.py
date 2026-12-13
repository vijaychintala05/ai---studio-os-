"""The account page's one reader: profile, balances, sub-accounts, where used, history, files and watch state.
The screen, the chat and the chart export all call ``account_details`` so they cannot disagree (plan 5.N)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .chart_of_accounts import chart_rows, chart_report
from .chart_rules import ACCOUNT_PURPOSES
from .chart_usage import where_used
from .db import (ApprovalTicket, FinanceAccountWatch, FinanceDefaultAccount, GLAccountProfile, User)
from .finance_assurance import general_ledger_page
from .finance_attachments import list_attachments

MAX_WATCH = 10

# Every column that points at gl_accounts.id, and what it means for "where used". 'blocks' columns decide whether an account may
# go inactive (chart_usage.where_used); 'history' columns keep a record of what happened and never block. A test reads
# Base.metadata and fails if a new column pointing at gl_accounts.id is not listed here (trap T9).
GL_ACCOUNT_REFERENCES = {
    'accounting_policies.expense_account_id': ('history', 'control account of the company; protected on its own'),
    'accounting_policies.payable_account_id': ('history', 'control account of the company; protected on its own'),
    'finance_account_budget_clears.account_id': ('blocks', 'budget'),
    'finance_account_budgets.account_id': ('blocks', 'budget'),
    'finance_advance_policies.advances_gl_account_id': ('history', 'advance policy; shown under purposes'),
    'finance_default_accounts.account_id': ('blocks', 'default_account'),
    'finance_expense_categories.expense_account_id': ('blocks', 'expense_category'),
    'finance_inventory_policies.inventory_account_id': ('history', 'inventory policy; shown under purposes'),
    'finance_inventory_policies.grni_account_id': ('history', 'inventory policy; shown under purposes'),
    'finance_petty_cash_accounts.account_id': ('history', 'a petty cash account is a cash account with a balance'),
    'finance_staff_accounts.account_id': ('history', 'a staff account is a ledger account with a balance'),
    'finance_supplier_cash_advances.paid_through_id': ('history', 'what was paid through; the entry is posted'),
    'finance_supplier_refunds.received_into_account_id': ('history', 'what was received into; the entry is posted'),
    'finance_transfers.from_account_id': ('history', 'a posted transfer'),
    'finance_transfers.to_account_id': ('history', 'a posted transfer'),
    'gl_account_profiles.account_id': ('history', 'the account\'s own history'),
    'gl_account_profiles.parent_id': ('blocks', 'sub_accounts'),
    'gl_lines.account_id': ('blocks', 'balance'),
    'registered_banks.gl_account_id': ('blocks', 'bank_account'),
    'sales_advances.deposit_account_id': ('history', 'a posted advance'),
    'sales_advances.advance_account_id': ('history', 'a posted advance'),
    'sales_client_refunds.paid_from_account_id': ('history', 'a posted refund'),
    'finance_bank_rules.suggested_account_id': ('blocks', 'bank_rule'),
    'finance_entry_moves.from_account_id': ('history', 'a moved entry'),
    'finance_entry_moves.to_account_id': ('history', 'a moved entry'),
    'finance_expenses.paid_through_id': ('history', 'a posted expense'),
    'finance_expenses.expense_account_id': ('history', 'a posted expense'),
    'finance_fixed_assets.asset_account_id': ('history', 'a fixed asset'),
    'finance_fixed_assets.expense_account_id': ('history', 'a fixed asset'),
    'finance_fixed_assets.accum_account_id': ('history', 'a fixed asset'),
    'sales_invoices.ar_account_id': ('history', 'a posted invoice'),
    'finance_direct_bill_lines.account_id': ('history', 'a posted bill'),
    'finance_direct_bill_payments.paid_through_id': ('history', 'a posted payment'),
    'finance_expense_lines.account_id': ('history', 'a posted expense line'),
    'finance_staff_reimbursements.paid_through_id': ('history', 'a posted reimbursement'),
    'finance_supplier_cash_payments.paid_through_id': ('history', 'a posted payment'),
    'finance_vendor_credits.ap_account_id': ('history', 'a posted vendor credit'),
    'finance_vendor_credits.expense_account_id': ('history', 'a posted vendor credit'),
    'finance_vendor_credits.tax_account_id': ('history', 'a posted vendor credit'),
    'finance_vendor_credits.sgst_account_id': ('history', 'a posted vendor credit'),
    'sales_credit_notes.ar_account_id': ('history', 'a posted credit note'),
    'sales_credit_notes.income_account_id': ('history', 'a posted credit note'),
    'sales_credit_notes.tax_account_id': ('history', 'a posted credit note'),
    'sales_credit_notes.sgst_account_id': ('history', 'a posted credit note'),
    'sales_invoice_lines.income_account_id': ('history', 'a posted invoice line'),
    'sales_invoice_write_offs.expense_account_id': ('history', 'a posted write-off'),
    'sales_receipts.deposit_account_id': ('history', 'a posted receipt'),
    'sales_receipts.tds_account_id': ('history', 'a posted receipt'),
    'finance_account_watches.account_id': ('history', 'a person\'s own watch list'),
}


def _purposes_of(db: Session, entity_id: int, account_id: int, row: dict) -> list[str]:
    out = [row['system_key']] if row.get('system_key') else []
    newest = {}
    for d in db.scalars(select(FinanceDefaultAccount).where(FinanceDefaultAccount.entity_id == entity_id).order_by(FinanceDefaultAccount.id)):
        newest[d.purpose] = d.account_id
    out += [p for p, a in newest.items() if a == account_id and p not in out]
    return [ACCOUNT_PURPOSES[p][0] for p in out if p in ACCOUNT_PURPOSES]


def history(db: Session, account_id: int) -> list[dict]:
    out = []
    for p in db.scalars(select(GLAccountProfile).where(GLAccountProfile.account_id == account_id).order_by(GLAccountProfile.id.desc()).limit(100)):
        t = db.get(ApprovalTicket, p.ticket_id)
        by = db.get(User, t.submitter_id) if t is not None else None
        out.append({'profile_id': p.id, 'ticket_id': p.ticket_id, 'when': p.created_at.isoformat() if p.created_at else None,
                    'by': getattr(by, 'display_name', '') or getattr(by, 'username', '') if by else '', 'name': p.name, 'display_code': p.display_code,
                    'account_type': p.account_type, 'active': bool(p.is_active), 'parent_id': p.parent_id,
                    'description': p.description, 'aliases': list(p.aliases or [])})
    return out


def account_details(db: Session, entity_id: int, account_id: int, start_date: str | None = None, end_date: str | None = None,
                    offset: int = 0, limit: int = 100, user=None, amounts: bool = True) -> dict:
    """Everything the account page shows. ``amounts`` False leaves out balances and entries (a person outside AMOUNT_ROLES)."""
    rows = chart_rows(db, entity_id)
    row = rows.get(account_id)
    if row is None:
        raise ValueError('Account not found in this company')
    parent = rows.get(row['parent']) if row['parent'] else None
    crumbs, seen, cur = [], set(), parent
    while cur is not None and cur['id'] not in seen:
        crumbs.insert(0, {'id': cur['id'], 'name': cur['name'], 'code': cur['display_code'] or cur['code']})
        seen.add(cur['id'])
        cur = rows.get(cur['parent']) if cur['parent'] else None
    out = {
        'entity_id': entity_id, 'account': {k: row[k] for k in ('id', 'code', 'display_code', 'name', 'own_name', 'kind', 'nature', 'account_type',
                                                              'description', 'aliases', 'active', 'postable', 'is_group', 'system_key', 'locked')},
        'breadcrumb': crumbs, 'purposes': _purposes_of(db, entity_id, account_id, row),
        'where_used': where_used(db, entity_id, account_id, rows),
        'history': history(db, account_id),
        'files': list_attachments(db, 'gl_account', account_id),
        'watching': bool(user is not None and db.scalar(select(FinanceAccountWatch.id).where(
            FinanceAccountWatch.user_id == user.id, FinanceAccountWatch.account_id == account_id))),
    }
    kids = [r for r in rows.values() if r['parent'] == account_id]
    if not amounts:
        out['sub_accounts'] = [{'id': k['id'], 'name': k['name'], 'code': k['display_code'] or k['code'], 'active': k['active']} for k in kids]
        out['amounts_hidden'] = True
        return out
    report = {a['id']: a for a in chart_report(db, entity_id)['accounts']}
    out['sub_accounts'] = [{'id': k['id'], 'name': k['name'], 'code': k['display_code'] or k['code'], 'active': k['active'],
                            'balance_paise': report[k['id']]['balance_paise'], 'side': report[k['id']]['side']} for k in kids]
    out['rolled_up'] = {k: report[account_id][k] for k in ('debit_paise', 'credit_paise', 'balance_paise', 'side')}
    out['ledger'] = general_ledger_page(db, entity_id, account_id, start_date, end_date, offset, limit)
    return out


def watch(db: Session, user, entity_id: int, account_id: int, on: bool) -> dict:
    rows = chart_rows(db, entity_id)
    if account_id not in rows:
        raise ValueError('Account not found in this company')
    have = db.scalar(select(FinanceAccountWatch).where(FinanceAccountWatch.user_id == user.id, FinanceAccountWatch.account_id == account_id))
    if on and have is None:
        if (db.scalar(select(func.count()).select_from(FinanceAccountWatch).where(FinanceAccountWatch.user_id == user.id)) or 0) >= MAX_WATCH:
            raise ValueError(f'You can keep an eye on up to {MAX_WATCH} accounts. Remove one first.')
        db.add(FinanceAccountWatch(user_id=user.id, entity_id=entity_id, account_id=account_id))
    elif not on and have is not None:
        db.delete(have)
    db.flush()
    return {'account_id': account_id, 'watching': on}


def watchlist(db: Session, user, amounts: bool = True) -> list[dict]:
    out = []
    for w in db.scalars(select(FinanceAccountWatch).where(FinanceAccountWatch.user_id == user.id).order_by(FinanceAccountWatch.id)):
        rows = chart_rows(db, w.entity_id)
        r = rows.get(w.account_id)
        if r is None:
            continue
        item = {'entity_id': w.entity_id, 'account_id': w.account_id, 'name': r['name'], 'code': r['display_code'] or r['code'], 'active': r['active']}
        if amounts:
            rep = next((a for a in chart_report(db, w.entity_id)['accounts'] if a['id'] == w.account_id), None)
            item.update({'balance_paise': rep['balance_paise'], 'side': rep['side']} if rep else {})
        out.append(item)
    return out
