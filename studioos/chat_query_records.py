"""Additional chat report bases from the normal books, site and approval screens."""
from decimal import Decimal
import re

from sqlalchemy import select

from .chart_of_accounts import local_date as _firm_date   # stored UTC times read as the firm's day
from .db import AccountingEntity, Party, SiteReport
from .security import FINANCE_READ, FINANCE_WRITE

FIELDS = {
    'system.task_comment': ('Task comment', {'task': 'text', 'note': 'text'}),
    'system.site_update': ('Site update', {'note': 'text', 'report_date': 'date'}),
    'system.invoice': ('Sales invoice', {'company': 'text', 'invoice_number': 'text', 'invoice_date': 'date',
                      'due_date': 'date', 'total': 'money'}),
    'system.payment': ('Supplier bill payment', {'company': 'text', 'payment_reference': 'text', 'payment_date': 'date',
                       'amount': 'money'}),
    'system.approval': ('Waiting change request', {'title': 'text', 'ticket': 'integer', 'status': 'text', 'submitted_date': 'date'}),
    'system.account': ('Account', {'company': 'text', 'code': 'text', 'name': 'text', 'kind': 'text'}),
    'system.journal': ('Journal', {'company': 'text', 'status': 'text', 'source_event': 'text'}),
    'system.bill': ('Supplier bill', {'company': 'text', 'supplier': 'text', 'supplier_key': 'text', 'invoice_number': 'text',
                    'bill_date': 'date', 'due_date': 'date', 'outstanding': 'money'}),
    'system.bank_line': ('Bank statement line', {'company': 'text', 'bank': 'text', 'bank_masked': 'text',
                         'booking_date': 'date', 'amount': 'money'}),
}

FINANCE_BASES = frozenset({'system.invoice', 'system.payment', 'system.account', 'system.journal', 'system.bill', 'system.bank_line'})


def catalog_entries(user):
    return {key: {'title': title, 'fields': {name: {'name': name, 'type': kind} for name, kind in fields.items()}}
            for key, (title, fields) in FIELDS.items()
            if key not in FINANCE_BASES or user.role in FINANCE_READ}


def _money(paise):
    return {'amount': str(Decimal(paise).scaleb(-2)), 'currency': 'INR'}


def masked_bank_identifier(value):
    """Return at most the last four digits even for legacy malformed values."""
    digits = ''.join(re.findall(r'\d', str(value or '')))
    return '***' + digits[-4:] if digits else ''


def _mask_payment_reference(value):
    """Treat an entire free-form reference as an identifier, not as safe prose."""
    characters = ''.join(character for character in str(value or '') if character.isalnum())
    return '***' + characters[-4:] if characters else ''


def _supplier_payments(db, user, base, limit):
    from .access import visible_project_ids
    from .books_routes import _today, bill_rows, supplier_payment_rows

    visible_bills = bill_rows(db, _today(), allowed_projects=visible_project_ids(db, user))
    results = []
    for row, company, _ in supplier_payment_rows(db, visible_bills, limit=limit, truncate=False):
        reference = _mask_payment_reference(row.payment_reference)
        results.append({'id': row.journal_id, 'type': base, 'label': reference,
                        'values': {'company': company, 'payment_reference': reference, 'payment_date': row.payment_date,
                                   'amount': _money(row.amount_paise)}})
    return results

