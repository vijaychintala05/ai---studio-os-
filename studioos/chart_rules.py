"""One home for the small rules every part of the books shares about accounts.

* ``account_is_postable`` / ``postable_clause``: an account takes new postings only if it is switched on,
  allows posting AND its newest profile row has not made it inactive (plan B1). Nothing outside this file
  may read ``GLAccount.active`` or ``GLAccount.posting_allowed`` to decide that; a test enforces it.
* ``next_profile``: every new ``GLAccountProfile`` row is built from the previous one, so a column that one
  ticket type does not know about is never lost (plan B2, trap T4).
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, object_session

from .db import GLAccount, GLAccountProfile

# Zoho Books account types: key -> (nature, default_gl_kind, human_label, default_group_code)
ACCOUNT_TYPES = {
    'cash': ('asset', 'cash', 'Cash', 'CURRENT_ASSETS'),
    'bank': ('asset', 'bank', 'Bank', 'BANK_ACCOUNTS'),
    'accounts_receivable': ('asset', 'debtor', 'Accounts Receivable', 'SUNDRY_DEBTORS'),
    'other_current_asset': ('asset', 'asset', 'Other Current Asset', 'CURRENT_ASSETS'),
    'stock': ('asset', 'inventory', 'Stock / Inventory', 'CURRENT_ASSETS'),
    'fixed_asset': ('asset', 'asset', 'Fixed Asset', 'FIXED_ASSETS'),
    'input_tax': ('asset', 'input_tax', 'Input Tax (GST)', 'INPUT_TAX'),
    'accounts_payable': ('liability', 'creditor', 'Accounts Payable', 'SUNDRY_CREDITORS'),
    'credit_card': ('liability', 'credit_card', 'Credit Card', 'CURRENT_LIABILITIES'),
    'other_current_liability': ('liability', 'liability', 'Other Current Liability', 'CURRENT_LIABILITIES'),
    'long_term_liability': ('liability', 'liability', 'Long Term Liability', 'LIABILITIES'),
    'output_tax': ('liability', 'output_tax', 'Output Tax (GST)', 'DUTIES_TAXES'),
    'equity': ('equity', 'equity', 'Equity', 'EQUITY'),
    'income': ('income', 'income', 'Income', 'DIRECT_INCOME'),
    'other_income': ('income', 'income', 'Other Income', 'INCOME'),
    'cost_of_goods_sold': ('expense', 'expense', 'Cost of Goods Sold', 'DIRECT_COSTS'),
    'expense': ('expense', 'expense', 'Expense', 'INDIRECT_EXPENSES'),
    'other_expense': ('expense', 'expense', 'Other Expense', 'INDIRECT_EXPENSES'),
    'other_asset': ('asset', 'asset', 'Other Asset', 'ASSETS'),
    'payment_clearing': ('asset', 'asset', 'Payment Clearing', 'CURRENT_ASSETS'),
    'other_liability': ('liability', 'liability', 'Other Liability', 'LIABILITIES'),
    'deferred_tax_asset': ('asset', 'asset', 'Deferred Tax Asset', 'ASSETS'),
    'deferred_tax_liability': ('liability', 'liability', 'Deferred Tax Liability', 'LIABILITIES'),
}

# What each purpose is for. One list: the chart rules, the defaults screen, the chat and the ontology all read it.
# key -> (label, natures allowed, account types allowed, locked). Locked accounts cannot change type, go inactive,
# be merged away or have entries moved out of them; renaming and the display code stay allowed.
ACCOUNT_PURPOSES = {
    'accounts_receivable': ('Accounts Receivable', ('asset',), ('accounts_receivable',), True),
    'accounts_payable': ('Accounts Payable', ('liability',), ('accounts_payable',), True),
    'cash_in_hand': ('Cash in hand', ('asset',), ('cash',), True),
    'opening_balance_adjustments': ('Opening Balance Adjustments', ('equity',), ('equity',), True),
    'retained_earnings': ('Retained Earnings', ('equity',), ('equity',), True),
    'input_cgst': ('Input CGST', ('asset',), ('input_tax',), True),
    'input_sgst': ('Input SGST', ('asset',), ('input_tax',), True),
    'input_igst': ('Input IGST', ('asset',), ('input_tax',), True),
    'output_cgst': ('Output CGST', ('liability',), ('output_tax',), True),
    'output_sgst': ('Output SGST', ('liability',), ('output_tax',), True),
    'output_igst': ('Output IGST', ('liability',), ('output_tax',), True),
    'tds_payable': ('TDS Payable', ('liability',), ('other_current_liability',), True),
    'tds_receivable': ('TDS Receivable', ('asset',), ('other_current_asset',), True),
    'customer_advances': ('Customer Advances', ('liability',), ('other_current_liability',), True),
    'supplier_advances': ('Supplier Advances', ('asset',), ('other_current_asset',), True),
    'inventory': ('Inventory', ('asset',), ('stock',), True),
    'grni': ('Goods Received Not Invoiced', ('liability',), ('other_current_liability',), True),
    'discount': ('Discount', ('expense',), ('expense', 'other_expense'), False),
    'bad_debt': ('Bad Debts', ('expense',), ('expense', 'other_expense'), False),
    'shipping': ('Shipping Charges', ('income',), ('income', 'other_income'), False),
    'undeposited_funds': ('Undeposited Funds', ('asset',), ('other_current_asset',), True),
    'mileage': ('Mileage', ('expense',), ('expense', 'other_expense'), False),
}


def purpose_is_locked(key: str) -> bool:
    return bool(key) and key in ACCOUNT_PURPOSES and ACCOUNT_PURPOSES[key][3]


# Where an account can be in use: every place that blocks "make inactive", a type change or a merge.
# key -> plain-English phrase used in the refusal message. The "where used" reader (plan 5.N) answers each one.
WHERE_USED = {
    'balance': 'it still holds a balance',
    'sub_accounts': 'it has active sub-accounts',
    'default_account': 'it is a default account',
    'expense_category': 'an expense category uses it',
    'recurring_template': 'a recurring template uses it',
    'budget': 'a budget uses it',
    'bank_rule': 'a bank rule uses it',
    'recipe': 'an entry recipe uses it',
    'bank_account': 'it is a registered bank account',
    'open_documents': 'unpaid bills or invoices still use it',
    'pending_ticket': 'a pending approval uses it',
}


def name_key(name: str) -> str:
    """The form of an account name used to compare two names: case, spaces and the odd dash ignored."""
    import re
    return re.sub(r'[\s\-_/]+', ' ', str(name or '')).strip().casefold()


# Every column a profile row carries except its identity and time stamp. next_profile copies all of these.
PROFILE_COPY_FIELDS = ('parent_id', 'is_group', 'nature', 'account_type', 'description', 'is_active',
                       'child_kind', 'aliases', 'party_id', 'standard_key', 'name', 'display_code', 'system_key', 'gl_kind',
                       'masked_identifier', 'posting_allowed')


def latest_profile(db: Session, account_id: int) -> GLAccountProfile | None:
    return db.scalar(select(GLAccountProfile).where(GLAccountProfile.account_id == account_id)
                     .order_by(GLAccountProfile.id.desc()).limit(1))


def account_is_postable(db: Session, account: GLAccount | None) -> bool:
    """True when new money may be posted to this account."""
    if account is None or not account.active:
        return False
    db = db or object_session(account)     # callers without a session at hand pass None
    prof = latest_profile(db, account.id)
    if not posting_allowed(account, prof):
        return False
    if prof is None:
        return True
    return bool(prof.is_active is None or prof.is_active) and not prof.is_group


def posting_allowed(account: GLAccount, prof: GLAccountProfile | None) -> bool:
    """The account row's setting, unless a later profile row changed it (an account opened as a group that is
    no longer one: the account row itself is never edited)."""
    if prof is not None and prof.posting_allowed is not None:
        return bool(prof.posting_allowed)
    return bool(account.posting_allowed)


def bank_mask(db: Session, bank) -> str:
    """A registered bank's masked number: the newest one set on its account, else the one it was opened with."""
    return newer_mask(db, bank.gl_account_id) or bank.masked_identifier or ''


