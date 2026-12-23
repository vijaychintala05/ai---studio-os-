"""Resolve Ask's purchase details to existing Books references for ticket review."""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import select

from .access import can_access_project, visible_project_ids
from .chart_of_accounts import local_today
from .db import (
    AccountingPolicy, FinanceDirectBill, FinanceDirectBillLine, FinanceExpense, FinancePurchaseOrder, FinanceReversal,
    FinanceSupplierBill, Party, Project,
)
from .expense_categories import categories as active_expense_categories, resolve as resolve_category
from .expense_entry import ASK_EXPENSE_REQUEST_PREFIX, _no_vendor_limit
from .finance_helpers import parse_amount, project_data, resolve_project
from .finance_text import read_entry
from .paid_through import list_accounts
from .party_access import visible_party_ids


PO_REFERENCE = re.compile(r'\b(?:PO|purchase order)\s*(?:number\s*|no\.?\s*|#\s*)?(?P<ref>(?=[\w-]*\d)[\w-]+)', re.I)
BILL_REFERENCE = re.compile(r'\b(?:bill|invoice)\s*(?:number\s*|no\.?\s*|#\s*)?(?P<ref>(?=[\w-]*\d)[\w-]+)', re.I)
PAYMENT_REFERENCE = re.compile(r'\b(?:ref(?:erence)?|transaction)\s*[:#]?\s*(?P<ref>(?=[\w-]*\d)[\w-]+)', re.I)
BILL_REQUEST = re.compile(r'^\s*(?:(?:record|log|add)\s+)?(?:supplier|vendor)\s+bill\b', re.I)
PAYMENT_REQUEST = re.compile(r'^\s*(?:paid|pay|settled)\s+(?:against\s+)?(?:(?:supplier|vendor)\s+)?bill\b', re.I)
ORDER_REQUEST = re.compile(r'^\s*(?:(?:record|log|add)\s+)?(?:PO|purchase order)\b', re.I)
DUE_DATE = re.compile(r'\bdue\s+(?:on\s+)?(\d{4}-\d{2}-\d{2})\b', re.I)
RUPEES = r'(?:₹\s*)?\d[\d,]*(?:\.\d{1,2})?'
CORRECTION_REQUEST = re.compile(rf'^\s*correction\s*:\s*.+?\bwas\s+({RUPEES})\s*,?\s+not\s+({RUPEES})(?![\d,]|\.\d)', re.I)


def _visible_vendors(db, user):
    allowed = visible_project_ids(db, user)
    permitted = visible_party_ids(db, user, allowed)
    query = select(Party).where(Party.kind == 'vendor', Party.deleted_at.is_(None))
    if permitted is not None:
        query = query.where(Party.id.in_(permitted))
    return db.scalars(query)


def _vendor(db, user, name):
    if not isinstance(name, str) or not name.strip():
        return None
    named = name.strip().casefold()
    matches = [party for party in _visible_vendors(db, user) if party.name.casefold() == named]
    return matches[0] if len(matches) == 1 else None


def _reference(pattern, message):
    match = pattern.search(message)
    return match.group('ref') if match else None


def _paying_account(db, user, entity_id, mode, message, *, for_expense=False):
    source_kind = {
        'cash': 'cash', 'petty_cash': 'petty_cash', 'upi': 'bank',
        'bank': 'bank', 'bank_transfer': 'bank', 'cheque': 'bank',
    }.get(mode)
    if entity_id is None or source_kind is None:
        return None
    sources = [source for source in list_accounts(db, entity_id, user, for_expense=for_expense)
               if source['kind'] == source_kind]
    if len(sources) > 1:
        sources = [source for source in sources if re.search(
            r'(?<!\w)' + re.escape(source['name']) + r'(?!\w)', message, re.I,
        )]
    return sources[0]['id'] if len(sources) == 1 else None


