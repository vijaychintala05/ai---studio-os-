"""Additional chat report bases from the normal books, site and approval screens."""
from decimal import Decimal

from sqlalchemy import select

from .db import (ApprovalTicket, FinanceDirectBillPayment, FinanceReversal, FinanceSupplierCashPayment,
                 FinanceSupplierPayment, SalesInvoice, SiteReport, Task, TaskComment)
from .security import FINANCE_READ

FIELDS = {
    'system.task_comment': ('Task comment', {'task': 'text', 'note': 'text'}),
    'system.site_update': ('Site update', {'note': 'text', 'report_date': 'date'}),
    'system.invoice': ('Sales invoice', {'invoice_number': 'text', 'invoice_date': 'date',
                      'due_date': 'date', 'total': 'money'}),
    'system.payment': ('Supplier bill payment', {'payment_reference': 'text', 'payment_date': 'date',
                       'amount': 'money'}),
    'system.approval': ('Waiting change request', {'ticket': 'integer', 'status': 'text', 'submitted_date': 'date'}),
}


def catalog_entries(user):
    return {key: {'title': title, 'fields': {name: {'name': name, 'type': kind} for name, kind in fields.items()}}
            for key, (title, fields) in FIELDS.items()
            if key not in ('system.invoice', 'system.payment') or user.role in FINANCE_READ}


def _money(paise):
    return {'amount': str(Decimal(paise).scaleb(-2)), 'currency': 'INR'}


def _posted(model):
    reversal = select(FinanceReversal.id).where(FinanceReversal.original_journal_id == model.journal_id)
    return model.journal_id.is_not(None) & ~reversal.exists()



def _supplier_payments(db, base, limit):
    results = []
    for model in (FinanceDirectBillPayment, FinanceSupplierPayment, FinanceSupplierCashPayment):
        remaining = limit - len(results)
        stmt = select(model).where(_posted(model)).order_by(model.id.desc()).limit(remaining + 1)
        for row in db.scalars(stmt):
            results.append({'id': row.journal_id, 'type': base, 'label': row.payment_reference,
                            'values': {'payment_reference': row.payment_reference, 'payment_date': row.payment_date,
                                       'amount': _money(row.amount_paise)}})
        if len(results) > limit:
            raise ValueError('The lookup exceeds the record limit.')
    return sorted(results, key=lambda row: row['id'], reverse=True)

def rows(db, user, base, projects, limit):
    if base == 'system.site_update':
        stmt = select(SiteReport).where(SiteReport.deleted_at.is_(None), SiteReport.project_id.in_(projects))
        make_values = lambda row: {'note': row.note, 'report_date': row.report_date}
    elif base == 'system.task_comment':
        stmt = select(TaskComment).join(Task).where(Task.deleted_at.is_(None), Task.project_id.in_(projects))
        make_values = lambda row: {'task': db.get(Task, row.task_id).title, 'note': row.note}
    elif base == 'system.invoice' and user.role in FINANCE_READ:
        stmt = select(SalesInvoice).where(_posted(SalesInvoice),
                                         SalesInvoice.project_id.is_(None) | SalesInvoice.project_id.in_(projects))
        make_values = lambda row: {'invoice_number': row.invoice_number, 'invoice_date': row.invoice_date,
                                   'due_date': row.due_date, 'total': _money(row.total_paise)}
    elif base == 'system.payment' and user.role in FINANCE_READ:
        return _supplier_payments(db, base, limit)
    elif base == 'system.approval':
        from .main import _waiting_ticket_filter
        from .tickets import visible_ticket_query

        stmt = visible_ticket_query(user).where(_waiting_ticket_filter())
        make_values = lambda row: {'ticket': row.id, 'status': row.status, 'submitted_date': row.created_at.date().isoformat()}
    else:
        raise ValueError('Choose a record type you can see.')
    model = stmt.column_descriptions[0]['entity']
    records = db.scalars(stmt.order_by(model.id.desc()).limit(limit + 1)).all()
    if len(records) > limit:
        raise ValueError('The lookup exceeds the record limit.')
    return [{'id': row.id, 'type': base, 'project_id': getattr(row, 'project_id', None),
             'label': f'#{row.id}', 'values': make_values(row)} for row in records]
