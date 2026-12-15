"""Direct expenses post through the same approved ticket path as other ledger entries."""
from datetime import date

from sqlalchemy import func, select

from .access import can_access_project
from .chart_rules import account_is_postable
from .db import (
    AccountingEntity, ApprovalTicket, Config, Document, FinanceExpense, FinanceExpenseCategory, FinanceReversal,
    GLAccount, Party, Project, User, add_audit,
)
from .paid_through import cash_warnings, expense_source
from .security import FINANCE_WRITE

EXPENSE_FIELDS = {
    'date', 'vendor_id', 'no_vendor', 'no_vendor_name', 'paid_through_id', 'expense_account_id',
    'amount_paise', 'project_id', 'receipt_id', 'note', 'request_key', 'site_expense', 'personal_payment',
    'suggested_vendor_name', 'receipt_intake_id', 'receipt_ids', 'category_id',
    'customer_id', 'billable', 'markup_bps', 'reference_number',
    'lines', 'tax_mode', 'place_of_supply',
}
EXPENSE_EVENT = 'DIRECT_EXPENSE_POSTED'
CORRECTION_REQUIRED = {'expense_id', 'before_amount_paise', 'amount_paise', 'reason'}
# What a correction may change besides the amount and note: the rest of the expense's own create fields, and the GST
# rate of a one-line expense (tax_bps). The receipt and mark-up are carried over from the posted expense.
CORRECTION_CHANGES = ('date', 'vendor_id', 'no_vendor_name', 'paid_through_id', 'expense_account_id', 'project_id',
                      'customer_id', 'billable', 'reference_number')
CORRECTION_FIELDS = CORRECTION_REQUIRED | {'note', 'tax_bps'} | set(CORRECTION_CHANGES)
ASK_EXPENSE_REQUEST_PREFIX = 'ask-expense:'
DEFAULT_NO_VENDOR_LIMIT = 200_000


def _named_vendors(name):
    return select(Party).where(
        Party.kind == 'vendor', Party.deleted_at.is_(None),
        func.lower(func.trim(Party.name)) == name.strip().lower(),
    )


def display_values(db, data):
    result = {}
    for field, model in (('project_id', Project), ('vendor_id', Party), ('customer_id', Party), ('paid_through_id', GLAccount),
                         ('expense_account_id', GLAccount), ('receipt_id', Document), ('category_id', FinanceExpenseCategory)):
        ident = data.get(field)
        row = db.get(model, ident) if type(ident) is int else None
        if row is not None:
            result[field] = row.name
    if data.get('no_vendor') is True:
        name = data.get('no_vendor_name')
        result['vendor_id'] = 'No supplier: ' + ' '.join(name.split()) if isinstance(name, str) and name.strip() else 'No supplier'
    if data.get('suggested_vendor_name'):
        result['vendor_id'] = 'Supplier suggested below'
    if data.get('personal_payment') is True:
        result['paid_through_id'] = 'Paid personally by the staff member'
    if type(data.get('receipt_intake_id')) is int:
        result['receipt_intake_id'] = 'Photo submitted for review'
    return result


def _no_vendor_limit(db):
    setting = db.get(Config, 'expense_no_vendor_limit_paise')
    if setting and setting.value.isascii() and setting.value.isdecimal() and len(setting.value) <= 12:
        return int(setting.value)
    return DEFAULT_NO_VENDOR_LIMIT


def _unregistered_name(data):
    value = data.get('no_vendor_name')
    if data.get('no_vendor') is not True:
        if value is not None:
            raise ValueError('Enter an unregistered payee only when No supplier is selected.')
        return None
    if not isinstance(value, str) or len(value) > 120 or not value.isprintable() or len(' '.join(value.split())) < 2:
        raise ValueError('Enter who was paid when you choose No supplier.')
    return ' '.join(value.split())


def submitter(db, item):
    ticket = db.get(ApprovalTicket, item.ticket_id)
    actor = db.get(User, ticket.submitter_id) if ticket and ticket.submitter_id else None
    if actor is not None and actor.active and actor.role == 'site_engineer' and item.after_data.get('site_expense') is True:
        return actor
    if actor is None or not actor.active or actor.role not in FINANCE_WRITE:
        raise ValueError('An active member of the money team must submit this expense.')
    return actor