def purchase_draft(db, user, data, message, source_id, position):
    """Convert parsed language into a new Books draft, leaving unknown values unset."""
    project = resolve_project(db, data.get('project'))
    if project is not None and not can_access_project(db, user, project.id):
        project = None
    project_id = project.id if project else None
    entity_id = project.company_id if project else None
    supplier = _vendor(db, user, data.get('vendor'))
    vendor_id = supplier.id if supplier else None
    amount = data.get('amount_paise')
    questions = []
    if project is not None and entity_id is None:
        questions.append('Set up the company in Books first.')
    if data.get('kind') == 'commitment':
        if project is None:
            questions.append('project')
        if vendor_id is None:
            questions.append('vendor')
        reference = _reference(PO_REFERENCE, message)
        if reference is None:
            questions.append('What is the purchase order number?')
        return 'finance_po', {
            'entity_id': entity_id, 'project_id': project_id, 'supplier_id': vendor_id,
            'amount_paise': amount, 'po_number': reference,
        }, questions

    policy = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == entity_id)) if entity_id else None
    paid_through = _paying_account(db, user, entity_id, data.get('payment_mode'), message, for_expense=True)
    expense_account_id = policy.expense_account_id if policy else None
    category_id = None
    raw_category = data.get('category')
    if entity_id is not None and isinstance(raw_category, str) and raw_category.strip():
        wanted = ' '.join(raw_category.split()).casefold()
        matched_cat = next(
            (row for row in active_expense_categories(db, entity_id) if row['name'].casefold() == wanted),
            None,
        )
        if matched_cat is not None:
            category_id = matched_cat['id']
            expense_account_id = matched_cat['expense_account_id']
    payee = data.get('vendor') if vendor_id is None else None
    small = type(amount) is not int or amount < _no_vendor_limit(db)
    draft = {
        'project_id': project_id, 'vendor_id': vendor_id, 'amount_paise': amount,
        'paid_through_id': paid_through, 'expense_account_id': expense_account_id,
        'date': data.get('date') or local_today().isoformat(),
        'note': what_for(data, message, category_id is not None),
        'request_key': f'{ASK_EXPENSE_REQUEST_PREFIX}{source_id}:{position}',
    }
    if category_id is not None:
        draft['category_id'] = category_id
    if small and new_payee(db, payee):
        draft.update(no_vendor=True, no_vendor_name=' '.join(payee.split())[:120])
    return 'finance_expense', draft, questions


_VAGUE = {'', 'expense', 'expenses', 'payment', 'purchase', 'purchases', 'other', 'others', 'misc', 'miscellaneous', 'general', 'cost',
          'material', 'materials', 'material purchase', 'material purchases', 'site expense', 'site expenses', 'spent', 'bill'}


def what_for(data, message='', category_saved=False):
    """What was bought: the AI's words, passing over vague ones such as "Other", then the person's own words.
    A saved category has its own line on the card, so the title comes first then."""
    order = ('title', 'category') if category_saved else ('category', 'title')
    given = [' '.join(str(data.get(key) or '').split()) for key in order]
    clear = next((words for words in given if words.casefold() not in _VAGUE), None)
    if clear is None and message:
        from .finance_text import read_entry
        clear = str(read_entry(message, [str(data.get('project') or '')] if data.get('project') else []).get('item') or '').strip().capitalize()
    return (clear or next(filter(None, given), ''))[:400]


_ANYONE = {'vendor', 'supplier', 'shop', 'unknown', 'local', 'store', 'n/a', 'na', 'none', 'someone', 'the', 'and', 'traders', 'suppliers', 'fictional'}


def new_payee(db, name):
    """True for someone who is clearly not a saved supplier: no word of the name belongs to one, even one this person cannot see."""
    if not isinstance(name, str) or not name.isprintable():
        return False
    words = {w for w in re.findall(r'\w+', name.casefold()) if len(w) > 1} - _ANYONE
    return bool(words) and not any(words & set(re.findall(r'\w+', saved.casefold()))
                                  for saved in db.scalars(select(Party.name).where(Party.kind == 'vendor', Party.deleted_at.is_(None))))


_GIVEN = re.compile(r'\b(?:gave|paid|diy[ae])\b', re.I)


