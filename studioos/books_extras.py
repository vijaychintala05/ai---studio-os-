"""v87: Five Books features that Zoho Books has and StudioOS lacked, each written only by an approved ticket:

- switch off a bank matching rule (finance_stop_bank_rule);
- stop a recurring template (finance_stop_recurring_entry);
- refund a client out of an unused retainer or a credit note not tied to an invoice (sales_client_refund), and undo it;
- record money a supplier paid back out of an unused advance or supplier credit (finance_supplier_refund), and undo it;
- apply a client credit note not tied to an invoice to one of that client's invoices later (sales_apply_credit_note),
  and undo that.

v88 adds two more:

- write off what a client still owes on an invoice as a bad debt (sales_write_off), and undo it;
- remove a monthly account budget (finance_clear_account_budget).

v127 adds one: cancel a purchase order, or close one that was partly billed or received (finance_close_po).

Undoing a supplier credit applied to a bill reuses finance_reverse_direct_bill_allocation (direct_bills.py), which
now also undoes a credit applied without a journal by writing a FinanceAllocationUndo row.

Nothing here edits or deletes a row: switching off and undoing are new rows, and a refund is undone by a reversing
journal, the same way every other money record is.
"""
from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from .chart_rules import account_is_postable
from .db import (AccountingEntity, FinanceAccountBudget, FinanceAccountBudgetClear, FinanceAllocationUndo, FinanceBankRule, FinanceBankRuleStop, FinancePurchaseOrder,
                 FinanceDirectBillAllocation, FinanceRecurringEntry, FinanceRecurringEntryStop, FinanceReversal,
                 FinanceSupplierAdvance, FinanceSupplierCashAdvance, FinanceSupplierRefund, FinanceVendorCredit,
                 GLAccount, GLJournal, GLLine, SalesAdvance, SalesClientRefund, SalesCreditNote,
                 SalesCreditNoteAllocation, SalesInvoice, SalesInvoiceWriteOff, add_audit)
from .number_input import whole_number

BOOKS_EXTRA_TYPES = frozenset({
    'finance_stop_bank_rule', 'finance_stop_recurring_entry', 'finance_close_po',
    'sales_client_refund', 'sales_reverse_client_refund',
    'finance_supplier_refund', 'finance_reverse_supplier_refund',
    'sales_apply_credit_note', 'sales_reverse_credit_note_allocation',
    'sales_write_off', 'sales_reverse_write_off', 'finance_clear_account_budget',
})
BOOKS_EXTRA_FIELDS = {
    'finance_stop_bank_rule': {'rule_id', 'reason'},
    'finance_stop_recurring_entry': {'recurring_entry_id', 'reason'},
    'finance_close_po': {'po_id', 'reason'},
    'sales_client_refund': {'source_kind', 'source_id', 'paid_from_account_id', 'amount_paise', 'refund_date',
                            'reference', 'idempotency_key'},
    'sales_reverse_client_refund': {'refund_id', 'reason'},
    'finance_supplier_refund': {'source_kind', 'source_id', 'received_into_account_id', 'amount_paise',
                                'refund_date', 'reference', 'idempotency_key'},
    'finance_reverse_supplier_refund': {'refund_id', 'reason'},
    'sales_apply_credit_note': {'credit_note_id', 'invoice_id', 'amount_paise', 'allocation_date', 'idempotency_key'},
    'sales_reverse_credit_note_allocation': {'allocation_id', 'reason'},
    'sales_write_off': {'invoice_id', 'expense_account_id', 'amount_paise', 'write_off_date', 'reason',
                        'idempotency_key'},
    'sales_reverse_write_off': {'write_off_id', 'reason'},
    'finance_clear_account_budget': {'entity_id', 'account_id', 'year_month', 'reason'},
}

CLIENT_REFUND_EVENT = 'SALES_CLIENT_REFUND_POSTED'
SUPPLIER_REFUND_EVENT = 'SUPPLIER_REFUND_POSTED'
WRITE_OFF_EVENT = 'SALES_BAD_DEBT_WRITTEN_OFF'


# ---------------------------------------------------------------------------------------------------------------
# Filters every screen and posting check shares, so they all agree on what is still live.

def unreversed(journal_col):
    return ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == journal_col).exists()


def _undone(kind: str, id_col):
    return select(FinanceAllocationUndo.id).where(FinanceAllocationUndo.allocation_kind == kind,
                                                  FinanceAllocationUndo.allocation_id == id_col).exists()


def live_direct_bill_allocation():
    """An advance or supplier credit applied to a direct bill that still counts: one with a journal that was not
    reversed, or one without a journal (a supplier credit) that was not undone."""
    a = FinanceDirectBillAllocation
    return or_(and_(a.journal_id.is_not(None), unreversed(a.journal_id)),
               and_(a.journal_id.is_(None), ~_undone('direct_bill', a.id)))


def live_credit_note_allocation():
    """A client credit note applied to an invoice that was not undone."""
    return ~_undone('credit_note', SalesCreditNoteAllocation.id)


def bank_rule_stopped():
    return select(FinanceBankRuleStop.id).where(FinanceBankRuleStop.rule_id == FinanceBankRule.id).exists()


