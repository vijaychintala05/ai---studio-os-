"""v0.9.14: text entries in the chat. A sentence becomes a DRAFT journal entry (plus a
suggested account when none fits), shown on the chat card with the accounts chosen and
why; a person can change any value or account; approving the ticket posts it.

Nothing here writes to the ledger. Posting happens only in chart_of_accounts.apply,
called by the ticket commit after approval.
"""
from __future__ import annotations
import json
import re
from datetime import timedelta
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .db import (ApprovalTicket, ApprovalTicketItem, ChatSession, FinanceStandardInstall, FinanceTextEntry, GLAccount,
                 Project, add_audit, now)
from . import chart_of_accounts as coa
from . import finance_text as T

PO_WORDS = re.compile(r'^\s*(?:please\s+)?(?:raise|create|new|make|propose|issue|place|draft)\s+(?:an?\s+)?(?:new\s+)?(?:purchase order|po)\b', re.I)
PO_NUMBER = re.compile(r'\b(?:po|purchase order)\s*(?:number|no\.?|#)\s*:?\s*([A-Za-z0-9][\w/-]*)', re.I)
PAY_WORDS = re.compile(r'^\s*(?:please\s+)?(?:pay|paid|payment|make (?:a )?payment|record (?:a )?payment)\b', re.I)
PAY_REFERENCE = re.compile(r'\b(?:ref(?:erence)?|utr|cheque(?:\s*(?:no|number))?)\s*(?:no\.?|number|#)?\s*:?\s*([A-Za-z0-9][\w/-]*)', re.I)
UNREGISTERED_PAYEE = re.compile(r'(?:;\s*)?\bno (?:vendor|supplier)\s*:\s*(?P<name>[^\r\n;]+)\s*$', re.I)


ASSUMED_CASH = 'Settlement not stated; assumed cash'     # finance_text.plan says so; the chat asks instead
KAL_MARK = {'marker': 'guessed', 'source_words': 'kal'}     # the card asks which day it was (chat_forms.day_asks)


# ------------------------------------------------------------------ from a sentence to drafts

def _usual_settlement(db: Session, user, entity_id: int):
    """'cash' or 'bank', the way this person's last expense was paid. None when there is no earlier one to go by."""
    from .db import FinanceExpense, FinanceReversal, FinanceTextEntry, GLAccount, GLJournal
    last = db.execute(select(FinanceExpense.id, GLAccount.kind, GLJournal.id).join(GLAccount, GLAccount.id == FinanceExpense.paid_through_id)
                      .join(GLJournal, GLJournal.id == FinanceExpense.journal_id)
                      .where(FinanceExpense.entity_id == entity_id, FinanceExpense.submitted_by_id == user.id,
                             FinanceExpense.journal_id.not_in(select(FinanceReversal.original_journal_id)))
                      .order_by(FinanceExpense.id.desc()).limit(1)).first()
    typed = db.execute(select(FinanceTextEntry.slots, FinanceTextEntry.journal_id)
                       .join(ApprovalTicket, ApprovalTicket.id == FinanceTextEntry.ticket_id)
                       .where(FinanceTextEntry.entity_id == entity_id, ApprovalTicket.submitter_id == user.id,
                              FinanceTextEntry.journal_id.is_not(None),
                              FinanceTextEntry.journal_id.not_in(select(FinanceReversal.original_journal_id)))
                       .order_by(FinanceTextEntry.id.desc()).limit(20)).all()
    found = [(last[2], last[1])] if last else []
    found += [(journal, slots.get('settlement')) for slots, journal in typed if (slots or {}).get('settlement')][:1]
    kind = max(found)[1] if found else None
    return kind if kind in ('cash', 'bank') else None



def _company(db: Session):
    from .db import AccountingPolicy
    ids = {x for (x,) in db.execute(select(FinanceStandardInstall.entity_id)).all()}
    ids |= {x for (x,) in db.execute(select(AccountingPolicy.entity_id)).all()}
    return sorted(ids)


def chat_turn(db: Session, session, user, original, msg: str, part: int = 0):
    """None when the message is not a money sentence for the books. ``part``: one of several costs in the same message."""
    from .security import FINANCE_WRITE
    from .access import visible_project_ids, filter_projects
    if user.role not in FINANCE_WRITE:
        return None
    companies = _company(db)
    if not companies:
        return None
    ticket = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == session.id))
    open_ticket = ticket is not None and ticket.status not in ('committed', 'reversed')
    if len(companies) > 1:
        return None   # several companies: entries are made from the Ledger screen, where the company is chosen
    entity_id = companies[0]
    from .main import project_data
    allowed = visible_project_ids(db, user)
    projects = filter_projects(project_data(db), allowed)
    entry_text = UNREGISTERED_PAYEE.sub('', msg).strip()
    slots = T.read_entry(entry_text, [p['name'] for p in projects], coa.local_today())
    if PO_WORDS.match(msg):
        return _purchase_order_chat(db, session, original, msg, entity_id, slots, projects)
    if PAY_WORDS.match(msg):
        paid = _bill_payment_chat(db, session, user, original, msg, entity_id, slots)
        if paid is not None:
            return paid
    recipes = {r.key: r for r in coa.recipes(db, entity_id)}
    if not recipes:
        return None
    spends = several_spends(msg, [p['name'] for p in projects]) if not part and 'expense' in recipes else []
    if spends is None:
        return {'reply_only': 'Please say how each expense was paid and on which day, or send each expense separately. I have not drafted these expenses.'}
    definitions = [r.definition for r in recipes.values()]
    if spends and all((T.choose_recipe(definitions, one, T.read_entry(one, [], coa.local_today())) or {}).get('key') == 'expense' for one in spends):
        place = f' for {slots["project"]}' if slots.get('project') else ''
        made = [chat_turn(db, session, user, original, one + place, number) for number, one in enumerate(spends, 1)]
        first = made[0]['item']
        return {'text': summary(db, first), 'item': first}
    chosen = T.choose_recipe([r.definition for r in recipes.values()], msg, slots)
    if 'expense' in recipes and re.match(r'^\s*record (?:an? )?expense\b', msg, re.I):
        chosen = recipes['expense'].definition
    if chosen is None or type(slots.get('amount')) is not int:
        # not a new entry: perhaps the answer to the card's question ("Sri Ram Traders", "18%")
        return _typed_answer(db, user, ticket, msg) if open_ticket else None
    evidence = slots.pop('evidence', {})
    project = slots.pop('project', None)
    project_id = next((p['id'] for p in projects if p['name'] == project), None)
    usual = None
    if chosen['key'] == 'expense':
        direct = None if part else _direct_expense_chat(db, session, user, original, msg, entity_id, slots, project_id)
        if direct is not None:
            if direct.get('item') is not None and evidence.get('date') == 'kal':
                direct['item'].field_evidence = {**(direct['item'].field_evidence or {}), 'date': KAL_MARK}
                db.commit()
            return direct
        if not slots.get('settlement'):
            usual = _usual_settlement(db, user, entity_id)
            if usual:
                slots['settlement'] = usual
    data = {'entity_id': entity_id, 'recipe': chosen['key'], 'slots': {k: v for k, v in slots.items() if k in T.SLOT_NAMES},
            'accounts': {}, 'project_id': project_id, 'idempotency_key': (f'text:{session.id}:{original.id}' + (f':{part}' if part else ''))[:120]}
    item = draft(db, session, data, original.id)
    marks = dict(item.field_evidence or {})
    for name, words in evidence.items():
        if name == 'project':
            marks['project_id'] = {'marker': 'sourced', 'source_words': str(words)[:200]}
        else:
            marks['slots.' + name] = {'marker': 'sourced', 'source_words': str(words)[:200]}
    if evidence.get('date') == 'kal':
        marks['slots.date'] = KAL_MARK
    if usual:
        marks['slots.settlement'] = {'marker': 'suggested', 'source_words': None}
    item.field_evidence = marks
    db.commit()
    return {'text': summary(db, item), 'item': item}