def _accounts(db, data, actor):
    personal = data.get('personal_payment', False)
    if type(personal) is not bool:
        raise ValueError('Choose how this expense was paid.')
    debit_id = data.get('expense_account_id')
    debit = db.get(GLAccount, debit_id) if type(debit_id) is int else None
    if personal:
        if data.get('paid_through_id') is not None:
            raise ValueError('A personal expense cannot also use a company paying account.')
        if debit is None or debit.kind != 'expense' or not account_is_postable(db, debit):
            raise ValueError('Choose an active expense account for this claim.')
        return None, debit, debit.entity_id
    source = expense_source(db, data.get('paid_through_id'), actor)
    return source, debit, source.entity_id


def validate(db, data, actor):
    from .accounting_kernel import _calendar_date, _check_dated_posting, _check_open, positive_minor, require_three_links

    if set(data) - EXPENSE_FIELDS:
        raise ValueError('Check the details on this expense.')
    source, debit, entity_id = _accounts(db, data, actor)
    if data.get('category_id') is not None:
        from .expense_categories import resolve

        category = resolve(db, entity_id, data['category_id'])
        if debit is None or category.expense_account_id != debit.id:
            raise ValueError('Use the approved expense account for the selected category.')
    day = _calendar_date(data.get('date'), 'Expense date')
    _check_dated_posting(db, entity_id, 'purchases', day, 'Expense date')
    if source is not None and source.kind == 'bank':
        _check_dated_posting(db, entity_id, 'bank', day, 'Expense date')
    _check_open(db, entity_id)

    amount = data.get('amount_paise')
    positive_minor(amount)
    vendor_id = data.get('vendor_id')
    no_vendor = data.get('no_vendor', False)
    vendor = None
    if type(no_vendor) is not bool:
        raise ValueError('Choose a supplier or select No supplier.')
    suggestion = data.get('suggested_vendor_name')
    if suggestion is not None:
        if (data.get('site_expense') is not True or vendor_id is not None or no_vendor
                or not isinstance(suggestion, str) or not 2 <= len(suggestion.strip()) <= 200
                or not suggestion.isprintable()):
            raise ValueError('Enter a supplier name, or choose an existing supplier or No supplier.')
        # The draft can validate the other links without writing a contact.
        vendor = Party(kind='vendor', name=suggestion.strip())
    elif vendor_id is None:
        if not no_vendor or amount >= _no_vendor_limit(db):
            raise ValueError('Choose a supplier. No supplier is available only for small expenses.')
    else:
        vendor = db.get(Party, vendor_id) if type(vendor_id) is int else None
        if no_vendor or vendor is None or vendor.kind != 'vendor' or vendor.deleted_at is not None:
            raise ValueError('Choose an active supplier.')
    _unregistered_name(data)
    if source is not None:
        require_three_links('finance_expense', entity_id=entity_id, party=vendor,
                            source=source, account=debit, no_vendor=no_vendor)

    project_id = data.get('project_id')
    if project_id is not None:
        project = db.get(Project, project_id) if type(project_id) is int else None
        if project is None or project.deleted_at or not can_access_project(db, actor, project_id):
            raise ValueError('Choose a project you can access.')
        from .project_links import require_project_company
        require_project_company(db, project, entity_id)
    if data.get('site_expense') is True:
        from .site_expense import validate_site

        validate_site(db, actor, data, source, debit, project_id)
    receipt_id = data.get('receipt_id')
    if data.get('receipt_ids') is not None:
        from .expense_images import validate_receipts

        validate_receipts(db, data['receipt_ids'], actor)
    if data.get('receipt_intake_id') is not None:
        from .site_expense import receipt_photo

        receipt_photo(db, data, actor)
    if receipt_id is not None:
        receipt = db.get(Document, receipt_id) if type(receipt_id) is int else None
        if receipt is None or receipt.project_id != project_id:
            raise ValueError('Choose a receipt filed with this expense’s project.')
        from .intake_documents import approved_source

        approved_source(db, receipt)
    note = data.get('note', '')
    if not isinstance(note, str) or len(note) > 400:
        raise ValueError('Keep the expense note within 400 characters.')
    if 'lines' in data:
        from .expense_lines import compute
        figures = compute(db, entity_id, data)
        if data.get('expense_account_id') != figures['lines'][0]['account_id']:
            raise ValueError('Reopen the form and try again: the first line is the expense account.')
        if source is not None and source.id in {ln['account_id'] for ln in figures['lines']}:
            raise ValueError('The Paid Through account cannot also be an expense account on this entry.')
        if figures['tax_paise'] > 0 and (vendor is None or not (vendor.gstin or '').strip()):
            # GST can be claimed only on a registered supplier's tax invoice, matched in GSTR-2B by their GSTIN.
            who = f'{vendor.name} has no GSTIN' if vendor is not None else 'No supplier is chosen'
            raise ValueError(f'{who}, so this expense cannot claim GST. Choose the supplier and add their GSTIN, '
                             'or record the expense without GST.')
        sup_state = (vendor.gstin or '').strip()[:2] if figures['tax_paise'] > 0 else ''
        if sup_state.isdigit() and figures['place_of_supply'] != sup_state:
            # The supplier's GSTIN says the state it bills from, which decides CGST + SGST or IGST.
            from .gst_states import place_label
            raise ValueError(f"{vendor.name}'s GSTIN is from {place_label(sup_state)}. Choose that as the place of supply, "
                             'so the GST is split the way their invoice charges it.')
        for ln in figures['lines'][1:]:
            if source is not None:
                require_three_links('finance_expense', entity_id=entity_id, party=vendor, source=source,
                                    account=db.get(GLAccount, ln['account_id']), no_vendor=data.get('no_vendor', False))
    elif data.get('tax_mode', 'none') != 'none' or data.get('place_of_supply'):
        raise ValueError('Add the expense account line to claim GST on an expense.')
    billable = data.get('billable', False)
    if type(billable) is not bool:
        raise ValueError('Say whether this expense is billable to a client.')
    customer_id = data.get('customer_id')
    if customer_id is not None:
        # The same client rule as invoices and quotes (BOOKS_PROJECTS_GAPS I1, I2).
        from .project_links import client_record, project_client
        if type(customer_id) is not int:
            raise ValueError('Choose an active client.')
        try:
            client_record(db, customer_id)
        except ValueError:
            raise ValueError('Choose an active client.') from None
        project = db.get(Project, data['project_id']) if type(data.get('project_id')) is int else None
        if project is not None:
            project_client(db, project, customer_id)
    if billable and customer_id is None:
        raise ValueError('Choose the client to bill this expense to.')
    markup = data.get('markup_bps', 0)
    if type(markup) is not int or not 0 <= markup <= 10_000 or (markup and not billable):
        raise ValueError('The mark-up is a percentage from 0 to 100, and only for a billable expense.')
    reference = data.get('reference_number', '')
    if not isinstance(reference, str) or len(reference) > 80 or not reference.isprintable():
        raise ValueError('Keep the invoice or reference number within 80 characters.')
    key = data.get('request_key')
    if not isinstance(key, str) or not 12 <= len(key) <= 100 or key != key.strip():
        raise ValueError('This expense needs a request reference. Open the form and try again.')
    if db.scalar(select(FinanceExpense.id).where(
        FinanceExpense.submitted_by_id == actor.id, FinanceExpense.request_key == key,
    )) is not None:
        raise ValueError('This expense has already been posted.')
    return source, debit, vendor