def recurring_entry_stopped():
    return select(FinanceRecurringEntryStop.id).where(
        FinanceRecurringEntryStop.recurring_entry_id == FinanceRecurringEntry.id).exists()


def recurring_entry_running(db: Session, entry: FinanceRecurringEntry | None) -> bool:
    return bool(entry and entry.active and not db.scalar(select(FinanceRecurringEntryStop.id).where(
        FinanceRecurringEntryStop.recurring_entry_id == entry.id)))


def credit_allocation_undone(db: Session, kind: str, allocation_id: int) -> bool:
    """True when a journal-less allocation ('direct_bill' supplier credit or 'credit_note') has been undone."""
    return bool(db.scalar(select(FinanceAllocationUndo.id).where(
        FinanceAllocationUndo.allocation_kind == kind, FinanceAllocationUndo.allocation_id == allocation_id)))


def client_refunded(db: Session, source_kind: str, source_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(SalesClientRefund.amount_paise), 0)).where(
        SalesClientRefund.source_kind == source_kind, SalesClientRefund.source_id == source_id,
        SalesClientRefund.journal_id.is_not(None), unreversed(SalesClientRefund.journal_id))) or 0)


def supplier_refunded(db: Session, source_kind: str, source_id: int, *, as_of: str | None = None) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(FinanceSupplierRefund.amount_paise), 0)).where(
        FinanceSupplierRefund.source_kind == source_kind, FinanceSupplierRefund.source_id == source_id,
        FinanceSupplierRefund.journal_id.is_not(None), unreversed(FinanceSupplierRefund.journal_id),
        *([FinanceSupplierRefund.refund_date <= as_of] if as_of else []))) or 0)


def live_write_off():
    """A bad-debt write-off that still counts: posted and not undone."""
    return and_(SalesInvoiceWriteOff.journal_id.is_not(None), unreversed(SalesInvoiceWriteOff.journal_id))


def budget_cleared(db: Session, entity_id: int, account_id: int, year_month: str) -> bool:
    """True when the latest event for this company, account and month is a removal, not a budget."""
    last_budget = db.scalar(select(func.max(FinanceAccountBudget.id)).where(
        FinanceAccountBudget.entity_id == entity_id, FinanceAccountBudget.account_id == account_id,
        FinanceAccountBudget.year_month == year_month, FinanceAccountBudget.project_id.is_(None)))
    if last_budget is None:
        return True
    budget_at = db.get(FinanceAccountBudget, last_budget).created_at
    clear_at = db.scalar(select(func.max(FinanceAccountBudgetClear.created_at)).where(
        FinanceAccountBudgetClear.entity_id == entity_id, FinanceAccountBudgetClear.account_id == account_id,
        FinanceAccountBudgetClear.year_month == year_month))
    return clear_at is not None and clear_at >= budget_at


def credit_note_applied(db: Session, credit_note_id: int) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(SalesCreditNoteAllocation.amount_paise), 0)).where(
        SalesCreditNoteAllocation.credit_note_id == credit_note_id, live_credit_note_allocation())) or 0)


def credit_note_remaining(db: Session, credit_note_id: int) -> int:
    """What is left of a posted client credit note not tied to an invoice: its total less what was applied to
    invoices and what was refunded. A note tied to an invoice, or a reversed one, has nothing left to use."""
    cn = db.get(SalesCreditNote, credit_note_id)
    if cn is None or not cn.journal_id or cn.invoice_id is not None:
        return 0
    if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == cn.journal_id)):
        return 0
    return max(0, int(cn.total_paise) - credit_note_applied(db, cn.id) - client_refunded(db, 'credit_note', cn.id))


# ---------------------------------------------------------------------------------------------------------------

def _int_id(val, message: str) -> int:
    if type(val) is not int or val <= 0:
        raise ValueError(message)
    return val


def _reason(d: dict, label: str, *, required: bool = True) -> str:
    reason = str(d.get('reason') or '').strip()
    if required and len(reason) < 5:
        raise ValueError(f'Give a short reason (at least 5 characters) for {label}.')
    return reason[:300]


def _day(val, label: str) -> str:
    from .sales_invoices import iso_day
    return iso_day(val, label)


def _not_future(day: str, label: str) -> str:
    from .chart_of_accounts import local_today
    if day > local_today().isoformat():
        raise ValueError(f'{label} cannot be in the future.')
    return day


def _money_account(db: Session, entity_id: int, acc_id, label: str) -> GLAccount:
    acc = db.get(GLAccount, acc_id) if type(acc_id) is int else None
    if not acc or acc.entity_id != entity_id or acc.kind not in ('bank', 'cash') or not account_is_postable(db, acc):
        raise ValueError(f'Choose an active bank or cash account in this company {label}.')
    return acc


def _areas(base: str, acc: GLAccount | None) -> tuple[str, ...]:
    return (base, 'bank') if acc is not None and acc.kind == 'bank' else (base,)


def _reference(d: dict) -> str:
    ref = str(d.get('reference') or '').strip()
    if not ref:
        raise ValueError('Payment reference is required.')
    return ref[:120]