def _vendor_in(db: Session, msg: str):
    """Return the registered vendor whose name appears in the sentence (longest match wins)."""
    from .db import Party
    low = msg.casefold()
    names = sorted(db.scalars(select(Party).where(Party.kind == 'vendor', Party.deleted_at.is_(None))).all(), key=lambda p: -len(p.name))
    return next((p for p in names if p.name.casefold() in low), None)


def _purchase_order_chat(db: Session, session, original, msg: str, entity_id: int, slots: dict, projects: list[dict]):
    """Start a Books purchase order draft (finance_po) from a plain-English chat message."""
    from .chat_forms import next_po_number
    from .tickets import add_proposal
    vendor = _vendor_in(db, msg)
    project = slots.get('project')
    number = PO_NUMBER.search(msg)
    data = {'entity_id': entity_id, 'po_number': number.group(1) if number else next_po_number(db, entity_id)}
    if vendor:
        data['supplier_id'] = vendor.id
    project_id = next((p['id'] for p in projects if p['name'] == project), None)
    if project_id:
        data['project_id'] = project_id
    if type(slots.get('amount')) is int:
        data['amount_paise'] = slots['amount']
    _, item = add_proposal(db, session, 'finance_po', data, original.id, provider='rules')
    if not number:
        item.field_evidence = {**(item.field_evidence or {}), 'po_number': {'marker': 'guessed', 'source_words': 'the next free number'}}
    db.commit()
    return {
        'text': 'I started the purchase order. Open the form to fill in what is missing, or tell me, for example “vendor Fictional Tile House, project Villa 35, amount 21000”.',
        'item': item,
    }


def _bill_payment_chat(db: Session, session, user, original, msg: str, entity_id: int, slots: dict):
    """Start a Books supplier bill payment draft when the named vendor has an unpaid bill."""
    from .chat_forms import open_bills
    from .paid_through import list_accounts
    from .tickets import add_proposal
    vendor = _vendor_in(db, msg)
    if vendor is None:
        return None
    direct = [b for b in open_bills(db, entity_id, True) if b['supplier_id'] == vendor.id]
    against_po = [b for b in open_bills(db, entity_id, False) if b['supplier_id'] == vendor.id]
    if not direct and not against_po:
        return None
    use_direct = bool(direct)
    bills = direct if use_direct else against_po
    data = {
        'payment_date': slots.get('date') or coa.local_today().isoformat(),
        'idempotency_key': f'chat-pay:{session.id}:{original.id}'[:120],
    }
    if len(bills) == 1:
        data['bill_id'] = bills[0]['id']
    amount = slots.get('amount') if type(slots.get('amount')) is int else (bills[0]['owed_paise'] if len(bills) == 1 else None)
    if amount:
        data['amount_paise'] = amount
    kind = 'bank' if re.search(r'\b(?:bank|upi|neft|rtgs|imps|transfer|cheque)\b', msg, re.I) else 'cash' if re.search(r'\bcash\b', msg, re.I) else None
    paying = [a for a in list_accounts(db, entity_id, user) if kind and a.get('kind') == kind]
    if len(paying) == 1:
        data['paid_through_id'] = paying[0]['id']
    ref = PAY_REFERENCE.search(msg)
    if ref:
        data['payment_reference'] = ref.group(1)
    _, item = add_proposal(db, session, 'finance_direct_bill_payment' if use_direct else 'finance_payment', data, original.id, provider='rules')
    db.commit()
    more = f' {vendor.name} has {len(bills)} unpaid bills: choose the one you are paying below.' if len(bills) > 1 else ''
    return {
        'text': f'I started the payment to {vendor.name}.{more} Check the amount, account and reference, or tell me, for example “paid through cash, reference UTR123”.',
        'item': item,
    }


def _direct_expense_chat(db, session, user, original, message, entity_id, slots, project_id):
    from .db import Party
    from .expense_categories import categories as expense_categories
    from .expense_entry import validate
    from .paid_through import list_accounts
    from .tickets import add_proposal

    explicit = bool(re.match(r'^\s*record (?:an? )?expense\b', message, re.I))
    if slots.get('gst_rate') or slots.get('gst_amount') or slots.get('gst_mode') in ('included', 'extra'):
        return {'reply_only': 'Ask accounts to review the tax details for this expense.'} if explicit else None
    account_name = ' '.join(str(slots.get('item') or '').split()).casefold()
    category = next((row for row in expense_categories(db, entity_id) if row['name'].casefold() == account_name), None)
    expense_accounts = [row for row in coa.chart_rows(db, entity_id).values() if row['kind'] == 'expense' and row['postable']
                  and account_name in {str(name).casefold() for name in [row['name'], *row['aliases']]}]
    source_kind = 'petty_cash' if re.search(r'\bpetty cash\b', message, re.I) else slots.get('settlement')
    paying = [row for row in list_accounts(db, entity_id, user, for_expense=True) if row['kind'] == source_kind]
    if len(paying) > 1:
        paying = [row for row in paying if re.search(r'(?<!\w)' + re.escape(row['name']) + r'(?!\w)', message, re.I)]
    vendor_name = slots.get('to_party') or slots.get('from_party')
    vendors = list(db.scalars(select(Party.id).where(
        Party.kind == 'vendor', Party.deleted_at.is_(None), func.lower(Party.name) == vendor_name.lower(),
    ).limit(2))) if vendor_name else []
    unregistered = UNREGISTERED_PAYEE.search(message)
    no_vendor = unregistered is not None
    suggested = False
    if not source_kind and not explicit and len(vendors) == 1:
        # Nothing said about how it was paid: offer the account this person used last time, marked for checking.
        from .books_chat import usual_answers
        usual = usual_answers(db, user, {'project_id': project_id, 'vendor_id': vendors[0]}, message).get('paid_through_id')
        paying = [row for row in list_accounts(db, entity_id, user, for_expense=True) if row['id'] == usual]
        suggested = bool(paying)
    if re.search(r'\bno (?:vendor|supplier)\b', message, re.I) and not no_vendor:
        return {'reply_only': 'Say who was paid at the end, for example: No supplier: Fictional tea stall.'}
    if no_vendor and vendors:
        return {'reply_only': 'Choose either the registered supplier or name the unregistered payee.'}
    if (category is None and len(expense_accounts) != 1) or len(paying) != 1 or (len(vendors) != 1 and not no_vendor):
        if re.search(r'\bbillable\b', message, re.I):
            return {'reply_only': 'To record a billable expense with client and mark-up, use Money → Expenses → Record expense so you can choose the expense account, client, mark-up %, and paying account.'}
        if explicit:
            return {'reply_only': 'Use Record expense in Books to choose an expense account, supplier and paying account.'}
        return None  # Pre-cutover text entries still use their existing recipe.
    data = {'date': slots.get('date') or coa.local_today().isoformat(),
            'paid_through_id': paying[0]['id'],
            'expense_account_id': category['expense_account_id'] if category else expense_accounts[0]['id'],
            'vendor_id': vendors[0] if vendors else None, 'no_vendor': no_vendor,
            'amount_paise': slots['amount'], 'project_id': project_id, 'request_key': f'chat-expense:{original.id}'}
    if unregistered:
        data['no_vendor_name'] = unregistered.group('name').strip()
    if category:
        data['category_id'] = category['id']
    if slots.get('item'):
        data['note'] = str(slots['item'])[:400].capitalize()
    try:
        validate(db, data, user)
    except ValueError as ex:
        return {'reply_only': str(ex)}
    _, item = add_proposal(db, session, 'finance_expense', data, original.id, provider='rules')
    if suggested:
        item.field_evidence = {**(item.field_evidence or {}), 'paid_through_id': {'marker': 'suggested', 'source_words': None}}
    db.commit()
    return {'text': 'I drafted the expense. Review the supplier, paying account and amount before approving.', 'item': item}