def warnings(db, data):
    flags = [] if data.get('receipt_id') or data.get('receipt_intake_id') or data.get('receipt_ids') else ['No receipt attached.']
    amount = data.get('amount_paise')
    account_id = data.get('expense_account_id') if data.get('personal_payment') is True else data.get('paid_through_id')
    if type(amount) is not int or amount <= 0 or type(account_id) is not int:
        return flags
    account = db.get(GLAccount, account_id)
    if not account:
        return flags
    prior = select(FinanceExpense).where(
        FinanceExpense.entity_id == account.entity_id,
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists(),
    )
    vendor_id = data.get('vendor_id')
    project_id = data.get('project_id')
    suggestion = data.get('suggested_vendor_name')
    if vendor_id is None and isinstance(suggestion, str) and type(project_id) is int:
        from .site_expense import scoped_vendors

        # A warning on the site ticket must not reveal another project's vendor.
        scoped_ids = [ident for ident, _ in scoped_vendors(db, project_id)]
        matches = db.scalars(_named_vendors(suggestion).where(Party.id.in_(scoped_ids)).limit(2)).all()
        if len(matches) == 1:
            vendor_id = matches[0].id
    day = data.get('date')
    try:
        expense_day = date.fromisoformat(day)
    except (TypeError, ValueError):
        return flags
    if type(vendor_id) is int and str(data.get('request_key', '')).startswith(ASK_EXPENSE_REQUEST_PREFIX):
        duplicates = prior.where(
            FinanceExpense.vendor_id == vendor_id, FinanceExpense.project_id == project_id,
            FinanceExpense.date == day, FinanceExpense.amount_paise == amount,
        )
        if db.scalar(select(duplicates.exists())):
            flags.append('possible_duplicate: This supplier already has an expense for the same amount, date and project.')
    if account.kind == 'cash':
        site_project = project_id if data.get('site_expense') and type(project_id) is int else None
        flags.extend(cash_warnings(db, account, vendor_id, day, amount, project_id=site_project))
    from .ticket_intelligence import SPLIT_LIMIT_PAISE, SPLIT_WINDOW_DAYS

    if type(vendor_id) is int and type(project_id) is int and amount < SPLIT_LIMIT_PAISE:
        since = date.fromordinal(max(1, expense_day.toordinal() - SPLIT_WINDOW_DAYS)).isoformat()
        recent = prior.where(FinanceExpense.vendor_id == vendor_id, FinanceExpense.project_id == project_id,
                             FinanceExpense.date.between(since, day),
                             FinanceExpense.amount_paise < SPLIT_LIMIT_PAISE).subquery()
        total = db.scalar(select(func.sum(recent.c.amount_paise))) or 0
        if total and total + amount >= SPLIT_LIMIT_PAISE:
            flags.append(f'Possible split expense. Recent small payments to this vendor total ₹{(total + amount) / 100:,.2f} with this expense.')
    return flags