def _idem(db: Session, d: dict, model) -> str:
    idem = str(d.get('idempotency_key') or '').strip()
    if not idem:
        raise ValueError('Idempotency key is required.')
    if db.scalar(select(model.id).where(model.idempotency_key == idem[:120])) is not None:
        raise ValueError('This has already been posted.')
    return idem[:120]


def _project_access(db: Session, actor, project_id) -> None:
    if actor is not None and project_id is not None:
        from .access import require_project_access
        require_project_access(db, actor, project_id)


def _client_refund_source(db: Session, kind: str, sid: int):
    """(entity_id, client_id, project_id, account to debit, source date, label, remaining) for a client refund."""
    from .sales_receipts import advance_remaining
    if kind == 'advance':
        adv = db.get(SalesAdvance, sid)
        if not adv or not adv.journal_id:
            raise ValueError('Client retainer not found.')
        return (adv.entity_id, adv.client_id, adv.project_id, adv.advance_account_id, adv.receipt_date,
                f'retainer {adv.reference}', advance_remaining(db, adv.id))
    if kind == 'credit_note':
        cn = db.get(SalesCreditNote, sid)
        if not cn or not cn.journal_id:
            raise ValueError('Posted credit note not found.')
        if cn.invoice_id is not None:
            raise ValueError(f'Credit note {cn.note_number} is tied to an invoice, so it has already lowered that '
                             'invoice. Only a credit note not tied to an invoice can be refunded.')
        return (cn.entity_id, cn.client_id, cn.project_id, cn.ar_account_id, cn.note_date,
                f'credit note {cn.note_number}', credit_note_remaining(db, cn.id))
    raise ValueError('Refund from a retainer or a credit note.')


def _supplier_refund_source(db: Session, kind: str, sid: int):
    """(entity_id, supplier_id, project_id, account to credit, source date, label, remaining) for a supplier refund."""
    if kind in ('advance', 'cash_advance'):
        from .accounting_kernel import _advance_policy, advance_remaining
        cash = kind == 'cash_advance'
        adv = db.get(FinanceSupplierCashAdvance if cash else FinanceSupplierAdvance, sid)
        if not adv or not adv.journal_id:
            raise ValueError('Supplier advance not found.')
        _, asset = _advance_policy(db, adv.entity_id)
        return (adv.entity_id, adv.supplier_id, adv.project_id, asset.id, adv.payment_date,
                f'advance {adv.payment_reference}', max(0, advance_remaining(db, adv.id, cash=cash) or 0))
    if kind == 'vendor_credit':
        from .direct_bills import vendor_credit_remaining
        vc = db.get(FinanceVendorCredit, sid)
        if not vc or not vc.journal_id:
            raise ValueError('Posted supplier credit not found.')
        if vc.bill_id is not None:
            raise ValueError(f'Supplier credit {vc.note_number} is tied to a bill, so it has already lowered that '
                             'bill. Only a supplier credit not tied to a bill can be refunded.')
        return (vc.entity_id, vc.supplier_id, vc.project_id, vc.ap_account_id, vc.note_date,
                f'supplier credit {vc.note_number}', vendor_credit_remaining(db, vc.id))
    raise ValueError('Refund from an advance or a supplier credit.')


def _check_reversible_refund(db: Session, model, rid, label: str):
    from .accounting_kernel import _reconciled
    refund = db.get(model, rid) if type(rid) is int else None
    if not refund or not refund.journal_id:
        raise ValueError(f'{label} not found.')
    if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == refund.journal_id)):
        raise ValueError(f'This {label.lower()} has already been undone.')
    if _reconciled(db, refund.journal_id):
        raise ValueError(f'Un-match this {label.lower()} in Bank feed before undoing it.')
    return refund


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if not isinstance(d, dict) or set(d) - BOOKS_EXTRA_FIELDS.get(typ, set()):
        raise ValueError('Unrecognized details.')
    return _validate(db, typ, d, actor)