def draft(db: Session, session, data: dict, source_message_id: int, keep=None):
    """Create (or rework) the entry draft and any new-account suggestions it needs."""
    from .tickets import add_proposal
    ticket = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == session.id))
    worked = coa.plan_entry(db, data, ticket.id if ticket else None)
    plan, rec = worked['plan'], worked['recipe']
    data = {**data, 'slots': worked['slots'], 'accounts': dict(data.get('accounts') or {})}
    tokens = {}
    rows = coa.chart_rows(db, data['entity_id'])
    from .db import Party
    existing_names = {n.casefold() for (n,) in db.execute(select(Party.name).where(Party.deleted_at.is_(None))).all() if n}
    existing_names |= {n.casefold() for (n,) in db.execute(select(Project.name).where(Project.deleted_at.is_(None))).all() if n}
    for index, sug in enumerate(plan['suggestions']):
        group = coa.group_by_code(rows, sug['parent_code'])
        if group is None:
            continue
        # A saved supplier or client still needs its own account: it is made under the contact, which the approval links.
        if sug.get('role') != 'party' and str(sug.get('name') or '').strip().casefold() in existing_names:
            continue
        details = {'entity_id': data['entity_id'], 'name': sug['name'][:180], 'parent_id': group['id'],
                   'aliases': [sug['phrase'][:60]] if sug['phrase'].casefold() != sug['name'].casefold() else [],
                   'why': (f'No account found for "{sug["phrase"]}".' + (f' Closest: {", ".join(sug["near"])}.' if sug['near'] else ''))[:400]}
        ticket, item = add_proposal(db, session, 'finance_open_account', details, source_message_id, provider='rules')
        item.flags = ['New account suggested']
        tokens[index] = f'@item:{item.id}'
    for line in plan['lines']:
        slot = line.get('slot')
        if not slot:
            continue
        account = line['account']
        if isinstance(account, dict):
            account = tokens.get(account['suggestion'])
        if account is not None:
            data['accounts'][slot] = account
    used = {l.get('slot') for l in plan['lines']}
    data['accounts'] = {k: v for k, v in data['accounts'].items() if k in used}   # only accounts this entry uses
    if keep is not None:
        keep.after_data = data
        item = keep
    else:
        ticket, item = add_proposal(db, session, 'finance_text_entry', data, source_message_id, provider='rules')
    item.flags = _flags(db, data, plan, rec)
    db.flush()
    _drop_unused(db, item.ticket_id)
    return item


def _flags(db: Session, data: dict, plan: dict, rec) -> list[str]:
    from . import finance_review
    return finance_review.flags(db,data,plan=plan,recipe=rec)


def _drop_unused(db: Session, ticket_id: int) -> None:
    items = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket_id)).all()
    used = json.dumps([i.after_data for i in items if i.item_type == 'finance_text_entry' and i.status != 'rejected'], default=str)
    for i in items:
        if i.item_type == 'finance_open_account' and i.status == 'pending' and 'New account suggested' in (i.flags or []) \
                and f'"@item:{i.id}"' not in used:
            i.status, i.review_note = 'rejected', 'No longer needed after the entry was changed'


# ------------------------------------------------------------------ changing a draft

PARTY_SLOTS = ('from_party', 'to_party')


def change(db: Session, user, ticket, item, changes: dict, how='edited', said=None, note=''):
    """Apply typed or tapped changes (slots.x, accounts.x, project_id) to an entry draft."""
    from .main import check_proposal_access, _lock_chat_draft
    from .tickets import log_decision, item_changes
    if item.item_type != 'finance_text_entry':
        raise ValueError('That draft cannot be changed this way')
    old = json.loads(json.dumps(item.after_data or {}))
    data = json.loads(json.dumps(old))
    rec = coa.recipe(db, data['entity_id'], data['recipe'])
    if rec is None:
        raise ValueError('This kind of entry is no longer set up for the company')
    for field, value in changes.items():
        group, _, name = str(field).partition('.')
        if field == 'project_id':
            if value in (None, '', 'none'):
                data['project_id'] = None
            else:
                project = _project(db, value)
                if project is None:
                    raise ValueError('Project not found')
                data['project_id'] = project.id
        elif group == 'slots' and name:
            if name not in T.SLOT_NAMES or name in ('party', 'project'):
                raise ValueError('That detail does not apply to this entry')
            value = coa.coerce_slot(name, value)
            if value is None:
                data['slots'].pop(name, None)
            else:
                data['slots'][name] = value
            if name == 'item':
                data['accounts'].pop('item', None)
            if name in PARTY_SLOTS:
                data['accounts'].pop('party', None)
            if name == 'bank':
                data['accounts'].pop('bank', None)
        elif group == 'accounts' and name in ('item', 'party', 'bank'):
            choices = {str(c['id']): c['id'] for c in coa.candidates_for(db, data['entity_id'], rec.definition, name, item.ticket_id)}
            if str(value) not in choices:
                raise ValueError('Choose one of the accounts offered for this entry')
            data['accounts'][name] = choices[str(value)]
            if name == 'item' and not data['slots'].get('item'):
                # a recipe only consults a chosen account when there are words to look up
                data['slots']['item'] = next(c['name'] for c in coa.candidates_for(db, data['entity_id'], rec.definition, name, item.ticket_id)
                                             if c['id'] == choices[str(value)]).replace(' (new)', '')
        else:
            raise ValueError('That detail does not apply to this entry')
    check_proposal_access(db, user, 'finance_text_entry', data)
    session = db.get(ChatSession, ticket.session_id)
    _lock_chat_draft(db, item)
    draft(db, session, data, item.source_message_id, keep=item)
    if item.after_data != old:
        item.last_edited_by = user.id
    marks = dict(item.field_evidence or {})
    for field in changes:
        marks[field] = {'marker': how, 'source_words': said, 'previous': _get(old, field)}
    item.field_evidence = marks
    item.status, item.decided_by, item.review_note = 'pending', None, note
    if how == 'edited':
        item.flags = list(item.flags or []) + ['Edited by reviewer; requires reapproval']
        ticket.status = 'in_review'
    add_audit(db, 'edit_ticket_item', 'ticket_item', item.id,
              f'Ticket #{ticket.id} entry draft changed ({", ".join(changes)}). Previous: {json.dumps(old, ensure_ascii=False, default=str)[:240]}',
              actor=user.username)
    lines = item_changes(db, 'finance_text_entry', old, item.after_data)
    if lines:
        log_decision(db, ticket, user, ('answered' if how == 'answered' else 'edited') + ' the entry: ' + '; '.join(lines))


def _get(d, field):
    group, _, name = field.partition('.')
    return (d.get(group) or {}).get(name) if name else d.get(field)