def apply(db, item, approved_by, *, replacement=None):
    from .accounting_kernel import _post, require_three_links
    from .staff_reimbursements import CLAIM_EVENT, claim_account

    actor = submitter(db, item)
    data = item.after_data if replacement is None else replacement
    _, _, entity_id = _accounts(db, data, actor)
    db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == entity_id).with_for_update())
    db.info.pop('_period_locks', None)
    source, debit, vendor = validate(db, data, actor)
    receipt_id = data.get('receipt_id')
    if data.get('receipt_intake_id') is not None:
        from .intake_wiring import keep_verified_file
        from .site_expense import receipt_photo

        photo = receipt_photo(db, data, actor)
        receipt_id = keep_verified_file(db, item, photo, data['project_id'], photo.filename, approved_by).id
    if vendor is not None and vendor.id is None:
        matches = db.scalars(_named_vendors(vendor.name).limit(2)).all()
        if len(matches) > 1:
            raise ValueError('More than one supplier has this name. Ask accounts to verify the supplier before saving.')
        if matches:
            vendor = matches[0]
        else:
            db.add(vendor)
            db.flush()
            add_audit(db, 'site_expense_vendor_added', 'party', vendor.id,
                      f'Vendor approved on site expense ticket #{item.ticket_id}.', actor=approved_by)
    vendor_id = vendor.id if vendor is not None else None
    event = EXPENSE_EVENT
    if source is None:
        source = claim_account(db, entity_id, actor, item.ticket_id)
        require_three_links('finance_staff_claim', entity_id=entity_id, party=vendor, source=source,
                            account=debit, no_vendor=data.get('no_vendor', False))
        event = CLAIM_EVENT
    figures = None
    if 'lines' in data:
        from .accounting_kernel import _post_lines
        from .expense_lines import compute, journal_lines
        figures = compute(db, entity_id, data)
        journal = _post_lines(
            db, entity_id=entity_id, event_kind=event, event_key=f'expense:{item.id}',
            source_id=item.id, ticket_id=item.ticket_id, policy_version=1, supplier_id=vendor_id,
            entry_date=data['date'],
            lines=journal_lines(figures, source.id, data.get('project_id')),
        )
    else:
        journal = _post(db, entity_id=entity_id, event_kind=event, event_key=f'expense:{item.id}',
                        source_id=item.id, ticket_id=item.ticket_id, debit_account=debit.id, credit_account=source.id,
                        amount=data['amount_paise'], project_id=data.get('project_id'),
                        supplier_id=vendor_id, policy_version=1, entry_date=data['date'])
    if data.get('billable') and data.get('customer_id') is not None:
        from .project_links import adopt_client
        adopt_client(db, data.get('project_id'), data['customer_id'], getattr(approved_by, 'username', approved_by))
    row = FinanceExpense(
        id=item.id, entity_id=source.entity_id, journal_id=journal.id, date=data['date'],
        paid_through_id=source.id, expense_account_id=debit.id, vendor_id=vendor_id,
        no_vendor_name=_unregistered_name(data),
        category_id=data.get('category_id'),
        amount_paise=data['amount_paise'], project_id=data.get('project_id'), receipt_id=receipt_id,
        note=data.get('note', '').strip(), submitted_by_id=actor.id, request_key=data['request_key'],
        customer_id=data.get('customer_id'), billable=bool(data.get('billable', False)),
        markup_bps=int(data.get('markup_bps') or 0), reference_number=(data.get('reference_number') or '').strip(),
        tax_mode=figures['tax_mode'] if figures else 'none', tax_paise=figures['tax_paise'] if figures else 0,
        place_of_supply=figures['place_of_supply'] if figures else '',
    )
    db.add(row)
    db.flush()
    if item.item_type == 'finance_expense' and data.get('receipt_ids'):
        from .expense_images import link_receipts, validate_receipts

        link_receipts(db, item, row.id, validate_receipts(db, data['receipt_ids'], actor))
    if figures:
        from .db import FinanceExpenseLine
        for ln in figures['lines']:
            db.add(FinanceExpenseLine(
                expense_id=row.id, account_id=ln['account_id'], description=ln['description'],
                typed_paise=ln['typed_paise'], net_paise=ln['net_paise'],
                tax_bps=ln['tax_bps'], tax_paise=ln['tax_paise'],
            ))
    add_audit(db, 'finance_expense_posted', 'finance_expense', row.id,
              f'Approved expense from ticket #{item.ticket_id} posted to journal #{journal.id}.', actor=approved_by)
    return {'type': 'finance_expense', 'id': row.id, 'item_id': item.id, 'journal_id': journal.id}