def _validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    from .sales_invoices import assert_dated_open

    if typ == 'finance_stop_bank_rule':
        rule = db.get(FinanceBankRule, _int_id(d.get('rule_id'), 'Choose a matching rule.'))
        if not rule:
            raise ValueError('Matching rule not found.')
        if not rule.active or db.scalar(select(FinanceBankRuleStop.id).where(FinanceBankRuleStop.rule_id == rule.id)):
            raise ValueError('This matching rule is already switched off.')
        return {'rule_id': rule.id, 'reason': _reason(d, 'switching off the rule', required=False)}

    if typ == 'finance_stop_recurring_entry':
        entry = db.get(FinanceRecurringEntry, _int_id(d.get('recurring_entry_id'), 'Choose a recurring template.'))
        if not entry:
            raise ValueError('Recurring template not found.')
        if not recurring_entry_running(db, entry):
            raise ValueError('This recurring template is already stopped.')
        return {'recurring_entry_id': entry.id, 'reason': _reason(d, 'stopping the template', required=False)}

    if typ == 'finance_close_po':
        from .purchase_orders import open_order
        po = open_order(db, d.get('po_id'))
        _project_access(db, actor, po.project_id)
        return {'po_id': po.id, 'entity_id': po.entity_id, 'reason': _reason(d, 'ending the order')}

    if typ == 'sales_client_refund':
        kind = str(d.get('source_kind') or '').strip()
        sid = _int_id(d.get('source_id'), 'Choose a retainer or credit note to refund.')
        ent_id, client_id, project_id, debit_acc, source_day, label, remaining = _client_refund_source(db, kind, sid)
        _project_access(db, actor, project_id)
        acc = _money_account(db, ent_id, d.get('paid_from_account_id'), 'to pay the refund from')
        amount = whole_number(d.get('amount_paise'), 'Refund amount (paise)')
        if amount <= 0:
            raise ValueError('Refund amount must be positive.')
        if amount > remaining:
            raise ValueError(f'This is more than is left on {label} (₹{remaining / 100:,.2f}).')
        day = _not_future(_day(d.get('refund_date'), 'Refund date'), 'Refund date')
        if day < source_day:
            raise ValueError(f'The refund date cannot be earlier than the date of {label} ({source_day}).')
        assert_dated_open(db, ent_id, day, *_areas('sales', acc))
        return {'source_kind': kind, 'source_id': sid, 'paid_from_account_id': acc.id, 'amount_paise': amount,
                'refund_date': day, 'reference': _reference(d), 'idempotency_key': _idem(db, d, SalesClientRefund),
                'entity_id': ent_id, 'client_id': client_id, 'project_id': project_id, 'debit_account_id': debit_acc}

    if typ == 'sales_reverse_client_refund':
        refund = _check_reversible_refund(db, SalesClientRefund, d.get('refund_id'), 'Client refund')
        _project_access(db, actor, refund.project_id)
        reason = _reason(d, 'undoing the refund')
        assert_dated_open(db, refund.entity_id, refund.refund_date,
                          *_areas('sales', db.get(GLAccount, refund.paid_from_account_id)))
        return {'refund_id': refund.id, 'reason': reason}

    if typ == 'finance_supplier_refund':
        kind = str(d.get('source_kind') or '').strip()
        sid = _int_id(d.get('source_id'), 'Choose an advance or supplier credit to refund.')
        ent_id, supplier_id, project_id, credit_acc, source_day, label, remaining = _supplier_refund_source(db, kind, sid)
        _project_access(db, actor, project_id)
        acc = _money_account(db, ent_id, d.get('received_into_account_id'), 'to receive the refund into')
        amount = whole_number(d.get('amount_paise'), 'Refund amount (paise)')
        if amount <= 0:
            raise ValueError('Refund amount must be positive.')
        if amount > remaining:
            raise ValueError(f'This is more than is left on {label} (₹{remaining / 100:,.2f}).')
        day = _not_future(_day(d.get('refund_date'), 'Refund date'), 'Refund date')
        if source_day and day < source_day:
            raise ValueError(f'The refund date cannot be earlier than the date of {label} ({source_day}).')
        assert_dated_open(db, ent_id, day, *_areas('purchases', acc))
        return {'source_kind': kind, 'source_id': sid, 'received_into_account_id': acc.id, 'amount_paise': amount,
                'refund_date': day, 'reference': _reference(d), 'idempotency_key': _idem(db, d, FinanceSupplierRefund),
                'entity_id': ent_id, 'supplier_id': supplier_id, 'project_id': project_id,
                'credit_account_id': credit_acc}

    if typ == 'finance_reverse_supplier_refund':
        refund = _check_reversible_refund(db, FinanceSupplierRefund, d.get('refund_id'), 'Supplier refund')
        _project_access(db, actor, refund.project_id)
        reason = _reason(d, 'undoing the refund')
        assert_dated_open(db, refund.entity_id, refund.refund_date,
                          *_areas('purchases', db.get(GLAccount, refund.received_into_account_id)))
        return {'refund_id': refund.id, 'reason': reason}

    if typ == 'sales_apply_credit_note':
        from .sales_receipts import invoice_outstanding
        cn = db.get(SalesCreditNote, _int_id(d.get('credit_note_id'), 'Choose a credit note.'))
        inv = db.get(SalesInvoice, _int_id(d.get('invoice_id'), 'Choose an invoice.'))
        if not cn or not cn.journal_id or not inv or not inv.journal_id:
            raise ValueError('Choose a posted credit note and a posted invoice.')
        if cn.invoice_id is not None:
            raise ValueError(f'Credit note {cn.note_number} is already tied to an invoice.')
        if cn.entity_id != inv.entity_id or cn.client_id != inv.client_id:
            raise ValueError('The credit note and the invoice must be for the same company and client.')
        if cn.ar_account_id != inv.ar_account_id:
            # Applying posts no ledger entry, so both must sit in the same receivable account, or the client's
            # account would still show the invoice owed while the invoice reads paid.
            names = {a.id: a.name for a in db.scalars(select(GLAccount).where(
                GLAccount.id.in_([cn.ar_account_id, inv.ar_account_id])))}
            raise ValueError(f'Credit note {cn.note_number} went to {names.get(cn.ar_account_id, "another account")} but '
                             f'invoice {inv.invoice_number} went to {names.get(inv.ar_account_id, "another account")}. '
                             'Only a credit note in the same receivable account as the invoice can be applied to it.')
        _project_access(db, actor, inv.project_id)
        amount = whole_number(d.get('amount_paise'), 'Amount to apply (paise)')
        if amount <= 0:
            raise ValueError('Amount to apply must be positive.')
        left = credit_note_remaining(db, cn.id)
        if amount > left:
            raise ValueError(f'This is more than is left on credit note {cn.note_number} (₹{left / 100:,.2f}).')
        owed = invoice_outstanding(db, inv.id)
        if amount > owed:
            raise ValueError(f'This is more than is still owed on invoice {inv.invoice_number} (₹{owed / 100:,.2f}).')
        day = _not_future(_day(d.get('allocation_date'), 'Date applied'), 'Date applied')
        if day < inv.invoice_date:
            raise ValueError(f"The date applied cannot be earlier than invoice {inv.invoice_number}'s date ({inv.invoice_date}).")
        if day < cn.note_date:
            raise ValueError(f"The date applied cannot be earlier than credit note {cn.note_number}'s date ({cn.note_date}).")
        assert_dated_open(db, inv.entity_id, day, 'sales')
        return {'credit_note_id': cn.id, 'invoice_id': inv.id, 'amount_paise': amount, 'allocation_date': day,
                'idempotency_key': _idem(db, d, SalesCreditNoteAllocation)}

    if typ == 'sales_reverse_credit_note_allocation':
        aid = d.get('allocation_id')
        alloc = db.get(SalesCreditNoteAllocation, aid) if type(aid) is int else None
        if not alloc:
            raise ValueError('Applied credit note not found.')
        if db.scalar(select(FinanceAllocationUndo.id).where(FinanceAllocationUndo.allocation_kind == 'credit_note',
                                                            FinanceAllocationUndo.allocation_id == alloc.id)):
            raise ValueError('This applied credit note has already been undone.')
        inv = db.get(SalesInvoice, alloc.invoice_id)
        _project_access(db, actor, inv.project_id if inv else None)
        reason = _reason(d, 'undoing the applied credit note')
        assert_dated_open(db, inv.entity_id, alloc.allocation_date, 'sales')
        return {'allocation_id': alloc.id, 'reason': reason}

    if typ == 'sales_write_off':
        from .sales_receipts import invoice_outstanding
        inv = db.get(SalesInvoice, _int_id(d.get('invoice_id'), 'Choose an invoice to write off.'))
        if not inv or not inv.journal_id:
            raise ValueError('Posted invoice not found.')
        _project_access(db, actor, inv.project_id)
        owed = invoice_outstanding(db, inv.id)
        if owed <= 0:
            raise ValueError(f'Nothing is owed on invoice {inv.invoice_number}, so there is nothing to write off.')
        amount = whole_number(d.get('amount_paise'), 'Amount to write off (paise)')
        if amount <= 0:
            raise ValueError('Amount to write off must be positive.')
        if amount > owed:
            raise ValueError(f'This is more than is still owed on invoice {inv.invoice_number} ({_rupees(owed)}).')
        acc_id = d.get('expense_account_id')
        acc = db.get(GLAccount, acc_id) if type(acc_id) is int else None
        if (not acc or acc.entity_id != inv.entity_id or (acc.kind or '').lower() != 'expense' or not account_is_postable(db, acc)):
            raise ValueError('Choose an active expense account in this company for the bad debt, such as Bad debts.')
        day = _not_future(_day(d.get('write_off_date'), 'Write-off date'), 'Write-off date')
        if day < inv.invoice_date:
            raise ValueError(f"The write-off date cannot be earlier than invoice {inv.invoice_number}'s date ({inv.invoice_date}).")
        assert_dated_open(db, inv.entity_id, day, 'sales')
        return {'invoice_id': inv.id, 'expense_account_id': acc.id, 'amount_paise': amount, 'write_off_date': day,
                'reason': _reason(d, 'writing off the debt'), 'idempotency_key': _idem(db, d, SalesInvoiceWriteOff),
                'entity_id': inv.entity_id, 'client_id': inv.client_id, 'project_id': inv.project_id}

    if typ == 'sales_reverse_write_off':
        wid = d.get('write_off_id')
        wo = db.get(SalesInvoiceWriteOff, wid) if type(wid) is int else None
        if not wo or not wo.journal_id:
            raise ValueError('Bad debt write-off not found.')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == wo.journal_id)):
            raise ValueError('This write-off has already been undone.')
        _project_access(db, actor, wo.project_id)
        reason = _reason(d, 'undoing the write-off')
        assert_dated_open(db, wo.entity_id, wo.write_off_date, 'sales')
        return {'write_off_id': wo.id, 'reason': reason}

    if typ == 'finance_clear_account_budget':
        ent_id = d.get('entity_id')
        if type(ent_id) is not int or not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        acc_id = d.get('account_id')
        acc = db.get(GLAccount, acc_id) if type(acc_id) is int else None
        if not acc or acc.entity_id != ent_id:
            raise ValueError('Choose an account in this company.')
        ym = str(d.get('year_month') or '').strip()
        try:
            from datetime import date as _date
            _date.fromisoformat(f'{ym}-01')
            if len(ym) != 7:
                raise ValueError
        except ValueError:
            raise ValueError('Month must be YYYY-MM.') from None
        if budget_cleared(db, ent_id, acc.id, ym):
            raise ValueError(f'{acc.name} has no budget for {ym} to remove.')
        return {'entity_id': ent_id, 'account_id': acc.id, 'year_month': ym,
                'reason': _reason(d, 'removing the budget', required=False)}

    raise ValueError(f'Unknown Books item type: {typ}')