def newer_mask(db: Session, account_id: int) -> str | None:
    """The masked bank number set on the account after it was opened, if one was."""
    prof = latest_profile(db, account_id)
    return prof.masked_identifier if prof is not None and prof.masked_identifier else None


def postable_clause():
    """SQL condition for 'this GLAccount row takes postings', for pickers and lists."""
    newest = (select(func.max(GLAccountProfile.id)).where(GLAccountProfile.account_id == GLAccount.id).correlate(GLAccount)
              .scalar_subquery())
    blocked = select(GLAccountProfile.id).where(
        GLAccountProfile.id == newest,
        (GLAccountProfile.is_active.is_(False)) | (GLAccountProfile.is_group.is_(True)) | (GLAccountProfile.posting_allowed.is_(False)))
    reopened = select(GLAccountProfile.id).where(GLAccountProfile.id == newest, GLAccountProfile.posting_allowed.is_(True))
    return and_(GLAccount.active.is_(True), or_(GLAccount.posting_allowed.is_(True), reopened.exists()), ~blocked.exists())


def next_profile(prev: GLAccountProfile | None, *, account_id: int, ticket_id: int, **changes) -> GLAccountProfile:
    """A new profile row: every column of ``prev`` carried over, then ``changes`` applied."""
    base = {f: getattr(prev, f) for f in PROFILE_COPY_FIELDS} if prev is not None else {}
    if 'aliases' in base:
        base['aliases'] = list(base['aliases'] or [])
    unknown = set(changes) - set(PROFILE_COPY_FIELDS)
    if unknown:
        raise ValueError(f'Unknown profile field(s): {sorted(unknown)}')
    base.update(changes)
    return GLAccountProfile(account_id=account_id, ticket_id=ticket_id, **base)