def reversal_source(db, data):
    from .accounting_kernel import _check_dated_posting, _is_reversed, _reconciled, required_text
    from .chart_of_accounts import local_today

    if set(data) != {'expense_id', 'reason'} or type(data['expense_id']) is not int:
        raise ValueError('Choose the posted expense and enter a reason for reversing it.')
    required_text(data['reason'], 'Reason for reversal', 400)
    original = db.get(FinanceExpense, data['expense_id'])
    if original is None or _is_reversed(db, original.journal_id):
        raise ValueError('Choose an expense that is posted and available to reverse.')
    from .staff_reimbursements import active_payment

    if db.scalar(active_payment(original.id)) is not None:
        raise ValueError('Reverse the staff reimbursement before reversing this expense.')
    from .expense_billing import status_of as billing_status
    if billing_status(db, original) == 'invoiced':
        raise ValueError('Reverse the client invoice before reversing this billable expense.')
    if _reconciled(db, original.journal_id):
        raise ValueError('The expense has been matched to a bank statement. Ask accounts to review the match.')
    today = local_today()
    _check_dated_posting(db, original.entity_id, 'purchases', today, 'Reversal date')
    account = db.get(GLAccount, original.paid_through_id)
    if account.kind == 'bank':
        _check_dated_posting(db, original.entity_id, 'bank', today, 'Reversal date')
    return original