def _rupees(paise: int) -> str:
    from .money_format import inr   # Indian grouping (₹1,25,000.00), as every other screen and PDF shows
    return inr(int(paise), always_decimals=True)


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate(db, typ, d, actor)
    if typ == 'finance_stop_bank_rule':
        rule = db.get(FinanceBankRule, clean['rule_id'])
        return {'summary': f'Switch off the matching rule for "{rule.match_text}". It stops suggesting an account; '
                           'lines it already helped match stay as they are.', 'lines': []}
    if typ == 'finance_stop_recurring_entry':
        entry = db.get(FinanceRecurringEntry, clean['recurring_entry_id'])
        return {'summary': f'Stop the recurring template "{entry.title}". It makes no more drafts; '
                           'what it already made stays as it is.', 'lines': []}
    if typ == 'finance_close_po':
        from .direct_bills import po_billed_paise
        from .purchase_orders import untouched
        po = db.get(FinancePurchaseOrder, clean['po_id'])
        from .stock_orders import received_paise
        left = _rupees(max(0, po.amount_paise - max(po_billed_paise(db, po.id), received_paise(db, po.id))))
        return {'summary': f'Cancel order {po.po_number}. No bill or goods can be entered on it after this.' if untouched(db, po) else
                f'Close order {po.po_number}. {left} of it is not expected any more. The bills and goods already entered stay, and goods that came can still be billed and sent to site.', 'lines': []}
    if typ == 'sales_client_refund':
        label = _client_refund_source(db, clean['source_kind'], clean['source_id'])[5]
        dr, cr = db.get(GLAccount, clean['debit_account_id']), db.get(GLAccount, clean['paid_from_account_id'])
        return {'summary': f"Refund {_rupees(clean['amount_paise'])} to the client from {label} "
                           f"on {clean['refund_date']} (ref {clean['reference']})",
                'lines': [{'side': 'debit', 'account': dr.name, 'amount_paise': clean['amount_paise']},
                          {'side': 'credit', 'account': cr.name, 'amount_paise': clean['amount_paise']}]}
    if typ == 'sales_reverse_client_refund':
        refund = db.get(SalesClientRefund, clean['refund_id'])
        return {'summary': f'Undo the {_rupees(refund.amount_paise)} client refund {refund.reference} '
                           f"({clean['reason']}). The money counts as unused again.", 'lines': []}
    if typ == 'finance_supplier_refund':
        label = _supplier_refund_source(db, clean['source_kind'], clean['source_id'])[5]
        dr, cr = db.get(GLAccount, clean['received_into_account_id']), db.get(GLAccount, clean['credit_account_id'])
        return {'summary': f"Record {_rupees(clean['amount_paise'])} refunded by the supplier from {label} "
                           f"on {clean['refund_date']} (ref {clean['reference']})",
                'lines': [{'side': 'debit', 'account': dr.name, 'amount_paise': clean['amount_paise']},
                          {'side': 'credit', 'account': cr.name, 'amount_paise': clean['amount_paise']}]}
    if typ == 'finance_reverse_supplier_refund':
        refund = db.get(FinanceSupplierRefund, clean['refund_id'])
        return {'summary': f'Undo the {_rupees(refund.amount_paise)} supplier refund {refund.reference} '
                           f"({clean['reason']}). The money counts as unused again.", 'lines': []}
    if typ == 'sales_apply_credit_note':
        cn = db.get(SalesCreditNote, clean['credit_note_id'])
        inv = db.get(SalesInvoice, clean['invoice_id'])
        return {'summary': f"Apply {_rupees(clean['amount_paise'])} of credit note {cn.note_number} to invoice "
                           f"{inv.invoice_number}. The client's total owed does not change; the invoice shows it as paid.",
                'lines': []}
    if typ == 'sales_write_off':
        inv = db.get(SalesInvoice, clean['invoice_id'])
        dr = db.get(GLAccount, clean['expense_account_id'])
        cr = db.get(GLAccount, inv.ar_account_id)
        return {'summary': f"Write off {_rupees(clean['amount_paise'])} owed on invoice {inv.invoice_number} as a bad "
                           f"debt on {clean['write_off_date']} ({clean['reason']}). The client then owes that much less; "
                           'the invoice stays on the record.',
                'lines': [{'side': 'debit', 'account': dr.name, 'amount_paise': clean['amount_paise']},
                          {'side': 'credit', 'account': cr.name, 'amount_paise': clean['amount_paise']}]}
    if typ == 'sales_reverse_write_off':
        wo = db.get(SalesInvoiceWriteOff, clean['write_off_id'])
        inv = db.get(SalesInvoice, wo.invoice_id)
        return {'summary': f'Undo the {_rupees(wo.amount_paise)} bad debt written off on invoice {inv.invoice_number} '
                           f"({clean['reason']}). The client owes it again.", 'lines': []}
    if typ == 'finance_clear_account_budget':
        acc = db.get(GLAccount, clean['account_id'])
        return {'summary': f"Remove the {clean['year_month']} budget for {acc.name}. Budget vs actual stops showing it; "
                           'a new budget can be set for that month again later.', 'lines': []}
    alloc = db.get(SalesCreditNoteAllocation, clean['allocation_id'])
    cn = db.get(SalesCreditNote, alloc.credit_note_id)
    inv = db.get(SalesInvoice, alloc.invoice_id)
    return {'summary': f'Undo {_rupees(alloc.amount_paise)} of credit note {cn.note_number} applied to invoice '
                       f"{inv.invoice_number} ({clean['reason']}). The invoice is owed again and the credit is unused.",
            'lines': []}