def as_expense(db, extracted, message):
    """Money given to someone who is not a saved supplier, with no bill named, is an expense: they have no bill to pay."""
    data = extracted.get('data') or {}
    payee = data.get('supplier') or data.get('vendor')
    if (extracted.get('items') or data.get('invoice_number') or not _GIVEN.search(message) or re.search(r'\b(?:bill|invoice)\b', message, re.I)
            or not new_payee(db, payee)):
        return extracted
    kept = {key: data.get(key) for key in ('project', 'amount_paise', 'date', 'title', 'category', 'payment_mode')}
    return {**extracted, 'intent': 'record_cost', 'questions': [], 'data': {**kept, 'title': kept['title'] or f'Paid to {payee}', 'vendor': payee}}


def payee_note(db, data, evidence):
    """Why the payee the person named is not on this draft yet, in words that say what to do. None once somebody is chosen."""
    from .money_format import inr
    name = ((evidence or {}).get('vendor_id') or {}).get('payee')
    amount = data.get('amount_paise')
    if not name or data.get('vendor_id') is not None or data.get('no_vendor') or data.get('suggested_vendor_name') or type(amount) is not int or amount < _no_vendor_limit(db):
        return None
    return (f'{name} is not one of your suppliers. An expense of {inr(_no_vendor_limit(db))} or more needs a saved supplier: '
            'add them as a supplier, or choose one in the form.')


def payee_asks(db, user, items):
    """One tap to save the person who was paid as a new supplier together with the expense, for people who may add suppliers."""
    from .roles import INTENT_RULES
    if user.role not in INTENT_RULES['create_vendor'][0]:
        return []
    asks = []
    for item in items:
        if item.get('item_type') != 'finance_expense' or item.get('status') != 'pending' or item.get('revision') or not is_ask_expense(item.get('after') or {}):
            continue
        if payee_note(db, item['after'], item.get('field_evidence')):
            name = item['field_evidence']['vendor_id']['payee']
            asks.append({'id': f'payee-{item["id"]}', 'text': f'{name} is not a saved supplier yet.', 'field': 'suggested_vendor_name', 'item_id': item['id'],
                         'free_text': False, 'tap': True, 'choices': [{'label': f'Add {name} as a supplier', 'value': name}]})
    return asks


def clean_new_supplier(db, user, value):
    """The name for a supplier that is saved only when the expense is approved."""
    from .roles import INTENT_RULES
    name = ' '.join(str(value or '').split())
    if user.role not in INTENT_RULES['create_vendor'][0]:
        raise ValueError('Your role cannot add suppliers. Choose a saved supplier.')
    if not 2 <= len(name) <= 200 or not name.isprintable():
        raise ValueError('Enter the supplier name in 2 to 200 letters.')
    return name


def settle_payee(before, after):
    """A saved supplier, a new supplier or an unregistered payee, never two of them: whichever the person just changed wins."""
    given = {'vendor_id': after.get('vendor_id'),
             **{key: ' '.join(str(after.get(key) or '').split()) or None for key in ('suggested_vendor_name', 'no_vendor_name')}}
    filled = [key for key, value in given.items() if value is not None]
    if filled:
        chosen = next((key for key in filled if given[key] != (before or {}).get(key)), filled[-1])
        given = {key: value if key == chosen else None for key, value in given.items()}
        after['vendor_id'] = given['vendor_id']
    after.pop('no_vendor', None)
    for key in ('suggested_vendor_name', 'no_vendor_name'):
        after.pop(key, None)
        if given[key]:
            after[key] = given[key]
    if given['no_vendor_name']:
        after['no_vendor'] = True


def payee_fields(fields, data, evidence, waiting):
    """The card's supplier line and, next to it, who was paid when they are not a saved supplier."""
    name = data.get('no_vendor_name') if data.get('no_vendor') is True else None
    new = data.get('suggested_vendor_name')
    out = []
    for field in fields:
        if field['key'] in ('no_vendor', 'no_vendor_name', 'suggested_vendor_name'):
            continue
        if field['key'] == 'vendor_id' and (name or new):
            field = {**field, 'marker': 'empty'}
        elif waiting and field['key'] in _NEEDED:
            field = {**field, 'needed': True}            # it cannot be saved without this, so the card does not offer Approve yet
        out.append(field)
        if field['key'] == 'vendor_id' and new:
            out.append({'key': 'suggested_vendor_name', 'label': 'New supplier', 'hint': 'Saved as a supplier when you approve this expense',
                        'display': new, 'raw': new, 'type': 'text', 'source': None, 'near': True,
                        'marker': ((evidence or {}).get('suggested_vendor_name') or {}).get('marker') or 'guessed'})
        elif field['key'] == 'vendor_id' and (name or (waiting and field.get('raw') is None)):
            out.append({'key': 'no_vendor_name', 'label': 'Paid to', 'hint': 'Someone who is not a saved supplier, for a small expense', 'display': name or '—', 'raw': name, 'type': 'text',
                        'marker': ((evidence or {}).get('no_vendor_name') or {}).get('marker') or 'guessed' if name else 'empty',
                        'source': None, 'near': True})
    return out