def reverse(db, item, actor):
    from .accounting_kernel import _reverse_posted

    original = reversal_source(db, item.after_data)
    db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == original.entity_id).with_for_update())
    db.info.pop('_period_locks', None)
    original = reversal_source(db, item.after_data)
    journal = _reverse_posted(db, original.journal_id, item.after_data['reason'].strip(), item.ticket_id)
    add_audit(db, 'finance_expense_reversed', 'finance_expense', original.id,
              f'Approved ticket #{item.ticket_id} reversed expense #{original.id} in journal #{journal.id}.', actor=actor)
    return {'type': 'reversing_journal', 'id': journal.id, 'item_id': item.id, 'journal_id': journal.id}


def _expense_lines(db, expense_id):
    from .db import FinanceExpenseLine
    return list(db.scalars(select(FinanceExpenseLine).where(FinanceExpenseLine.expense_id == expense_id)
                           .order_by(FinanceExpenseLine.id)))


def _one_rate(lines):
    """The GST rate of an expense: 0 without lines, the line's rate for one line, None for several lines."""
    if not lines:
        return 0
    return lines[0].tax_bps if len(lines) == 1 else None


def _carry_tax(original, replacement, old_lines, new_bps, amount, tax_changed):
    """The replacement keeps the expense's GST lines, or takes the new GST rate. The corrected amount is what was paid,
    so a rate is taken as included in it. An itemised expense (several lines) keeps its lines only at the same amount."""
    replacement.pop('tax_mode', None)
    replacement.pop('place_of_supply', None)
    if len(old_lines) > 1:
        if tax_changed:
            raise ValueError('This expense has several lines, so its GST is set line by line. Reverse it and record it again to change the GST.')
        if amount != original.amount_paise:
            raise ValueError('This expense has several lines, so its amount is set line by line. Reverse it and record it again to change the amount.')
        if replacement.get('expense_account_id') != old_lines[0].account_id:
            raise ValueError('This expense has several lines; its first line keeps its account. Reverse it and record it again to change it.')
        replacement['lines'] = [{'expense_account_id': ln.account_id, 'description': ln.description,
                                 'amount_paise': ln.typed_paise, 'tax_bps': ln.tax_bps} for ln in old_lines]
        replacement['tax_mode'] = original.tax_mode
        if original.place_of_supply:
            replacement['place_of_supply'] = original.place_of_supply
        return
    if not new_bps:
        return   # no GST: a plain expense, as Record expense posts one
    description = old_lines[0].description if old_lines else ''
    replacement['lines'] = [{'expense_account_id': replacement.get('expense_account_id'), 'description': description,
                             'amount_paise': amount, 'tax_bps': new_bps}]
    replacement['tax_mode'] = 'inclusive'
    if original.place_of_supply:
        replacement['place_of_supply'] = original.place_of_supply