def _lock(db: Session, entity_id: int | None) -> None:
    if entity_id is not None:
        db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == entity_id).with_for_update())
        db.info.pop('_period_locks', None)


def _entity_of(db: Session, typ: str, d: dict) -> int | None:
    def get(model, key):
        val = d.get(key)
        return db.get(model, val) if type(val) is int else None
    if typ == 'sales_client_refund':
        src = get(SalesAdvance if d.get('source_kind') == 'advance' else SalesCreditNote, 'source_id')
    elif typ == 'finance_supplier_refund':
        model = {'advance': FinanceSupplierAdvance, 'cash_advance': FinanceSupplierCashAdvance}.get(
            d.get('source_kind'), FinanceVendorCredit)
        src = get(model, 'source_id')
    elif typ == 'sales_reverse_client_refund':
        src = get(SalesClientRefund, 'refund_id')
    elif typ == 'finance_reverse_supplier_refund':
        src = get(FinanceSupplierRefund, 'refund_id')
    elif typ == 'sales_apply_credit_note':
        src = get(SalesInvoice, 'invoice_id')
    elif typ == 'sales_write_off':
        src = get(SalesInvoice, 'invoice_id')
    elif typ == 'sales_reverse_write_off':
        src = get(SalesInvoiceWriteOff, 'write_off_id')
    elif typ == 'finance_close_po':
        src = get(FinancePurchaseOrder, 'po_id')
    elif typ == 'finance_clear_account_budget':
        return d.get('entity_id') if type(d.get('entity_id')) is int else None
    elif typ == 'sales_reverse_credit_note_allocation':
        alloc = get(SalesCreditNoteAllocation, 'allocation_id')
        src = db.get(SalesInvoice, alloc.invoice_id) if alloc else None
    else:
        return None
    return src.entity_id if src is not None else None