# The purposes a posting path really reads today, and the ledger kind that path needs. Other purposes are not offered as a
# default until a posting path reads them, so a default can never be set that nothing obeys.
DEFAULT_GL_KINDS = {'accounts_payable': 'payable', 'supplier_advances': 'advance', 'inventory': 'inventory', 'grni': 'grni'}


def _legacy_default(db: Session, entity_id: int, purpose: str) -> int | None:
    """The account the company's approved policy already names (the first version of every default)."""
    from .db import AccountingPolicy, FinanceAdvancePolicy, FinanceInventoryPolicy
    if purpose == 'accounts_payable':
        return db.scalar(select(AccountingPolicy.payable_account_id).where(AccountingPolicy.entity_id == entity_id))
    if purpose == 'supplier_advances':
        return db.scalar(select(FinanceAdvancePolicy.advances_gl_account_id).where(FinanceAdvancePolicy.entity_id == entity_id))
    if purpose == 'inventory':
        return db.scalar(select(FinanceInventoryPolicy.inventory_account_id).where(FinanceInventoryPolicy.entity_id == entity_id))
    if purpose == 'grni':
        return db.scalar(select(FinanceInventoryPolicy.grni_account_id).where(FinanceInventoryPolicy.entity_id == entity_id))
    return None


def default_account(db: Session, entity_id: int, purpose: str) -> int | None:
    """The account a company uses for ``purpose``. The newest approved default wins; else the account the company's approved
    policy already names; else the account that holds the purpose as its system key. A change applies to postings made
    after it was approved only (plan 5.L): nothing already posted is touched."""
    from .db import FinanceDefaultAccount
    if purpose not in ACCOUNT_PURPOSES:
        raise ValueError(f'Unknown purpose: {purpose}')
    row = db.scalar(select(FinanceDefaultAccount).where(FinanceDefaultAccount.entity_id == entity_id, FinanceDefaultAccount.purpose == purpose)
                    .order_by(FinanceDefaultAccount.id.desc()).limit(1))
    if row is not None:
        return row.account_id
    legacy = _legacy_default(db, entity_id, purpose)
    if legacy is not None:
        return legacy
    newest = (select(func.max(GLAccountProfile.id)).where(GLAccountProfile.account_id == GLAccount.id).correlate(GLAccount).scalar_subquery())
    return db.scalar(select(GLAccount.id).join(GLAccountProfile, GLAccountProfile.id == newest)
                     .where(GLAccount.entity_id == entity_id, GLAccountProfile.system_key == purpose).order_by(GLAccount.id).limit(1))