def _project(db: Session, value):
    if type(value) is int:
        return db.get(Project, value)
    return next((p for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()
                 if p.name.casefold() == str(value).strip().casefold()), None)


def edit(db: Session, user, ticket, item, after: dict, note: str):
    """The Details screen's edit: the whole new draft. Only values can change, never the kind."""
    from .tickets import log_decision, item_changes
    old = item.after_data or {}
    if item.item_type == 'finance_text_entry':
        if any(after.get(k) != old.get(k) for k in ('entity_id', 'recipe', 'idempotency_key')):
            raise ValueError('The company and kind of entry cannot be changed; choose "Not now" and enter it again')
        changes = {}
        for name in set(old.get('slots') or {}) | set(after.get('slots') or {}):
            if (old.get('slots') or {}).get(name) != (after.get('slots') or {}).get(name):
                changes['slots.' + name] = (after.get('slots') or {}).get(name)
        for name in set(old.get('accounts') or {}) | set(after.get('accounts') or {}):
            if (old.get('accounts') or {}).get(name) != (after.get('accounts') or {}).get(name) and name in (after.get('accounts') or {}):
                changes['accounts.' + name] = after['accounts'][name]
        if after.get('project_id') != old.get('project_id'):
            changes['project_id'] = after.get('project_id')
        if not changes:
            plan = coa.plan_entry(db, old, ticket.id)['plan']
            if all(line.get('slot') is None or line['slot'] in (old.get('accounts') or {}) for line in plan['lines']):
                return                       # nothing to save; a draft still without an account is worked out again below
        # A new name clears the account chosen for the old one, so the details go first and a chosen account last.
        changes = dict(sorted(changes.items(), key=lambda pair: pair[0].startswith('accounts.')))
        change(db, user, ticket, item, changes, note=note)
        return
    if item.item_type == 'finance_open_account':
        if after.get('entity_id') != old.get('entity_id'):
            raise ValueError('The company cannot be changed')
        new = {k: v for k, v in after.items() if k in coa.CHART_FIELDS['finance_open_account']}
        coa.validate(db, 'finance_open_account', new, item.ticket_id)
        item.after_data = new
        if new != old:
            item.last_edited_by = user.id
        item.status, item.decided_by, item.review_note = 'pending', None, note
        item.flags = list(dict.fromkeys(list(item.flags or []) + ['Edited by reviewer; requires reapproval']))
        ticket.status = 'in_review'
        add_audit(db, 'edit_ticket_item', 'ticket_item', item.id, f'Ticket #{ticket.id} new account draft edited', actor=user.username)
        lines = item_changes(db, 'finance_open_account', old, new)
        if lines:
            log_decision(db, ticket, user, 'edited the new account: ' + '; '.join(lines))
        return
    raise ValueError('This is installed or reversed as it is. Choose "Not now" to leave it out.')


def _typed_answer(db: Session, user, ticket, msg: str):
    """A short reply to the card's question ("Sri Ram Traders", "18%") fills that detail."""
    if len(msg) > 120 or msg.strip().casefold() in ('cancel', 'discard', 'stop', 'yes', 'no', 'ok', 'save', 'approve', 'confirm'):
        return None
    for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket.id,
                                                            ApprovalTicketItem.item_type == 'finance_text_entry',
                                                            ApprovalTicketItem.status == 'pending').order_by(ApprovalTicketItem.id.desc())).all():
        rec = coa.recipe(db, item.after_data['entity_id'], item.after_data['recipe'])
        try:
            missing = coa.plan_entry(db, item.after_data, ticket.id)['plan']['missing']
        except ValueError:
            continue
        for name in missing:
            slot = {'party': coa._party_slot(rec.definition), 'amount': 'amount', 'item': 'item', 'gst_rate': 'gst_rate'}.get(name)
            if slot is None:
                continue
            value = msg.strip().rstrip('.')
            if slot == 'gst_rate':
                value = value.replace('%', '').strip()
            try:
                change(db, user, ticket, item, {'slots.' + slot: value}, how='sourced', said=msg[:200])
            except ValueError:
                return None
            db.commit()
            return {'text': summary(db, item), 'item': item}
    return None


# ------------------------------------------------------------------ the card