def _actor_name(actor) -> str:
    return actor if isinstance(actor, str) else getattr(actor, 'username', 'system')


def apply(db: Session, item, actor) -> dict:
    from .accounting_kernel import _reverse_posted
    from .finance_helpers import finance_submitter

    typ = item.item_type
    sub = finance_submitter(db, item)
    _lock(db, _entity_of(db, typ, item.after_data or {}))
    clean = validate(db, typ, item.after_data, sub)
    who = _actor_name(actor)

    if typ == 'finance_stop_bank_rule':
        row = FinanceBankRuleStop(rule_id=clean['rule_id'], reason=clean['reason'], ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        add_audit(db, typ, 'bank_rule', clean['rule_id'], 'Switched off a bank matching rule', actor=who)
        return {'record_type': typ, 'id': row.id}

    if typ == 'finance_stop_recurring_entry':
        row = FinanceRecurringEntryStop(recurring_entry_id=clean['recurring_entry_id'], reason=clean['reason'],
                                        ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        add_audit(db, typ, 'recurring_entry', clean['recurring_entry_id'], 'Stopped a recurring template', actor=who)
        return {'record_type': typ, 'id': row.id}

    if typ == 'finance_close_po':
        from .purchase_orders import close_order, open_order
        row = close_order(db, open_order(db, clean['po_id']), clean['reason'], item.ticket_id, who)
        return {'record_type': typ, 'id': row.id}

    if typ in ('sales_client_refund', 'finance_supplier_refund'):
        client = typ == 'sales_client_refund'
        party_id = clean['client_id'] if client else clean['supplier_id']
        if client:
            row = SalesClientRefund(entity_id=clean['entity_id'], client_id=party_id, project_id=clean['project_id'],
                                    source_kind=clean['source_kind'], source_id=clean['source_id'],
                                    paid_from_account_id=clean['paid_from_account_id'],
                                    amount_paise=clean['amount_paise'], refund_date=clean['refund_date'],
                                    reference=clean['reference'], idempotency_key=clean['idempotency_key'],
                                    ticket_id=item.ticket_id)
            debit, credit = clean['debit_account_id'], clean['paid_from_account_id']
            event, key = CLIENT_REFUND_EVENT, 'sales_client_refund'
        else:
            row = FinanceSupplierRefund(entity_id=clean['entity_id'], supplier_id=party_id,
                                        project_id=clean['project_id'], source_kind=clean['source_kind'],
                                        source_id=clean['source_id'],
                                        received_into_account_id=clean['received_into_account_id'],
                                        amount_paise=clean['amount_paise'], refund_date=clean['refund_date'],
                                        reference=clean['reference'], idempotency_key=clean['idempotency_key'],
                                        ticket_id=item.ticket_id)
            debit, credit = clean['received_into_account_id'], clean['credit_account_id']
            event, key = SUPPLIER_REFUND_EVENT, 'supplier_refund'
        db.add(row)
        db.flush()
        j = GLJournal(entity_id=clean['entity_id'], source_event=event, event_key=f'{key}:{row.id}', source_id=row.id,
                      ticket_id=item.ticket_id, entry_date=clean['refund_date'], status='posted')
        db.add(j)
        db.flush()
        supplier_id = None if client else party_id
        db.add_all([
            GLLine(journal_id=j.id, account_id=debit, side='debit', amount_paise=clean['amount_paise'],
                   project_id=clean['project_id'], party_id=party_id, supplier_id=supplier_id),
            GLLine(journal_id=j.id, account_id=credit, side='credit', amount_paise=clean['amount_paise'],
                   project_id=clean['project_id'], party_id=party_id, supplier_id=supplier_id),
        ])
        row.journal_id = j.id
        db.flush()
        add_audit(db, typ, key, row.id, f"{'Refunded the client' if client else 'Supplier refunded'} "
                                         f"{_rupees(row.amount_paise)} ({row.reference}, journal #{j.id})", actor=who)
        return {'record_type': typ, 'id': row.id, 'journal_id': j.id}

    if typ in ('sales_reverse_client_refund', 'finance_reverse_supplier_refund'):
        model = SalesClientRefund if typ == 'sales_reverse_client_refund' else FinanceSupplierRefund
        refund = db.get(model, clean['refund_id'])
        rj = _reverse_posted(db, refund.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        add_audit(db, typ, model.__tablename__, refund.id, f'Undid refund {refund.reference} (journal #{rj.id})', actor=who)
        return {'record_type': typ, 'id': refund.id, 'journal_id': rj.id}

    if typ == 'sales_apply_credit_note':
        alloc = SalesCreditNoteAllocation(**clean, ticket_id=item.ticket_id)
        db.add(alloc)
        db.flush()
        add_audit(db, typ, 'sales_credit_note_allocation', alloc.id,
                  f"Applied {_rupees(alloc.amount_paise)} of credit note #{alloc.credit_note_id} to invoice "
                  f'#{alloc.invoice_id}', actor=who)
        return {'record_type': typ, 'id': alloc.id}

    if typ == 'sales_reverse_credit_note_allocation':
        undo = FinanceAllocationUndo(allocation_kind='credit_note', allocation_id=clean['allocation_id'],
                                     reason=clean['reason'], ticket_id=item.ticket_id)
        db.add(undo)
        db.flush()
        add_audit(db, typ, 'sales_credit_note_allocation', clean['allocation_id'],
                  f"Undid an applied credit note ({clean['reason']})", actor=who)
        return {'record_type': typ, 'id': clean['allocation_id']}

    if typ == 'sales_write_off':
        row = SalesInvoiceWriteOff(entity_id=clean['entity_id'], invoice_id=clean['invoice_id'],
                                   client_id=clean['client_id'], project_id=clean['project_id'],
                                   expense_account_id=clean['expense_account_id'], amount_paise=clean['amount_paise'],
                                   write_off_date=clean['write_off_date'], reason=clean['reason'],
                                   idempotency_key=clean['idempotency_key'], ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        inv = db.get(SalesInvoice, clean['invoice_id'])
        j = GLJournal(entity_id=clean['entity_id'], source_event=WRITE_OFF_EVENT, event_key=f'sales_write_off:{row.id}',
                      source_id=row.id, ticket_id=item.ticket_id, entry_date=clean['write_off_date'], status='posted')
        db.add(j)
        db.flush()
        db.add_all([
            GLLine(journal_id=j.id, account_id=clean['expense_account_id'], side='debit', amount_paise=row.amount_paise,
                   project_id=row.project_id, party_id=row.client_id),
            GLLine(journal_id=j.id, account_id=inv.ar_account_id, side='credit', amount_paise=row.amount_paise,
                   project_id=row.project_id, party_id=row.client_id),
        ])
        row.journal_id = j.id
        db.flush()
        add_audit(db, typ, 'sales_invoice_write_off', row.id,
                  f'Wrote off {_rupees(row.amount_paise)} on invoice {inv.invoice_number} as a bad debt (journal #{j.id})',
                  actor=who)
        return {'record_type': typ, 'id': row.id, 'journal_id': j.id}

    if typ == 'sales_reverse_write_off':
        wo = db.get(SalesInvoiceWriteOff, clean['write_off_id'])
        rj = _reverse_posted(db, wo.journal_id, clean['reason'], item.ticket_id)
        db.flush()
        add_audit(db, typ, 'sales_invoice_write_off', wo.id, f'Undid a bad debt write-off (journal #{rj.id})', actor=who)
        return {'record_type': typ, 'id': wo.id, 'journal_id': rj.id}

    if typ == 'finance_clear_account_budget':
        row = FinanceAccountBudgetClear(entity_id=clean['entity_id'], account_id=clean['account_id'],
                                        year_month=clean['year_month'], reason=clean['reason'], ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        add_audit(db, typ, 'account_budget', clean['account_id'],
                  f"Removed the {clean['year_month']} budget", actor=who)
        return {'record_type': typ, 'id': row.id}

    raise ValueError(f'Unknown Books item type: {typ}')