_NEEDED = {'amount_paise', 'date', 'project_id', 'vendor_id', 'paid_through_id'}


def expense_card_fields(db, user, data):
    projects = select(Project).where(Project.deleted_at.is_(None), Project.company_id.is_not(None))
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        projects = projects.where(Project.id.in_(allowed))
    rows = db.scalars(projects.order_by(Project.name, Project.id)).all()
    companies = {project.company_id for project in rows if data.get('project_id') in (None, project.id)}
    sources = [source for company in sorted(companies) for source in list_accounts(db, company, user, for_expense=True)]
    return {
        'project_id': [{'label': row.name, 'value': row.id} for row in rows if row.company_id in companies],
        'vendor_id': [{'label': row.name, 'value': row.id}
                      for row in sorted(_visible_vendors(db, user), key=lambda row: (row.name.casefold(), row.id))],
        'paid_through_id': [{'label': row['name'], 'value': row['id']} for row in sources],
        'category_id': [{'label': row['name'], 'value': row['id']}
                        for company in sorted(companies) for row in active_expense_categories(db, company)],
    }


PAID_BY = (('petty_cash', r'\bpetty\s+cash\b'), ('cash', r'\bcash\b'), ('credit_card', r'\bcard\b'),
           ('bank', r'\b(?:upi|gpay|phonepe|paytm|neft|rtgs|imps|cheque|bank|transferred)\b'))


def usual_answers(db, user, data, message='', *, category_said=False):
    """What this person chose last time, for the blanks of an expense draft. Only suggestions: the card marks them
    and a person still checks and approves. Never contradicts how the message says it was paid."""
    project_id = data.get('project_id')
    project = db.get(Project, project_id) if type(project_id) is int else None
    if project is None or project.deleted_at or project.company_id is None or not can_access_project(db, user, project.id):
        return {}
    company, vendor_id = project.company_id, data.get('vendor_id')
    mine = select(FinanceExpense).where(
        FinanceExpense.entity_id == company, FinanceExpense.submitted_by_id == user.id,
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists(),
    ).order_by(FinanceExpense.id.desc()).limit(1)
    with_vendor = db.scalar(mine.where(FinanceExpense.vendor_id == vendor_id)) if type(vendor_id) is int else None
    found = {}
    if data.get('paid_through_id') is None:
        last = with_vendor or db.scalar(mine)
        said = next((kind for kind, words in PAID_BY if re.search(words, message, re.I)), None)
        account = next((row for row in list_accounts(db, company, user, for_expense=True)
                        if last is not None and row['id'] == last.paid_through_id), None)
        if account is not None and said in (None, account['kind']):
            found['paid_through_id'] = account['id']
    if data.get('category_id') is None and not category_said and with_vendor is not None and with_vendor.category_id:
        try:
            category = resolve_category(db, company, with_vendor.category_id)
        except ValueError:
            category = None                      # changed or retired since: leave it for the person
        if category is not None:
            found.update(category_id=category.id, expense_account_id=category.expense_account_id)
    return found


def suggest_usual(db, user, item, message='', *, category_said=False):
    found = usual_answers(db, user, item.after_data or {}, message, category_said=category_said)
    if found:
        item.after_data = {**(item.after_data or {}), **found}
        item.field_evidence = {**(item.field_evidence or {}),
                               **{key: {'marker': 'suggested', 'source_words': None} for key in found}}
    return found