def fill(db: Session, item: dict) -> None:
    after, marks = item.get('after') or {}, item.get('field_evidence') or {}
    warnings=' '.join(str(f).casefold()for f in item.get('flags')or[])
    item['needs_confirmation']=(['duplicate']if'possible_duplicate'in warnings else[])+(['amount']if any(word in warnings for word in ('unusually_high_amount','amount_from_file'))else[])
    typ = item['item_type']
    if typ == 'finance_account_alias':
        account=db.get(GLAccount,after.get('account_id'))if type(after.get('account_id'))is int else None
        item.update(title='Account wording',line='Use '+str(after.get('alias',''))+' for '+(account.name if account else 'account'),
            fields=[{'key':key,'label':label,'display':str(value or '—'),'raw':value,'marker':'sourced','locked':True}
                for key,label,value in [('account_id','Existing account',account.name if account else None),('alias','Other wording',after.get('alias')),('why','Reason',after.get('why'))]],
            notes=['Adds approved wording; keeps the account and all historical postings unchanged.'])
        _problems(db,item);return
    if typ == 'finance_opening_balances':
        item.update(title='Opening trial balance',line='Opening balances as of '+str(after.get('as_of','')),fields=[],notes=['Opening balances stand once; to correct them, reverse this journal and enter them again. Accountant review required.'])
        try:
            item['journal']=[{'side':'Dr' if x['side']=='debit' else 'Cr','account':x['account'],'amount':coa.inr(x['amount_paise']),'new':False,'adjustment':bool(x.get('adjustment'))}for x in coa.opening_plan(db,after)] if item.get('status')=='pending' else []
            if any(x.get('adjustment') for x in item['journal']):item['notes'].append('The line marked as an adjustment is added for you so the books balance: it is the difference between what you entered on each side. Ask your accountant to clear it.')
        except ValueError as ex:item['problems']=[str(ex)];return
        _problems(db,item)
        return
    if typ == 'finance_install_chart':
        try:
            std, _ = coa.standard_file(after.get('standard'))
        except ValueError as ex:
            item.update(title='Chart of accounts', line='Chart of accounts', fields=[], problems=[str(ex)])
            return
        item['title'] = 'Install a chart of accounts'
        item['line'] = f'Chart of accounts · {std["title"]} v{std["version"]}'
        item['fields'] = [{'key': 'standard', 'label': 'Standard', 'display': f'{std["title"]} (version {std["version"]})', 'raw': std['key'],
                           'marker': 'sourced', 'locked': True}]
        item['notes'] = [f'{sum(1 for a in std["accounts"] if a.get("group"))} groups and {sum(1 for a in std["accounts"] if not a.get("group"))} accounts',
                         'Understands: ' + ', '.join(r['title'] for r in std['recipes']),
                         'Adds to what exists; no account already in the books is changed.',
                         'Have your accountant review the groups and GST accounts.']
        _problems(db, item)
        return
    if typ == 'finance_open_bank_account':
        item['title'] = 'New bank account'
        item['line'] = f'New bank account · {after.get("name", "")} ({after.get("masked_identifier", "")})'
        item['fields'] = [
            {'key': 'name', 'label': 'Bank name', 'display': after.get('name') or '—', 'raw': after.get('name'), 'marker': 'sourced', 'locked': True},
            {'key': 'masked_identifier', 'label': 'Account ending', 'display': after.get('masked_identifier') or '—', 'raw': after.get('masked_identifier'), 'marker': 'sourced', 'locked': True},
        ]
        _problems(db, item)
        return
    if typ == 'finance_default_account':
        rows = coa.chart_rows(db, after.get('entity_id')) if type(after.get('entity_id')) is int else {}
        acc = rows.get(after.get('account_id'))
        from .chart_rules import ACCOUNT_PURPOSES
        label = ACCOUNT_PURPOSES.get(after.get('purpose'), (after.get('purpose') or '?',))[0]
        item['title'] = 'Default account'
        item['line'] = f'Use "{acc["name"] if acc else "?"}" for {label}'
        item['fields'] = [
            {'key': 'purpose', 'label': 'Used for', 'display': label, 'raw': after.get('purpose'), 'marker': 'sourced', 'locked': True},
            {'key': 'account_id', 'label': 'Account', 'display': acc['name'] if acc else '—', 'raw': after.get('account_id'), 'marker': 'sourced', 'locked': True}]
        item['notes'] = ['This applies to entries made from now on. Entries already posted are not changed.']
        _problems(db, item)
        return
    if typ == 'finance_chart_settings':
        item['title'] = 'Account code rules'
        series = after.get('code_series') or {}
        item['line'] = 'Account code rules · ' + ('code required' if after.get('require_code') else 'code optional') + \
            (f' · numbered series for {len(series)} types' if after.get('auto_codes') else '')
        item['fields'] = [
            {'key': 'require_code', 'label': 'A code is required', 'display': 'Yes' if after.get('require_code') else 'No', 'raw': after.get('require_code'), 'marker': 'sourced', 'locked': True},
            {'key': 'auto_codes', 'label': 'Number new accounts', 'display': 'Yes' if after.get('auto_codes') else 'No', 'raw': after.get('auto_codes'), 'marker': 'sourced', 'locked': True}]
        item['notes'] = [f'{k}: starts at {v.get("prefix", "")}{str(v["start"]).zfill(v["width"])}' for k, v in series.items()][:12]
        _problems(db, item)
        return
    if typ in ('finance_move_entries', 'finance_merge_accounts'):
        rows = coa.chart_rows(db, after.get('entity_id')) if type(after.get('entity_id')) is int else {}
        src = rows.get(after.get('from_account_id'))
        dst = rows.get(after.get('into_account_id') if typ == 'finance_merge_accounts' else after.get('to_account_id'))
        n = len(after.get('line_ids') or [])
        merge = typ == 'finance_merge_accounts'
        item['title'] = 'Merge accounts' if merge else 'Move entries'
        item['line'] = (f'Merge "{src["name"] if src else "?"}" into "{dst["name"] if dst else "?"}"' if merge
                        else f'Move {n} entr{"y" if n == 1 else "ies"} from "{src["name"] if src else "?"}" to "{dst["name"] if dst else "?"}"')
        item['fields'] = [
            {'key': 'from_account_id', 'label': 'From', 'display': src['name'] if src else '—', 'raw': after.get('from_account_id'), 'marker': 'sourced', 'locked': True},
            {'key': 'to_account_id', 'label': 'Into' if merge else 'To', 'display': dst['name'] if dst else '—', 'raw': dst['id'] if dst else None, 'marker': 'sourced', 'locked': True},
            {'key': 'date_rule', 'label': 'Dated', 'display': 'Today' if after.get('date_rule') == 'today' else 'The original date of each entry',
             'raw': after.get('date_rule', 'original'), 'marker': 'sourced', 'locked': True},
            {'key': 'reason', 'label': 'Why', 'display': after.get('reason') or '—', 'raw': after.get('reason'), 'marker': 'sourced', 'locked': True}]
        item['notes'] = ['Nothing posted before is changed. Each entry gets a correcting entry that takes it out of the old account and puts it in the new one.',
                         'Totals of the two accounts change from the dates shown; reports for closed months keep their old figures only if the month is closed.']
        if merge:
            item['notes'].append('The old account becomes inactive and its name is kept as another name of the account that remains.')
        _problems(db, item)
        return
    if typ == 'finance_update_account':
        rows = coa.chart_rows(db, after.get('entity_id')) if type(after.get('entity_id')) is int else {}
        acc = rows.get(after.get('account_id'))
        parent = rows.get(after.get('parent_id')) if 'parent_id' in after else None
        item['title'] = 'Update account'
        item['line'] = f'Update account · {acc["name"] if acc else "#" + str(after.get("account_id"))}'
        fields = [{'key': 'account_id', 'label': 'Account', 'display': acc['name'] if acc else '—', 'raw': after.get('account_id'), 'marker': 'sourced', 'locked': True}]
        if 'parent_id' in after:
            fields.append({'key': 'parent_id', 'label': 'Parent account', 'display': parent['name'] if parent else 'Top level', 'raw': after.get('parent_id'), 'marker': 'sourced', 'locked': True})
        if after.get('account_type'):
            fields.append({'key': 'account_type', 'label': 'Account type', 'display': after['account_type'], 'raw': after['account_type'], 'marker': 'sourced', 'locked': True})
        if 'is_active' in after:
            fields.append({'key': 'is_active', 'label': 'Status', 'display': 'Active' if after['is_active'] else 'Archived', 'raw': after['is_active'], 'marker': 'sourced', 'locked': True})
        if after.get('masked_identifier') is not None:
            fields.append({'key': 'masked_identifier', 'label': 'Masked bank number', 'display': after['masked_identifier'], 'raw': after['masked_identifier'], 'marker': 'sourced', 'locked': True})
        if type(after.get('is_group')) is bool:
            fields.append({'key': 'is_group', 'label': 'Group only', 'display': 'Yes, it only groups other accounts' if after['is_group'] else 'No, entries are posted to it',
                           'raw': after['is_group'], 'marker': 'sourced', 'locked': True})
        item['fields'] = fields
        _problems(db, item)
        return
    if typ == 'finance_open_account':
        rows = coa.chart_rows(db, after.get('entity_id')) if type(after.get('entity_id')) is int else {}
        groups = [r for r in rows.values() if r['active'] and (r['is_group'] or r['postable'])]
        parent = rows.get(after.get('parent_id'))
        item['title'] = 'New account'
        item['line'] = f'New account · {after.get("name", "")}' + (f' under {parent["name"]}' if parent else '')
        item['fields'] = [
            {'key': 'name', 'label': 'Account name', 'display': after.get('name') or '—', 'raw': after.get('name'), 'type': 'text',
             'marker': (marks.get('name') or {}).get('marker') or 'guessed'},
            {'key': 'parent_id', 'label': 'Parent / Group', 'display': parent['name'] if parent else '—', 'raw': after.get('parent_id'), 'type': 'choice',
             'marker': (marks.get('parent_id') or {}).get('marker') or 'guessed',
             'choices': [{'value': g['id'], 'label': g['name']} for g in sorted(groups, key=lambda g: g['name'])]}]
        item['explain'] = [after['why']] if after.get('why') else []
        _problems(db, item)
        return
    if typ == 'finance_reverse_text_entry':
        entry = db.get(FinanceTextEntry, after.get('entry_id')) if type(after.get('entry_id')) is int else None
        item['title'] = 'Reverse an entry'
        item['line'] = f'Reverse · {entry.narration if entry else "entry"}'
        item['fields'] = [{'key': 'reason', 'label': 'Reason', 'display': after.get('reason') or '—', 'raw': after.get('reason'), 'marker': 'sourced', 'locked': True}]
        item['journal'] = [{'side': 'Cr' if l['side'] == 'Dr' else 'Dr', 'account': l['account'], 'amount': coa.inr(l['amount_paise']), 'new': False}
                           for l in coa.journal_lines(db, entry.journal_id)] if entry else []
        _problems(db, item)
        return
    # finance_text_entry
    try:
        worked = coa.plan_entry(db, after, item.get('ticket_id'))
    except ValueError as ex:
        item.update(title='Entry', line='Entry', fields=[], problems=[str(ex)])
        return
    rec, plan, slots = worked['recipe'].definition, worked['plan'], worked['slots']
    party = coa._party_slot(rec)
    item['title'] = rec['title']
    missing = set(plan['missing'])
    fields = []
    for key, label, kind in coa.SLOT_FIELDS:
        value = slots.get(key)
        if key in PARTY_SLOTS and key != party:
            continue
        wanted = key in missing or (key == party and ('party' in missing or 'choose:party' in missing)) or ('choose:' + key) in missing
        if value in (None, '') and not wanted and key not in ('date', 'settlement'):
            continue
        if key in ('gst_rate', 'gst_amount', 'gst_type') and slots.get('gst_mode') in (None, 'none') and not wanted:
            continue
        if key == 'bank' and len(coa.candidates_for(db, after['entity_id'], rec, 'bank')) < 2:
            continue
        display = '—' if value in (None, '') else coa.inr(value) if kind == 'money' else coa.CHOICE_LABELS.get(value, str(value)) if kind == 'choice' else str(value)
        f = {'key': 'slots.' + key, 'label': label, 'display': display, 'raw': value, 'type': kind,
             'marker': 'missing' if value in (None, '') or wanted else (marks.get('slots.' + key) or {}).get('marker') or 'guessed',
             'source': (marks.get('slots.' + key) or {}).get('source_words')}
        if kind == 'choice':
            f['choices'] = [{'value': c, 'label': coa.CHOICE_LABELS[c]} for c in coa.SLOT_CHOICES[key] if c != 'unknown']
        fields.append(f)
    supplier = _supplier_field(db, worked, marks)
    if supplier:
        fields = [f for f in fields if f['key'] != supplier['key']] + [supplier]
    from .main import project_data
    project = next((p for p in project_data(db) if p['id'] == after.get('project_id')), None)
    fields.append({'key': 'project_id', 'label': 'Project', 'display': project['name'] if project else 'Office (no project)',
                   'raw': project['name'] if project else None, 'type': 'project',
                   'marker': (marks.get('project_id') or {}).get('marker') or ('sourced' if project else 'guessed')})
    labels = {'item': f'Account for "{slots.get("item") or "the item"}"', 'party': f'Account for {slots.get(party) or "the party"}', 'bank': 'Bank account'}
    for line in plan['lines']:
        slot = line.get('slot')
        if not slot or any(f['key'] == 'accounts.' + slot for f in fields):
            continue
        choices = coa.candidates_for(db, after['entity_id'], rec, slot, item.get('ticket_id'))
        fields.append({'key': 'accounts.' + slot, 'label': labels[slot], 'display': line['account_name'] + (' (new)' if str(line['account']).startswith('@item') else ''),
                       'raw': line['account'], 'type': 'choice', 'choices': [{'value': c['id'], 'label': c['name']} for c in choices],
                       'marker': (marks.get('accounts.' + slot) or {}).get('marker') or 'guessed', 'source': line['how']})
    item['fields'] = fields
    item['not_ready'] = bool(plan['missing'])            # the card does not offer Approve while a detail is missing
    item['journal'] = [{'side': 'Dr' if l['side'] == 'debit' else 'Cr', 'account': l['account_name'], 'amount': coa.inr(l['amount']),
                        'new': str(l['account']).startswith('@item') or isinstance(l['account'], dict)} for l in plan['lines']]
    item['explain'] = plan['explain']
    item['line'] = f'{rec["title"]} · ' + ' · '.join(f'{j["side"]} {j["account"]} {j["amount"]}' for j in item['journal'])
    _problems(db, item, skip_missing=True)
    if supplier and supplier.get('needed'):
        item['not_ready'] = True
        item['problems'] = [text for text in item['problems'] if text != NO_SUPPLIER]     # the card names it as still to fill in