def rows(db, user, base, projects, limit):
    if base == 'system.task_comment':
        from .main import get_task_comments, get_tasks

        result = []
        for task in get_tasks(user=user, db=db):
            if task['project_id'] is not None and task['project_id'] not in projects:
                continue
            for comment in get_task_comments(task['id'], user=user, db=db)['comments']:
                result.append({'id': comment['id'], 'type': base, 'project_id': task['project_id'],
                               'label': f"#{comment['id']}",
                               'values': {'task': task['title'], 'note': comment['body']}})
                if len(result) > limit:
                    raise ValueError('The lookup exceeds the record limit.')
        return result
    if base == 'system.bank_line' and user.role in FINANCE_READ:
        from . import universal_routes
        result = []
        for company in universal_routes.companies(user=user, db=db):
            for bank in universal_routes.banks(entity_id=company['id'], user=user, db=db):
                offset = 0
                while True:
                    page = universal_routes.statement_lines(bank_id=bank['id'], limit=500, offset=offset,
                                                             user=user, db=db)
                    lines = page['lines']
                    for row in lines:
                        result.append({'id': row['id'], 'type': base, 'label': f"Bank line #{row['id']}",
                                       'values': {'company': company['name'], 'bank': bank['name'],
                                                  'bank_masked': masked_bank_identifier(bank.get('masked_identifier')),
                                                  'booking_date': row['booking_date'],
                                                  'amount': _money(row['signed_amount_paise'])}})
                    if len(result) > limit:
                        raise ValueError('The lookup exceeds the record limit.')
                    if not page['has_more']:
                        break
                    if not lines:
                        raise ValueError('The bank statement could not be read completely.')
                    offset += len(lines)
        return result
    if base == 'system.bill' and user.role in FINANCE_READ:
        from .access import visible_project_ids
        from .books_routes import _today, bill_rows

        records = [row for row in bill_rows(db, _today(), allowed_projects=visible_project_ids(db, user))
                   if not row['reversed']]
        if len(records) > limit:
            raise ValueError('The lookup exceeds the record limit.')
        entity_ids = {row['entity_id'] for row in records}
        supplier_ids = {row['supplier_id'] for row in records if row.get('supplier_id') is not None}
        companies = {row.id: row.name for row in db.scalars(select(AccountingEntity).where(AccountingEntity.id.in_(entity_ids)))}
        suppliers = {row.id: row.name for row in db.scalars(select(Party).where(Party.id.in_(supplier_ids)))}
        return [{'id': row['journal_id'], 'type': base, 'project_id': row.get('project_id'),
                 'label': row['invoice_number'], 'values': {'company': companies.get(row['entity_id'], ''),
                    'supplier': suppliers.get(row.get('supplier_id'), ''),
                    'supplier_key': f"{suppliers.get(row.get('supplier_id'), 'Unknown supplier')} (#{row.get('supplier_id')})",
                    'invoice_number': row['invoice_number'],
                    'bill_date': row.get('bill_date'), 'due_date': row.get('due_date'),
                    'outstanding': _money(row['owed_paise'])}} for row in records]
    if base in ('system.account', 'system.journal') and user.role in FINANCE_READ:
        from . import universal_routes
        result = []
        for company in universal_routes.companies(user=user, db=db):
            offset = 0
            while True:
                if base == 'system.account':
                    items = universal_routes.chart_of_accounts_report(entity_id=company['id'], user=user, db=db)['accounts']
                else:
                    items = universal_routes.journal_register(entity_id=company['id'], user=user, db=db,
                                                              limit=500, offset=offset)
                for row in items:
                    if base == 'system.account':
                        result.append({'id': row['id'], 'type': base, 'label': row['name'],
                                       'values': {'company': company['name'], 'code': row['code'],
                                                  'name': row['name'], 'kind': row['kind']}})
                    else:
                        result.append({'id': row['id'], 'type': base, 'label': f"Journal #{row['id']}",
                                       'values': {'company': company['name'], 'status': row['status'],
                                                  'source_event': row['source_event']}})
                if len(result) > limit:
                    raise ValueError('The lookup exceeds the record limit.')
                if base == 'system.account' or len(items) < 500:
                    break
                offset += len(items)
        return result
    if base == 'system.site_update':
        stmt = select(SiteReport).where(SiteReport.deleted_at.is_(None), SiteReport.project_id.in_(projects))
        make_values = lambda row: {'note': row.note, 'report_date': row.report_date}
    elif base == 'system.invoice' and user.role in FINANCE_WRITE:
        from .access import visible_project_ids
        from .sales_routes import list_invoices
        allowed = visible_project_ids(db, user)
        invoices = [row for row in list_invoices(entity_id=None, user=user, db=db)['invoices']
                    if row['journal_id'] is not None and not row['reversed']
                    and (allowed is None or row['project_id'] in allowed)]
        if len(invoices) > limit:
            raise ValueError('The lookup exceeds the record limit.')
        return [{'id': row['id'], 'type': base, 'project_id': row['project_id'], 'label': f"#{row['id']}",
                 'values': {'company': row['company_name'], 'invoice_number': row['invoice_number'], 'invoice_date': row['invoice_date'],
                            'due_date': row['due_date'], 'total': _money(row['total_paise'])}}
                for row in invoices]
    elif base == 'system.payment' and user.role in FINANCE_READ:
        return _supplier_payments(db, user, base, limit)
    elif base == 'system.approval':
        from .main import _waiting_ticket_filter
        from .tickets import visible_ticket_query

        stmt = visible_ticket_query(user).where(_waiting_ticket_filter())
        from .approval_facts import request_words
        from .db import ApprovalTicketItem

        def said(row):
            items = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == row.id).order_by(ApprovalTicketItem.id)).all()
            return request_words(db, row, items)['headline']
        make_values = lambda row: {'title': said(row), 'ticket': row.id, 'status': row.status, 'submitted_date': _firm_date(row.created_at).isoformat()}
    else:
        raise ValueError('Choose a record type you can see.')
    model = stmt.column_descriptions[0]['entity']
    records = db.scalars(stmt.order_by(model.id.desc()).limit(limit + 1)).all()
    if len(records) > limit:
        raise ValueError('The lookup exceeds the record limit.')
    return [{'id': row.id, 'type': base, 'project_id': getattr(row, 'project_id', None),
             'label': f'#{row.id}', 'values': make_values(row)} for row in records]