def is_ask_expense(data):
    return str(data.get('request_key', '')).startswith(ASK_EXPENSE_REQUEST_PREFIX)


def set_expense_account(db, actor, data):
    """Resolve the approved default account after the reviewer selects a project."""
    project_id = data.get('project_id')
    project = db.get(Project, project_id) if type(project_id) is int else None
    if project is None or project.deleted_at or not can_access_project(db, actor, project.id):
        raise ValueError('Choose a project you can access.')
    if data.get('no_vendor') is not True and not data.get('suggested_vendor_name') and not any(vendor.id == data.get('vendor_id') for vendor in _visible_vendors(db, actor)):
        raise ValueError('Choose an active supplier you can access.')
    policy = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == project.company_id))
    if policy is None:
        raise ValueError('Set up the project company in Books first.')
    data['expense_account_id'] = policy.expense_account_id
    if data.get('category_id') is not None:
        # The category decides the account. One that belongs to another company, or was retired, no longer applies.
        try:
            data['expense_account_id'] = resolve_category(db, project.company_id, data['category_id']).expense_account_id
        except ValueError:
            data['category_id'] = None


def _order_by_number(db, user, number, project, supplier):
    query = select(FinancePurchaseOrder).where(FinancePurchaseOrder.po_number == number,
                                               FinancePurchaseOrder.status == 'approved')
    if project:
        query = query.where(FinancePurchaseOrder.project_id == project.id)
    if supplier:
        query = query.where(FinancePurchaseOrder.supplier_id == supplier.id)
    matches = [row for row in db.scalars(query) if can_access_project(db, user, row.project_id)]
    return matches[0] if len(matches) == 1 else None


def _payment_draft(db, user, message, source_id, slots, supplier, project):
    number = _reference(BILL_REFERENCE, message)
    reference = _reference(PAYMENT_REFERENCE, message)
    matches = []
    allowed = visible_project_ids(db, user)
    if number:
        for model in (FinanceSupplierBill, FinanceDirectBill):
            query = select(model).where(
                model.invoice_number == number, model.journal_id.is_not(None),
                ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == model.journal_id).exists(),
            )
            if supplier:
                query = query.where(model.supplier_id == supplier.id)
            if model is FinanceSupplierBill:
                query = query.join(FinancePurchaseOrder, FinanceSupplierBill.po_id == FinancePurchaseOrder.id)
                if project:
                    query = query.where(FinancePurchaseOrder.project_id == project.id)
                if allowed is not None:
                    query = query.where(FinancePurchaseOrder.project_id.in_(allowed))
            else:
                lines = select(FinanceDirectBillLine.id).where(FinanceDirectBillLine.bill_id == model.id)
                if project:
                    query = query.where(lines.where(FinanceDirectBillLine.project_id == project.id).exists())
                if allowed is not None:
                    query = query.where(~lines.where(~FinanceDirectBillLine.project_id.in_(allowed)).exists(),
                                        lines.where(FinanceDirectBillLine.project_id.in_(allowed)).exists())
            matches.extend(db.scalars(query))
    if len(matches) != 1:
        return None, None, ['Which posted bill does the payment belong to?']
    bill = matches[0]
    paying_account = _paying_account(db, user, bill.entity_id, slots.get('settlement'), message)
    data = {'bill_id': bill.id, 'amount_paise': slots.get('amount'), 'paid_through_id': paying_account,
            'payment_reference': reference, 'payment_date': slots.get('date') or local_today().isoformat(),
            'idempotency_key': f'ask-payment:{source_id}'}
    questions = [question for field, question in (
        ('amount_paise', 'What was the payment amount?'),
        ('paid_through_id', 'Which account paid the bill?'),
        ('payment_reference', 'What is the payment reference?'),
    ) if data[field] is None]
    kind = 'finance_direct_bill_payment' if isinstance(bill, FinanceDirectBill) else 'finance_payment'
    return kind, data, questions