NO_SUPPLIER = 'Choose the vendor for this entry.'       # chart_of_accounts.typed_party


def entry_fields(db: Session, item) -> list[dict]:
    """The boxes for changing a typed entry outside the chat: the card's own fields, in rupees, with the accounts to choose
    from, plus a box for any account that still has to be chosen."""
    after = item.after_data or {}
    card = {'id': item.id, 'item_type': item.item_type, 'status': item.status, 'after': after, 'ticket_id': item.ticket_id,
            'field_evidence': item.field_evidence or {}, 'flags': item.flags}
    fill(db, card)
    fields = [{k: f.get(k) for k in ('key', 'label', 'raw', 'type', 'choices', 'marker')} for f in card.get('fields') or []]
    for f in fields:
        if f['key'] == 'project_id':
            f['raw'] = after.get('project_id')
        elif f['key'].startswith('accounts.'):
            # offered as the account it is now; the approval makes it if it is new
            f['raw'] = (after.get('accounts') or {}).get(f['key'][9:])
    try:
        worked = coa.plan_entry(db, after, item.ticket_id)
    except ValueError:
        return fields
    rec, have = worked['recipe'].definition, {f['key'] for f in fields}
    names = {'item': 'Account', 'party': 'Account for ' + str(worked['slots'].get(coa._party_slot(rec)) or 'the other side'), 'bank': 'Bank account'}
    for slot in names:
        if 'accounts.' + slot in have or not {'choose:' + slot, 'account:' + slot} & set(worked['plan']['missing']):
            continue
        fields.append({'key': 'accounts.' + slot, 'label': names[slot], 'raw': None, 'type': 'choice', 'marker': 'missing',
                       'choices': [{'value': c['id'], 'label': c['name']} for c in coa.candidates_for(db, after['entity_id'], rec, slot, item.ticket_id)]})
    return fields


def _supplier_field(db, worked, marks):
    """Who was paid, for a typed expense. Above the no-supplier limit it cannot be saved without one, so the form offers the saved ones."""
    from .db import Party
    from .expense_entry import _no_vendor_limit
    said, total = worked['slots'].get('from_party'), worked['plan']['amounts'].get('total') or 0
    if worked['recipe'].definition['key'] != 'expense' or (not said and total < _no_vendor_limit(db)):
        return None
    names = db.scalars(select(Party.name).where(Party.kind == 'vendor', Party.deleted_at.is_(None)).order_by(func.lower(Party.name), Party.id)).all()
    return {'key': 'slots.from_party', 'label': 'Supplier', 'display': said or '—', 'raw': said, 'type': 'choice',
            'choices': [{'value': name, 'label': name} for name in dict.fromkeys(names)], 'source': None, 'needed': not said,
            'marker': (marks.get('slots.from_party') or {}).get('marker') or ('sourced' if said else 'missing')}


def _problems(db: Session, item: dict, skip_missing=False) -> None:
    if item.get('status') != 'pending':
        item['problems'] = []
        return
    try:
        coa.validate(db, item['item_type'], item.get('after') or {}, item.get('ticket_id'))
        item['problems'] = []
    except ValueError as ex:
        parts = [p.strip() for p in str(ex).split(';') if p.strip()]
        if skip_missing:
            parts = [p for p in parts if not p.startswith(('Still needed', 'More than one account', 'Choose which bank'))]
        item['problems'] = parts[:4]