def correction_details(db, data, actor):
    from .accounting_kernel import positive_minor

    if not CORRECTION_REQUIRED <= set(data) <= CORRECTION_FIELDS:
        raise ValueError('Choose the posted expense and confirm the original and corrected amounts.')
    positive_minor(data['amount_paise'])
    original = reversal_source(db, {'expense_id': data['expense_id'], 'reason': data['reason']})
    if original.project_id is not None and not can_access_project(db, actor, original.project_id):
        raise ValueError('Choose an expense you can access.')
    if type(data['before_amount_paise']) is not int or original.amount_paise != data['before_amount_paise']:
        raise ValueError('The amount does not match the posted expense. Review the original again.')
    note = data.get('note', original.note)
    changes = {key: data[key] for key in CORRECTION_CHANGES if key in data and data[key] != getattr(original, key)}
    if 'reference_number' in changes and (changes['reference_number'] or None) == (original.reference_number or None):
        changes.pop('reference_number')
    old_lines = _expense_lines(db, original.id)
    old_bps = _one_rate(old_lines)
    new_bps = data.get('tax_bps', old_bps)
    if new_bps is not None and (type(new_bps) is not int or new_bps < 0):
        raise ValueError('Choose a GST rate for the expense.')
    tax_changed = new_bps != old_bps
    if (original.amount_paise == data['amount_paise'] and isinstance(note, str) and original.note == note.strip()
            and not changes and not tax_changed):
        raise ValueError('Change the amount, date, supplier, paid through, account, customer, project, reference, tax or note of the expense first.')
    replacement = {key: getattr(original, key) for key in (
        'date', 'vendor_id', 'no_vendor_name', 'category_id', 'paid_through_id', 'expense_account_id',
        'project_id', 'receipt_id', 'note', 'tax_mode', 'place_of_supply', 'billable',
        'customer_id', 'markup_bps', 'reference_number',
    ) if hasattr(original, key) and getattr(original, key) is not None}
    from .db import FinanceExpenseLine
    stored = db.scalars(select(FinanceExpenseLine).where(FinanceExpenseLine.expense_id == original.id)
                        .order_by(FinanceExpenseLine.id)).all()
    if stored:
        if data['amount_paise'] != original.amount_paise:
            raise ValueError('An itemised GST expense keeps its amount here. Change the note, or reverse it and enter it again.')
        replacement['lines'] = [{'expense_account_id': ln.account_id, 'description': ln.description,
                                 'amount_paise': ln.typed_paise, 'tax_bps': ln.tax_bps} for ln in stored]
    paid_acct = db.get(GLAccount, original.paid_through_id) if original.paid_through_id else None
    if paid_acct is not None and paid_acct.kind in ('payable', 'liability'):
        # A staff claim: the staff payable is the claim's own, not a paying account the form chooses.
        if 'paid_through_id' in changes:
            raise ValueError('A staff claim stays a staff claim. Reverse it and record the expense again to change who paid.')
        replacement.pop('paid_through_id', None)
        replacement['personal_payment'] = True
    if 'expense_account_id' in changes:
        replacement.pop('category_id', None)   # a category names its own account; a new account leaves it
    if 'vendor_id' in changes and 'no_vendor_name' not in changes:
        replacement.pop('no_vendor_name', None)   # a supplier chosen now replaces the unregistered payee
    for key, value in changes.items():
        if value is None or value == '' or value is False:
            replacement.pop(key, None)
        else:
            replacement[key] = value
    if not replacement.get('billable'):
        replacement.pop('markup_bps', None)   # a mark-up is only for a billable expense
    _carry_tax(original, replacement, old_lines, new_bps, data['amount_paise'], tax_changed)
    replacement.update(no_vendor=replacement.get('vendor_id') is None, amount_paise=data['amount_paise'], note=note,
                       request_key=f"correct-expense:{original.id}:{data['amount_paise']}")
    validate(db, replacement, actor)
    return original, replacement


def correct(db, item, approved_by):
    from .accounting_kernel import _reverse_posted

    actor = submitter(db, item)
    original, _ = correction_details(db, item.after_data, actor)
    db.scalar(select(AccountingEntity.id).where(AccountingEntity.id == original.entity_id).with_for_update())
    db.info.pop('_period_locks', None)
    original, replacement = correction_details(db, item.after_data, actor)
    reversal = _reverse_posted(db, original.journal_id, item.after_data['reason'].strip(), item.ticket_id)
    result = apply(db, item, approved_by, replacement=replacement)
    add_audit(db, 'finance_expense_corrected', 'finance_expense', original.id,
              f'Approved ticket #{item.ticket_id} reversed expense #{original.id} and posted expense #{result["id"]}.',
              actor=approved_by)
    return {**result, 'original_expense_id': original.id, 'reversal_journal_id': reversal.id}