def _correction_draft(db, user, message, match, supplier, project):
    if supplier is None:
        return None, None, ['Which supplier’s posted expense should be corrected?']
    try:
        new_amount, original_amount = map(parse_amount, match.groups())
    except ValueError as error:
        return None, None, [str(error)]
    query = select(FinanceExpense).where(
        FinanceExpense.vendor_id == supplier.id, FinanceExpense.amount_paise == original_amount,
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists(),
    )
    if project:
        query = query.where(FinanceExpense.project_id == project.id)
    allowed = visible_project_ids(db, user)
    if allowed is not None:
        query = query.where(FinanceExpense.project_id.in_(allowed))
    matches = db.scalars(query.limit(2)).all()
    if len(matches) != 1:
        return None, None, ['I could not identify one posted expense. Open Books to choose it before correcting it.']
    return 'finance_correct_expense', {
        'expense_id': matches[0].id, 'before_amount_paise': original_amount,
        'amount_paise': new_amount, 'reason': message.strip()[:400], 'note': matches[0].note,
    }, []


def supplier_document_draft(db, user, message, source_id):
    """Keep explicit bill, payment and PO requests out of the generic chat parser."""
    payment = PAYMENT_REQUEST.match(message)
    bill = BILL_REQUEST.match(message)
    order = ORDER_REQUEST.match(message)
    correction = CORRECTION_REQUEST.match(message)
    if not (payment or bill or order or correction):
        return None
    from .security import FINANCE_WRITE

    if user.role not in FINANCE_WRITE:
        return None, None, ['Ask accounts to record this in Books.']
    projects = project_data(db, visible_project_ids(db, user), include_money=False)
    text_for_amount = message
    for pattern in (PO_REFERENCE, BILL_REFERENCE, PAYMENT_REFERENCE, DUE_DATE):
        text_for_amount = pattern.sub(' ', text_for_amount)
    slots = read_entry(text_for_amount, [project['name'] for project in projects], local_today())
    project = resolve_project(db, slots.get('project'))
    suppliers = [party for party in _visible_vendors(db, user) if re.search(
        r'(?<!\w)' + re.escape(party.name) + r'(?!\w)', message, re.I,
    )]
    supplier = suppliers[0] if len(suppliers) == 1 else None
    if correction:
        return _correction_draft(db, user, message, correction, supplier, project)
    if payment:
        return _payment_draft(db, user, message, source_id, slots, supplier, project)
    amount = slots.get('amount')
    if order:
        return purchase_draft(db, user, {
            'project': project.id if project else None, 'vendor': supplier.name if supplier else None,
            'kind': 'commitment', 'amount_paise': amount,
        }, message, source_id, 0)

    number = _reference(BILL_REFERENCE, message)
    due_match = DUE_DATE.search(message)
    bill_date = slots.get('date')
    try:
        due_date = date.fromisoformat(due_match.group(1)) if due_match else None
    except ValueError:
        due_date = None
    terms = (due_date - date.fromisoformat(bill_date)).days if due_date and bill_date else None
    due_date = due_date.isoformat() if due_date else None
    data = {'invoice_number': number, 'bill_date': bill_date, 'due_date': due_date,
            'payment_terms_days': terms, 'amount_paise': amount}
    questions = [question for field, question in (
        ('invoice_number', 'What is the supplier invoice number?'), ('bill_date', 'What is the bill date?'),
        ('due_date', 'When is the bill due?'), ('amount_paise', 'What is the bill total?'),
    ) if data[field] is None]
    order_number = _reference(PO_REFERENCE, message)
    if order_number:
        purchase_order = _order_by_number(db, user, order_number, project, supplier)
        if purchase_order is None:
            questions.append('Which approved purchase order does this bill belong to?')
        return 'finance_bill', {**data, 'po_id': purchase_order.id if purchase_order else None}, questions
    entity_id = project.company_id if project else None
    policy = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == entity_id)) if entity_id else None
    if project is None:
        questions.append('Which project is this bill for?')
    if supplier is None:
        questions.append('Which supplier sent the bill?')
    return 'finance_direct_bill', {
        **data, 'entity_id': entity_id, 'supplier_id': supplier.id if supplier else None,
        'request_key': f'ask-direct-bill:{source_id}', 'lines': [{
            'project_id': project.id if project else None, 'account_id': policy.expense_account_id if policy else None,
            'amount_paise': amount,
        }],
    }, questions