def asks(db: Session, items: list[dict]) -> list[dict]:
    """Tap-to-answer questions for what an entry still needs."""
    out = []
    for item in items:
        after = item.get('after') or {}
        if item.get('item_type') != 'finance_text_entry' or item.get('status') != 'pending':
            continue
        try:
            worked = coa.plan_entry(db, after, item.get('ticket_id'))
        except ValueError:
            continue
        slots, plan, rec = worked['slots'], worked['plan'], worked['recipe'].definition
        party = coa._party_slot(rec)
        if ASSUMED_CASH in plan['explain']:
            out.append({'id': f'coa-{item["id"]}-settlement'[:60], 'item_id': item['id'], 'text': 'How was it paid?',
                        'field': 'slots.settlement', 'free_text': False, 'tap': True,
                        'choices': [{'label': 'Cash', 'value': 'cash'}, {'label': 'UPI or bank', 'value': 'bank'}]})
        for name in plan['missing']:
            ask = None
            if name == 'gst_rate' and slots.get('gst_mode') == 'unknown':
                ask = {'text': 'Is GST included in that amount?', 'field': 'slots.gst_mode',
                       'choices': [{'label': 'Added on top', 'value': 'extra'}, {'label': 'Included', 'value': 'included'}, {'label': 'No GST', 'value': 'none'}]}
            elif name == 'gst_rate':
                ask = {'text': 'What GST rate applies?', 'field': 'slots.gst_rate', 'choices': [{'label': f'{r}%', 'value': r} for r in (5, 12, 18, 28)]}
            elif name.startswith('choose:'):
                slot = name[7:]
                what = 'Which bank was it?' if slot == 'bank' else f'More than one account fits "{slots.get(party if slot == "party" else slot, "")}". Which one?'
                ask = {'text': what, 'field': 'accounts.' + slot,
                       'choices': [{'label': c['name'], 'value': c['id']} for c in plan['choices'].get(slot, [])][:5]}
            elif name in ('amount', 'item', 'party'):
                slot = party if name == 'party' else name
                ask = {'text': {'amount': 'What was the amount?', 'item': 'What was it for?', 'party': 'Who was it with?'}[name],
                       'field': 'slots.' + slot, 'choices': []}
            if ask:
                out.append({'id': f'coa-{item["id"]}-{name}'[:60], 'item_id': item['id'], 'free_text': not ask['choices'], **ask})
    return out[:4]


def _in_words(worked) -> str:
    """'₹500 for cement, paid in cash': the entry as a person would say it. The debit and credit lines stay on the card."""
    slots, plan, rec = worked['slots'], worked['plan'], worked['recipe'].definition
    total, taxable = plan['amounts'].get('total'), plan['amounts'].get('taxable')
    if not total:
        return rec['title'].lower()
    amount, what = coa.inr(total), slots.get('item')
    what = f' for {what}' if what else ''
    how = slots.get('settlement') or rec.get('default_settlement')
    banks = [line['account_name'] for line in plan['lines'] if line.get('slot') == 'bank']
    paid = {'cash': 'paid in cash', 'credit': 'on credit', 'bank': f'paid from {banks[0]}' if banks else 'paid by UPI or bank'}.get(how, '')
    party = slots.get(coa._party_slot(rec))
    if rec['key'] == 'expense':
        words = f'{amount}{what}, {paid}'
    elif rec['key'] == 'purchase':
        words = f'{amount}{what}' + (f' from {party}' if party else '') + f', {paid}'
    elif rec['key'] == 'vendor_payment':
        words = f'{amount} paid' + (f' to {party}' if party else '') + {'cash': ' in cash', 'bank': f' from {banks[0]}' if banks else ''}.get(how, '')
    elif rec['key'] == 'client_receipt':
        words = f'{amount} received' + (f' from {party}' if party else '') + {'cash': ' in cash', 'bank': f' into {banks[0]}' if banks else ''}.get(how, '')
    elif rec['key'] == 'client_invoice':
        words = f'{amount} invoice' + (f' to {party}' if party else '') + what
    else:
        words = f'{rec["title"].lower()}: {amount}{what}'
    if taxable and total > taxable:
        words += f', including {coa.inr(total - taxable)} GST'
    day = slots.get('date')
    if day and day != coa.local_today().isoformat():
        from .validators import day_or_none
        when = day_or_none(day)
        words += f', on {when.day} {when:%b %Y}' if when else ''
    return words.strip(' ,')


def _same_message(db, item):
    """This draft and the others still waiting that came from the same message."""
    if item.source_message_id is None or item.status != 'pending':
        return [item]
    rows = db.scalars(select(ApprovalTicketItem).where(
        ApprovalTicketItem.ticket_id == item.ticket_id, ApprovalTicketItem.item_type == 'finance_text_entry',
        ApprovalTicketItem.status == 'pending', ApprovalTicketItem.source_message_id == item.source_message_id).order_by(ApprovalTicketItem.id)).all()
    return rows or [item]


def summary(db: Session, item) -> str:
    """What the assistant says about new or changed entry drafts from one message."""
    items = _same_message(db, item)
    try:
        read = [coa.plan_entry(db, row.after_data or {}, row.ticket_id) for row in items]
    except ValueError as ex:
        return str(ex)
    if len(read) == 1:
        parts = [f'I read this as **{_in_words(read[0])}**.']
    else:
        parts = [f'I read this as {len(read)} entries: ' + '; '.join(f'**{_in_words(one)}**' for one in read) + '.']
    new = [line['account_name'] for one in read for line in one['plan']['lines'] if str(line['account']).startswith('@item')]
    if new:
        parts.append('There is no account for ' + ' or '.join(f'"{n}"' for n in dict.fromkeys(new)) +
                     ' yet, so I have suggested one for you to approve with the entry.')
    notes = list(dict.fromkeys(e for one in read for e in one['plan']['explain'] if 'assumed' in e or 'used' in e))
    if ASSUMED_CASH in notes:
        notes.remove(ASSUMED_CASH)
        parts.append('You did not say how it was paid. Cash is filled in for now: tap below how you paid.')
    said = {'Settlement not stated; assumed credit': 'You did not say it was paid, so I took it as on credit.',
            'Settlement not stated; assumed bank': 'You did not say how, so I took it as through the bank.'}
    parts += [said.get(note, note + '.') for note in notes]
    if any('possible_duplicate' in str(f).casefold() for row in items for f in row.flags or []):
        parts.append('A similar entry was posted recently; check it is not the same one.')
    left_out = _left_out(db, item) if len(items) == 1 else []
    if left_out:
        parts.append(f'I also saw {" and ".join(left_out)} in your message. It is **not** in this entry: send it as its own message.')
    if any(_supplier_field(db, one, {}) and not one['slots'].get('from_party') for one in read):
        from .expense_entry import _no_vendor_limit
        parts.append(f'An expense of {coa.inr(_no_vendor_limit(db))} or more needs a saved supplier: open the form to choose one.')
    parts.append('I still need a detail before it can be posted.' if any(one['plan']['missing'] for one in read) else 'Nothing is posted until you approve.')
    return ' '.join(parts)


_SPEND = re.compile(r'^\s*(?:(?:i|we|have|just)\s+)*(?:spent|paid|bought|purchased|gave)\s+', re.I)
_SPEND_END = re.compile(r'\s+(?:diy[ae]|kharcha?(?:\s+(?:kiya|hua))?|liya|laga)\s*$', re.I)
_HOW = re.compile(r'\b(?:by|in|through|via|from)?\s*\b(?:cash|upi|gpay|google pay|phonepe|paytm|neft|rtgs|imps|cheque|bank transfer|bank|card)\b(?:\s+se\b)?', re.I)
_MONEY = r'(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?:rs\.?|rupees|/-))?'
_PART = (re.compile(rf'^{_MONEY}\s+(?:on|for|ka|ke|ki)\s+(?P<item>\D+)$', re.I), re.compile(rf'^(?:for\s+|on\s+)?(?P<item>\D+?)\s+(?:for\s+)?{_MONEY}$', re.I))

_NOT_BOUGHT = re.compile(r'\b(?:wants?|needs?|asked|asking|owes?|gets?|will|is|was|are|due|pending|advance|balance|left|more|less|budget|bill|total|received|returned|refund|he|she|they)\b', re.I)


def several_spends(message: str, project_names=()):
    """['spent 5000 on cement', 'spent 2000 on sand'] for one message that lists what each thing cost; None if qualifiers are ambiguous, [] if not a list."""
    text, _ = T._strip_projects(' '.join(str(message or '').split()).strip(' .!'), project_names)
    if not (_SPEND.match(text) or _SPEND_END.search(text)) or re.search(r'\bgst\b|%|\b(?:from|to|ko)\s+(?!cash|bank|upi)\w', _HOW.sub(' ', text), re.I):
        return []                                       # tax or a person paid: too much to share out between the parts
    # Keep each clause's qualifiers before stripping them for the amount/item match.
    day_pattern = re.compile(r'\b(?:today|yesterday|aaj|kal)\b', re.I)
    core = _SPEND.sub('', text.strip(' ,.'))
    core = _SPEND_END.sub('', core).strip(' ,.')
    clauses = [_SPEND.sub('', part.strip() + ' ').strip() for part in re.split(r'\s*[;&+]\s*|\s*,\s+(?:and\s+)?|\s+(?:and|aur)\s+', core) if part.strip()]
    found = []
    for clause in clauses:
        part = ' '.join(day_pattern.sub(' ', _HOW.sub(' ', clause)).split())
        match = next(filter(None, (pattern.match(part) for pattern in _PART)), None)
        if match is None or T._money(match[1] if match.re is _PART[0] else match[2]) < 10000:
            return []
        found.append((match[1] if match.re is _PART[0] else match[2], match['item'].strip()))
    if len(found) < 2 or any(len(item.split()) > 4 or _NOT_BOUGHT.search(item) for _, item in found):
        return []

    def qualifiers(pattern, normalize):
        matches = [list(pattern.finditer(clause)) for clause in clauses]
        if not any(matches):
            return [''] * len(clauses)
        values = [list(dict.fromkeys(normalize(m[0]) for m in group)) for group in matches]
        if any(len(group) > 1 for group in values):
            return None
        if all(values):
            return [group[0] for group in values]
        # A single leading/trailing qualifier can describe the whole list. A
        # qualifier between a clause's amount/item, or conflicting partial
        # qualifiers, cannot safely be assumed to describe the other entries.
        if sum(bool(group) for group in values) == 1:
            idx = next(i for i, group in enumerate(values) if group)
            match = matches[idx][0]
            other = day_pattern if pattern is _HOW else _HOW
            if ((idx == 0 and not other.sub(' ', clauses[idx][:match.start()]).strip()) or
                    (idx == len(clauses) - 1 and not other.sub(' ', clauses[idx][match.end():]).strip())):
                return [values[idx][0]] * len(clauses)
        return None

    modes = qualifiers(_HOW, lambda raw: 'cash' if 'cash' in raw.casefold() else 'upi')
    days = qualifiers(day_pattern, lambda raw: raw.casefold())
    if modes is None or days is None:
        return None
    return [' '.join(filter(None, ('spent', amount, mode, 'on', item, day)))
            for (amount, item), mode, day in zip(found, modes, days)]


def _left_out(db, item) -> list[str]:
    """Other money amounts in the message that this one entry does not hold, so none is dropped in silence."""
    from .db import ChatMessage, Project
    source = db.get(ChatMessage, item.source_message_id) if item.source_message_id else None
    after = item.after_data or {}
    if source is None or source.speaker != 'user':
        return []
    text, _ = T._strip_projects(source.content, db.scalars(select(Project.name).where(Project.deleted_at.is_(None))).all())
    text = re.sub(r'\b\d{4}-\d{2}-\d{2}\b', ' ', text)
    for pattern in (T.REFERENCE, T.GST_RATE, T.GST_AMOUNT, T.QUANTITY):
        text = pattern.sub(' ', text)
    slots = after.get('slots') or {}
    known = {slots.get('amount'), slots.get('gst_amount')}
    seen = [match[1] for match in T.BARE_AMOUNT.finditer(text) if len(re.sub(r'\D', '', match[1])) < 9]
    amounts = dict.fromkeys(T._money(word) for word in seen if not re.fullmatch(r'20[2-3]\d', word))
    if slots.get('amount') not in amounts:
        return []                                       # corrected since: the message no longer describes this entry
    return [coa.inr(paise) for paise in amounts if paise >= 10000 and paise not in known]


def describe(db: Session, old: dict, new: dict) -> list[str]:
    """'Amount: ₹21,000 → ₹20,000', 'Account for "cement": Cement → Plywood and Boards'."""
    lines = []
    labels = {k: (l, t) for k, l, t in coa.SLOT_FIELDS}
    os_, ns = (old or {}).get('slots') or {}, (new or {}).get('slots') or {}
    for k in dict.fromkeys([*os_, *ns]):
        if os_.get(k) != ns.get(k) and k in labels:
            show = lambda v: '—' if v in (None, '') else coa.inr(v) if labels[k][1] == 'money' else coa.CHOICE_LABELS.get(v, str(v))
            lines.append(f'{labels[k][0]}: {show(os_.get(k))} → {show(ns.get(k))}')
    oa, na = (old or {}).get('accounts') or {}, (new or {}).get('accounts') or {}
    for k in dict.fromkeys([*oa, *na]):
        if oa.get(k) != na.get(k):
            lines.append(f'Account for {k}: {_account_name(db, oa.get(k))} → {_account_name(db, na.get(k))}')
    if (old or {}).get('project_id') != (new or {}).get('project_id'):
        lines.append(f'Project: {_project_name(db, (old or {}).get("project_id"))} → {_project_name(db, (new or {}).get("project_id"))}')
    for k, label in (('name', 'Account name'), ('parent_id', 'Group')):
        if k in (old or {}) or k in (new or {}):
            if (old or {}).get(k) != (new or {}).get(k):
                show = (lambda v: _account_name(db, v)) if k == 'parent_id' else (lambda v: v or '—')
                lines.append(f'{label}: {show((old or {}).get(k))} → {show((new or {}).get(k))}')
    return lines


def _account_name(db: Session, value) -> str:
    if value is None:
        return '—'
    if isinstance(value, str) and value.startswith('@item:'):
        item = db.get(ApprovalTicketItem, int(value.split(':', 1)[1]))
        return ((item.after_data or {}).get('name') or 'new account') + ' (new)' if item else 'new account'
    a = db.get(GLAccount, value) if type(value) is int else None
    return a.name if a else '—'


def _project_name(db: Session, value) -> str:
    p = db.get(Project, value) if type(value) is int else None
    return p.name if p else 'Office (no project)'
