"""Questions asked before a typed form is sent for approval.

Two kinds of answer. A repeat of a request that is already waiting is refused at once, because it could never be approved
and would only sit in the Inbox. Anything unusual (a payment that may be entered already, a date far away, an amount in
crores) is only a question: the screen shows it, and the person either goes back or sends it anyway. Nothing here saves or
approves anything, and the approver sees the same words on the request.

Only StudioOS's own screens can show the question, so they say so with the CHECKS_HEADER header. Any other caller (chat,
a connected tool) is never stopped by a question; the words still go on the request for the approver.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from contextvars import ContextVar

from fastapi import HTTPException
from sqlalchemy import select

from .db import ApprovalTicket, ApprovalTicketItem, Project
from .money_format import inr

CHECKS_HEADER = 'X-StudioOS-Checks'
CHECKS_ON = 'ask'
LARGE_AMOUNT_PAISE = 1_000_000_000      # ₹1 crore
OLD_TIME_DAYS = 31
ENDED_TICKETS = ('committed', 'reversed', 'rejected')

# What the screen answered for the request being served: '' (a caller that cannot ask), 'ask', or the token it confirmed.
asked: ContextVar[str] = ContextVar('studioos_send_checks', default='')


class CheckFirst(HTTPException):
    """The screen shows these sentences and lets the person go back or send anyway."""

    def __init__(self, questions: list[str], token: str):
        super().__init__(409, 'Please check this first: ' + ' '.join(questions))
        self.questions, self.token = questions, token

    def body(self) -> dict:
        return {'detail': self.detail, 'check_first': self.questions, 'check_token': self.token}


def token_for(kind: str, questions: list[str]) -> str:
    return hashlib.sha256('\n'.join([kind, *questions]).encode()).hexdigest()[:24]


def ask(kind: str, questions: list[str]) -> None:
    """Stop here and ask, unless the caller cannot ask or the person has already said yes to exactly these questions."""
    answer = asked.get()
    if not questions or not answer:
        return
    token = token_for(kind, questions)
    if answer != token:
        raise CheckFirst(questions, token)


def check_item(db, item) -> None:
    """Every request typed on a screen passes here once: repeats are refused, unusual things are asked about, and the
    approver reads the same words."""
    kind, data = item.item_type, item.after_data
    refuse_repeat(db, kind, data, skip_item_id=item.id)
    said = questions(db, kind, data, skip_item_id=item.id)
    ask(kind, said)
    if said:
        item.flags = list(dict.fromkeys([*(item.flags or []), *said]))


def waiting_items(db, *kinds, skip_item_id=None):
    stmt = select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicketItem.item_type.in_(kinds), ApprovalTicketItem.status.in_(('pending', 'approved')),
        ApprovalTicket.status.not_in(ENDED_TICKETS)).order_by(ApprovalTicketItem.id)
    if skip_item_id is not None:
        stmt = stmt.where(ApprovalTicketItem.id != skip_item_id)
    return db.scalars(stmt).all()


def _same(a, b) -> bool:
    return str(a or '').strip().casefold() == str(b or '').strip().casefold()


def _wait(item) -> str:
    return f'request #{item.ticket_id}'


# ---- repeats, refused --------------------------------------------------------------------------------------------------

def refuse_repeat(db, kind: str, data: dict, *, skip_item_id=None) -> None:
    """Raises ValueError when the same thing is already waiting, so nobody sends a request that can never be approved."""
    check = _REPEATS.get(kind)
    if check is not None:
        check(db, data, skip_item_id)


def _repeat_holiday(db, data, skip):
    for item in waiting_items(db, 'holiday_add', skip_item_id=skip):
        d = item.after_data or {}
        if d.get('date') == data.get('date') and (not d.get('state') or not data.get('state') or d['state'] == data['state']):
            raise ValueError(f'A holiday on this date is already waiting for approval ({_wait(item)}).')


def _repeat_link(db, data, skip):
    pair = {data.get('predecessor_id'), data.get('successor_id')}
    if None in pair or len(pair) != 2:
        return
    for item in waiting_items(db, 'work_link', skip_item_id=skip):
        d = item.after_data or {}
        if {d.get('predecessor_id'), d.get('successor_id')} == pair:
            if d.get('predecessor_id') == data.get('predecessor_id'):
                raise ValueError(f'This link is already waiting for approval ({_wait(item)}).')
            raise ValueError(f'The opposite link is already waiting for approval ({_wait(item)}). Two tasks can’t wait for each other.')


def _repeat_setup(db, data, skip):
    waiting = waiting_items(db, 'finance_setup', skip_item_id=skip)
    if waiting:
        raise ValueError(f'The company set-up is already waiting for approval ({_wait(waiting[0])}). Approve that one in Inbox, or reject it and send a new one.')


def _repeat_number(kind, field, what):
    def check(db, data, skip):
        number = data.get(field)
        if not str(number or '').strip():
            return
        for item in waiting_items(db, kind, skip_item_id=skip):
            d = item.after_data or {}
            if d.get('entity_id') == data.get('entity_id') and _same(d.get(field), number):
                raise ValueError(f'{what} number {number} is already used on {_wait(item)}, which is waiting for approval. '
                                 f'Use the next number: {next_number(db, kind, field, data)}.')
    return check


def next_number(db, kind: str, field: str, data: dict) -> str:
    """The next free number in the same series as the one typed: the figures at its end, plus one, until nobody uses it."""
    import re
    from .db import SalesInvoice

    typed = str(data.get(field) or '').strip()
    found = re.fullmatch(r'(.*?)(\d+)', typed)
    if not found:
        return typed + '-2'
    head, digits = found.groups()
    used = {str((i.after_data or {}).get(field) or '').strip().casefold() for i in waiting_items(db, kind)}
    if kind == 'sales_invoice':
        used |= {str(n).strip().casefold() for n in db.scalars(
            select(SalesInvoice.invoice_number).where(SalesInvoice.entity_id == data.get('entity_id')))}
    n = int(digits) + 1
    while f'{head}{n:0{len(digits)}d}'.casefold() in used:
        n += 1
    return f'{head}{n:0{len(digits)}d}'


def _wrong_year(field, date_field, what, key):
    """A number that names a financial year must name the one its date is in (INV/23-24/001 for 10 Feb 2024)."""
    import re

    def check(db, data, skip):
        named = re.search(r'(?:^|[/_ -])(\d{2}|\d{4})-(\d{2})(?=$|[/_ -])', str(data.get(field) or ''))
        day = _day(data.get(date_field))
        if not named or not day:
            return
        first, second = int(named.group(1)) % 100, int(named.group(2))
        if (first + 1) % 100 != second:
            return      # not a financial year
        from .sales_routes import doc_year, next_doc_numbers
        year = doc_year(day)
        if year == f'{first:02d}-{second:02d}':
            return
        entity = data.get('entity_id')
        free = next_doc_numbers(db, entity, day)[key] if type(entity) is int else ''
        raise ValueError(f'{what} {data[field]} is numbered for {first:02d}-{second:02d}, but its date, {_date_words(data[date_field])}, '
                         f'is in the financial year {year}. Use {free}, or change the date.')
    return check


def _all(*checks):
    def run(db, data, skip):
        for check in checks:
            check(db, data, skip)
    return run


# These have a screen of their own, with balances, a calendar and an approver who is never the person asking. A second
# record in Records and workflows never reached any of them, and let people decide their own leave.
OWN_PLACE = {
    'leave_request': 'Leave is asked for in People, Leave, where the balance and the team calendar are kept. Send it there.',
    'attendance_entry': 'Attendance is kept in People, Attendance. Mark it there.',
    'timesheet_entry': 'Time is kept in Work, My time. Add it there.',
    'employee_profile': 'Staff profiles are kept in People. Open the person there to add or change their details.',
}


def _own_place(db, data, skip):
    place = OWN_PLACE.get(data.get('type_key'))
    if place:
        raise ValueError(place)


def _repeat_milestone(db, data, skip):
    from .work_models import ProjectStage
    name = data.get('name')
    if any(_same(row, name) for row in db.scalars(select(ProjectStage.name).where(ProjectStage.project_id == data.get('project_id')))):
        raise ValueError(f'This project already has a milestone called {str(name).strip()}. Give this one another name.')
    for item in waiting_items(db, 'work_stage', skip_item_id=skip):
        d = item.after_data or {}
        if d.get('project_id') == data.get('project_id') and _same(d.get('name'), name):
            raise ValueError(f'A milestone called {str(name).strip()} is already waiting for approval ({_wait(item)}).')


def _people(db) -> dict[str, bool]:
    """{name or username: is the account open?} for everybody with an account."""
    from .db import User
    out: dict[str, bool] = {}
    for u in db.scalars(select(User)):
        for name in (u.display_name, u.username):
            if name:
                key = ' '.join(name.casefold().split())
                out[key] = out.get(key, False) or bool(u.active)
    return out


def _person_left(db, name, before='') -> None:
    """Work is never given to somebody whose account is closed. A record that already names them can still be corrected."""
    key = ' '.join(str(name or '').casefold().split())
    if key and key != ' '.join(str(before or '').casefold().split()) and _people(db).get(key) is False:
        raise ValueError(f'{str(name).strip()} has left: the account is closed. Choose somebody else.')


def _ask_person(db, name, before, what) -> list[str]:
    key = ' '.join(str(name or '').casefold().split())
    if not key or key == ' '.join(str(before or '').casefold().split()) or key in _people(db):
        return []
    return [f'Nobody in StudioOS is called {str(name).strip()}. {what}']


def _task_before(db, data):
    from .db import Task
    task = db.get(Task, data['id']) if type(data.get('id')) is int else None
    return task.assignee if task is not None else ''


def _task_person(db, data, skip):
    _person_left(db, data.get('assignee'), _task_before(db, data))


def _project_person(db, data, skip):
    project = _project(db, data.get('id'))
    _person_left(db, data.get('manager'), project.manager if project is not None else '')


def _ask_task(db, data, skip):
    before = _task_before(db, data)
    return _ask_person(db, data.get('assignee'), before, 'They will not see this task or be told about it.') or _ask_outside(db, data, before)


def _ask_outside(db, data, before) -> list[str]:
    """Somebody with an account who cannot open this project would never see the task given to them."""
    from .access import can_access_project, person_keys
    from .db import Task, User
    name, project = str(data.get('assignee') or '').strip(), data.get('project')
    if type(project) is not int and type(data.get('id')) is int:
        task = db.get(Task, data['id'])
        project = task.project_id if task is not None else None
    if not name or type(project) is not int or _same(name, before):
        return []
    people = [u for u in db.scalars(select(User).where(User.active.is_(True))) if name.lower() in person_keys(u)]
    if not people or any(can_access_project(db, u, project) for u in people):
        return []
    row = _project(db, project)
    return [f'{name} is not in the team of {row.name if row is not None else "this project"}, so they will not see this task or be told about it. '
            'Add them to the project team first.']


_REPEATS = {
    'work_stage': _repeat_milestone, 'create_task': _task_person, 'update_task': _task_person,
    'create_project': _project_person, 'update_project': _project_person,
    'metadata_record': _own_place,
    'holiday_add': _repeat_holiday, 'work_link': _repeat_link, 'finance_setup': _repeat_setup,
    'sales_invoice': _all(_wrong_year('invoice_number', 'invoice_date', 'Invoice', 'invoice'),
                          _repeat_number('sales_invoice', 'invoice_number', 'Invoice')),
    'sales_credit_note': _all(_wrong_year('note_number', 'note_date', 'Credit note', 'credit_note'),
                              _repeat_number('sales_credit_note', 'note_number', 'Credit note')),
}


# ---- questions, never a stop -------------------------------------------------------------------------------------------

def questions(db, kind: str, data: dict, *, skip_item_id=None) -> list[str]:
    """Plain sentences the person should read before sending. Empty when nothing is unusual."""
    out: list[str] = []
    check = _QUESTIONS.get(kind)
    if check is not None and isinstance(data, dict):
        out += check(db, data, skip_item_id)
    if isinstance(data, dict):
        out += _large_amount(kind, data)
    return list(dict.fromkeys(out))


def _day(value):
    from .validators import day_or_none
    return day_or_none(value)


def _date_words(value) -> str:
    d = _day(value)
    return f'{d.day} {d:%b %Y}' if d else str(value or '')


def _today() -> dt.date:
    from .chart_of_accounts import local_today
    return local_today()


_AMOUNT_KINDS = ('sales_', 'finance_', 'budget_set', 'record_cost', 'create_project', 'update_project')


def _large_amount(kind, data):
    if not kind.startswith(_AMOUNT_KINDS):
        return []
    found = [v for k, v in data.items() if k.endswith('_paise') and type(v) is int]
    if kind in ('sales_quote', 'sales_invoice', 'finance_direct_bill') and isinstance(data.get('lines'), list):
        total = 0
        for line in data['lines']:
            if not isinstance(line, dict):
                continue
            try:
                amount = line.get('amount_paise') or line.get('taxable_paise') or round(
                    float(line.get('quantity') or 0) * float(line.get('rate_paise') or 0))
                total += int(amount)
            except (TypeError, ValueError, OverflowError):
                continue
        found.append(total)
    big = max(found, default=0)
    if big < LARGE_AMOUNT_PAISE:
        return []
    return [f'The amount is {inr(big)}, which is {_crores(big)}. Check for extra zeros.']


def _crores(paise: int) -> str:
    crore = paise / LARGE_AMOUNT_PAISE
    text = f'{crore:,.2f}'.rstrip('0').rstrip('.')
    return f'{text} crore'


def _ask_receipt(db, data, skip):
    from .db import FinanceReversal, SalesInvoice, SalesReceipt

    out, invoice_id = [], data.get('invoice_id')
    ref = str(data.get('reference') or '').strip()
    waiting = [i for i in waiting_items(db, 'sales_receipt', skip_item_id=skip) if (i.after_data or {}).get('invoice_id') == invoice_id]
    if waiting:
        d = waiting[0].after_data or {}
        inv = db.get(SalesInvoice, invoice_id) if type(invoice_id) is int else None
        out.append(f'A payment of {inr(int(d.get("amount_paise") or 0))} on invoice {inv.invoice_number if inv else invoice_id} is already '
                   f'waiting for approval ({_wait(waiting[0])}). Send this only if it is another payment.')
    if ref and not _same(ref, 'cash'):
        reversed_ids = select(FinanceReversal.original_journal_id)
        old = db.execute(select(SalesReceipt.reference, SalesReceipt.receipt_date, SalesInvoice.invoice_number).join(
            SalesInvoice, SalesInvoice.id == SalesReceipt.invoice_id).where(
            SalesReceipt.journal_id.is_not(None), SalesReceipt.journal_id.not_in(reversed_ids))).all()
        hit = next((row for row in old if _same(row[0], ref)), None)
        if hit:
            out.append(f'Reference {ref} was already used for a payment on invoice {hit[2]} dated {_date_words(hit[1])}.')
        else:
            same = next((i for i in waiting_items(db, 'sales_receipt', 'sales_advance', skip_item_id=skip)
                         if _same((i.after_data or {}).get('reference'), ref)), None)
            if same:
                out.append(f'Reference {ref} is already on {_wait(same)}, which is waiting for approval.')
    return out


def _ask_credit(db, data, skip):
    from .credit_debit_notes import invoice_gst_range
    from .db import SalesInvoice

    inv = db.get(SalesInvoice, data['invoice_id']) if type(data.get('invoice_id')) is int else None
    taxable = data.get('taxable_paise')
    if inv is None or data.get('tax_paise') or type(taxable) is not int:
        return []
    high = invoice_gst_range(db, inv, taxable)[1]
    return [f'This credit note has no GST. At the rate on invoice {inv.invoice_number} it would be {inr(high)}.'] if high else []


def _ask_invoice(db, data, skip):
    out = []
    bare = [i for i, ln in enumerate(data.get('lines') or [], start=1) if isinstance(ln, dict) and not str(ln.get('sac_hsn') or '').strip()]
    if bare:
        which = f'Item {bare[0]} has' if len(bare) == 1 else f'Items {", ".join(map(str, bare))} have'
        out.append(f'{which} no SAC or HSN code. GST returns need one (998391 for interior design, 9954 for turnkey work).')
    from .pdf_branding import load_brand
    brand = load_brand(db)
    if not any(str(brand.get(k) or '').strip() for k in ('bank_details', 'bank', 'upi_id', 'pay_link')):
        out.append('The invoice will not say how to pay you. Add your bank details in Settings, PDF payment details.')
    from .db import Party
    client = db.get(Party, data['client_id']) if type(data.get('client_id')) is int else None
    missing = [who for who, there in (('your firm’s address (Settings, Document look)', str(brand.get('address') or '').strip()),
                                      ('the client’s address (Money, Contacts, the client)', client is None or str(client.billing_address or '').strip())) if not there]
    if missing:
        out.append(f'A tax invoice should carry both addresses. Missing: {" and ".join(missing)}.')
    return out + _ask_rates(db, data, skip)


# GST 2.0: from this day 12% and 28% ended for nearly all goods and services (notification 9/2025 Central Tax (Rate)).
OLD_RATES_ENDED, OLD_RATES = '2025-09-22', (1200, 2800)


def _ask_rates(db, data, skip):
    day = str(data.get('invoice_date') or data.get('quote_date') or data.get('bill_date') or data.get('date') or '')
    used = sorted({ln.get('tax_rate_bps') for ln in data.get('lines') or [] if isinstance(ln, dict)} & set(OLD_RATES))
    if not used or day < OLD_RATES_ENDED:
        return []
    named = ' and '.join(f'{r // 100}%' for r in used)
    return [f'GST at {named} ended for most goods and services on 22 September 2025. Check the rate before you send this.']


def _ask_old_date(field):
    """Money dated before the books begin is already inside the opening balances; an earlier financial year is often a slip."""
    def check(db, data, skip):
        from .chart_of_accounts import fy_start
        from .db import GLJournal
        day = _day(data.get(field))
        if not day:
            return []
        entity = data.get('entity_id')
        if type(entity) is not int:
            project = _project(db, data.get('project_id') if type(data.get('project_id')) is int else data.get('project'))
            entity = project.company_id if project is not None else None
        began = db.scalar(select(GLJournal.entry_date).where(GLJournal.entity_id == entity, GLJournal.source_event == 'OPENING_BALANCES')
                          .order_by(GLJournal.id.desc()).limit(1)) if entity else None
        if began and day.isoformat() < str(began):
            return [f'{_date_words(data[field])} is before your books begin ({_date_words(began)}). The opening balances already '
                    'cover it, so it would be counted twice. Check the date.']
        if day < fy_start(_today()):
            from .sales_routes import doc_year
            return [f'{_date_words(data[field])} is in an earlier financial year ({doc_year(day)}). Check the date.']
        return []
    return check


def _ask_transfer(db, data, skip):
    """Taking a bank or cash account below zero is possible (an overdraft), but never by accident."""
    from .chart_of_accounts import _posted_balance
    from .db import GLAccount
    source, amount = db.get(GLAccount, data['from_account_id']) if type(data.get('from_account_id')) is int else None, data.get('amount_paise')
    if source is None or type(amount) is not int:
        return []
    balance = _posted_balance(db, source.id)
    if amount <= balance:
        return []
    return [f'{source.name} holds {_signed(balance)}. This transfer of {inr(amount)} would take it to {_signed(balance - amount)}.']


def low_account(db, data, amount) -> list[str]:
    """Paying suppliers from a bank account that does not hold the money. Cash has its own warning."""
    from .chart_of_accounts import _posted_balance
    from .db import GLAccount, RegisteredBank
    bank = db.get(RegisteredBank, data['bank_id']) if type(data.get('bank_id')) is int else None
    ident = bank.gl_account_id if bank else data.get('paid_through_id')
    account = db.get(GLAccount, ident) if type(ident) is int else None
    if account is None or account.kind != 'bank' or type(amount) is not int:
        return []
    balance = _posted_balance(db, account.id)
    if amount <= balance:
        return []
    return [f'{account.name} holds {_signed(balance)} in the books. Paying {inr(amount)} would take it to {_signed(balance - amount)}.']


def _ask_pay(db, data, skip):
    return low_account(db, data, data.get('amount_paise'))


def _signed(paise: int) -> str:
    return ('−' if paise < 0 else '') + inr(abs(paise))


def _ask_asset(db, data, skip):
    from .fixed_assets import account_doubts
    return account_doubts(db, data)


def _both(*checks):
    return lambda db, data, skip: [said for check in checks for said in check(db, data, skip)]


def _ask_gst_of_unregistered(db, data) -> list[str]:
    """A supplier from before the GST treatment was asked for can hold a GSTIN and still read Unregistered."""
    if not any(type(x) is dict and (x.get('tax_rate_bps') or x.get('tax_amount_paise')) for x in data.get('lines') or []):
        return []
    from .db import Party
    supplier = db.get(Party, data.get('supplier_id')) if type(data.get('supplier_id')) is int else None
    if supplier is None:
        return []
    from .gst_treatment import supplier_treatment
    if supplier_treatment(db, supplier.id, data.get('bill_date'))['registration'] != 'unregistered':
        return []
    return [f'{supplier.name} is marked Unregistered, and an unregistered supplier cannot charge GST. If they are registered, '
            'correct the GST treatment in Contacts first. If not, enter this bill at 0% GST. Send it with GST anyway?']


def _ask_bill(db, data, skip):
    """A TDS section with no TDS is right below the yearly limit, and a mistake otherwise. Say which."""
    section = str(data.get('tds_section') or '').strip()
    if not section or data.get('tds_paise'):
        return []
    from .books_routes import tds_for_bill
    taxable = sum(int(ln.get('amount_paise') or 0) for ln in data.get('lines') or [] if isinstance(ln, dict))
    try:
        due = tds_for_bill(db, data.get('entity_id'), data.get('supplier_id'), section, taxable, data.get('bill_date'))
    except (LookupError, ValueError, TypeError):
        return []
    if due['tds_paise']:
        return [f'TDS section {section} is chosen but no TDS is taken off. It should be {inr(due["tds_paise"])} on this bill.']
    return [f'No TDS is taken off this bill, though section {section} is chosen. {due["plain_reason"]}']


def _ask_expense(db, data, skip):
    from .db import FinanceExpense, FinanceReversal

    day, amount = data.get('date'), data.get('amount_paise')
    if not day or type(amount) is not int:
        return []
    vendor, name = data.get('vendor_id'), data.get('no_vendor_name') or data.get('suggested_vendor_name')

    def matches(v, n):
        return (v == vendor) if (vendor or v) else _same(n, name)

    old = db.scalars(select(FinanceExpense).where(
        FinanceExpense.date == day, FinanceExpense.amount_paise == amount,
        ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists())).all()
    who = 'the same supplier' if vendor or name else 'no supplier named'
    if any(matches(e.vendor_id, e.no_vendor_name) for e in old):
        return [f'An expense of {inr(amount)} on {_date_words(day)} with {who} is already saved. Send this only if it is a second one.']
    for item in waiting_items(db, 'finance_expense', skip_item_id=skip):
        d = item.after_data or {}
        if d.get('date') == day and d.get('amount_paise') == amount and matches(
                d.get('vendor_id'), d.get('no_vendor_name') or d.get('suggested_vendor_name')):
            return [f'An expense of {inr(amount)} on {_date_words(day)} with {who} is already waiting for approval ({_wait(item)}). '
                    'Send this only if it is a second one.']
    return []


def _ask_bill_number(db, data, skip):
    """GST on an expense is claimed on the supplier's tax invoice, so its number is needed."""
    if str(data.get('reference_number') or '').strip().casefold() not in ('', 'cash'):
        return []
    if not any(isinstance(x, dict) and (x.get('tax_bps') or 0) > 0 for x in data.get('lines') or []):
        return []
    return ['This expense claims GST but has no bill number. Type the number printed on the supplier’s bill in Invoice#, so the claim can be matched.']


def _ask_order(db, data, skip):
    """An order that takes the project over its budget is allowed, but nobody should find out later."""
    from .operating_totals import amounts, portfolio_totals
    from .project_budget import budget_position

    project, amount = _project(db, data.get('project_id')), data.get('amount_paise')
    if project is None or type(amount) is not int:
        return []
    known = portfolio_totals(db, project.id)[0].get(project.id, amounts(0, 0))['known_costs_paise']
    left = budget_position(project, known)['remaining_paise']
    if left is None or amount <= left:
        return []
    if left <= 0:
        return [f'{project.name} is already over its budget by {inr(-left)}. This order adds {inr(amount)}.' if left < 0
                else f'{project.name} has no budget left. This order adds {inr(amount)}.']
    return [f'This order is {inr(amount - left)} more than the {inr(left)} left in the budget of {project.name}.']


def _project(db, ident):
    p = db.get(Project, ident) if type(ident) is int else None
    return p if p is not None and not p.deleted_at else None


def _ask_project(db, data, skip):
    out, today = [], _today()
    project = _project(db, data.get('id'))
    out += _ask_person(db, data.get('manager'), project.manager if project is not None else '', 'They will not see this project.')
    budget, contract = data.get('amount_paise'), data.get('contract_value_paise', getattr(project, 'contract_value_paise', None))
    if type(budget) is int and type(contract) is int and 0 < contract < budget:
        from .project_budget import effective_budget_paise
        if project is None or budget != effective_budget_paise(project) or contract != project.contract_value_paise:
            out.append(f'The spending budget, {inr(budget)}, is more than the contract value, {inr(contract)}. The project would lose money if all of it is spent.')
    end = _day(data.get('end_date'))
    if end and end < today and (project is None or project.end_date != data['end_date']):
        out.append(f'The target end date, {_date_words(data["end_date"])}, has already passed.')
    stage = data.get('stage')
    from .project_budget import is_closed_stage
    handing_over = bool(stage) and str(stage).casefold().startswith('handover') and project is not None and stage != project.stage
    if project is not None and stage and (is_closed_stage(stage) or handing_over) and not is_closed_stage(project.stage):
        out += closing_questions(db, project, stage)
    return out


def closing_questions(db, project, stage) -> list[str]:
    """What is still open on a project someone is about to finish."""
    from sqlalchemy import func
    from .db import SalesInvoice, Task
    from .operating_totals import amounts, portfolio_totals
    from .project_budget import budget_position
    from .sales_receipts import invoice_outstanding
    from .work_rules_core import CLOSED_TASK_STATUSES

    out = []
    owed = sum(invoice_outstanding(db, i) for i in db.scalars(select(SalesInvoice.id).where(
        SalesInvoice.project_id == project.id, SalesInvoice.journal_id.is_not(None))))
    if owed > 0:
        out.append(f'The client still owes {inr(owed)}.')
    open_tasks = db.scalar(select(func.count(Task.id)).where(
        Task.project_id == project.id, Task.deleted_at.is_(None), Task.status.not_in(tuple(CLOSED_TASK_STATUSES)))) or 0
    if open_tasks:
        out.append(f'{open_tasks} task{" is" if open_tasks == 1 else "s are"} not finished.')
    from .project_page import _open_snags
    snags = len(_open_snags(db, [project.id]))
    if snags:
        out.append(f'{snags} snag{" is" if snags == 1 else "s are"} still open.')
    known = portfolio_totals(db, project.id)[0].get(project.id, amounts(0, 0))['known_costs_paise']
    position = budget_position(project, known)
    if position['over_budget']:
        out.append(f'The project is {inr(-position["remaining_paise"])} over its budget.')
    return [f'{project.name} is moving to {stage}.', *out] if out else []


def _ask_task_dates(db, data, skip):
    """A new due date that has already passed makes the task late the moment it is saved."""
    from .db import Task
    from .work_rules_core import CLOSED_TASK_STATUSES
    due, task = _day(data.get('due_date')), db.get(Task, data['id']) if type(data.get('id')) is int else None
    if not due or due >= _today() or data.get('status') in CLOSED_TASK_STATUSES:
        return []
    if task is not None and (task.due_date == data['due_date'] or task.status in CLOSED_TASK_STATUSES):
        return []
    return [f'The due date, {_date_words(data["due_date"])}, has already passed, so this task starts late.']


def _ask_time(db, data, skip):
    day = _day(data.get('work_date'))
    if day and (_today() - day).days > OLD_TIME_DAYS:
        return [f'This time is for {_date_words(data["work_date"])}, more than a month ago. Check the date.']
    if day and type(data.get('user_id')) is not int:
        from .time_rules import holiday_dates, week_off
        from .time_rules_core import day_off_words
        why = day_off_words(day, week_off(db), holiday_dates(db, _sender_id(db, skip)))
        if why:
            return [f'{_date_words(data["work_date"])} is {why}. Time you worked on it counts, and it earns comp-off leave once a manager approves it. Is the date right?']
    return []


def _sender_id(db, item_id):
    """Who is sending the request an item is on, or None: a holiday belongs to the state a person works in."""
    item = db.get(ApprovalTicketItem, item_id) if item_id else None
    ticket = db.get(ApprovalTicket, item.ticket_id) if item is not None else None
    return ticket.submitter_id if ticket is not None else None


def _ask_repeating(db, data, skip):
    day = _day(data.get('next_run_date'))
    if day and day < _today():
        return [f'The first date, {_date_words(data["next_run_date"])}, has already passed. '
                'Every date missed since then will be waiting to be made.']
    return []


def _ask_rule(db, data, skip):
    if data.get('event') != 'daily':
        return []
    from .universal_engine import daily_rule_matches
    n = daily_rule_matches(db, data)
    records = 'record matches' if n == 1 else 'records match'
    if n and isinstance(data.get('action'), dict):
        from .improve_wiring import RULE_REQUEST_ITEMS
        asks = -(-n // RULE_REQUEST_ITEMS)
        return [f'{n} {records} this rule today, so it will propose {n} {"change" if n == 1 else "changes"} the first time it runs, '
                f'in {asks} {"request" if asks == 1 else "requests"} in the Inbox.']
    return [f'{n} {records} this rule today, so it will show {n} notices the first time it runs.'] if n >= 10 else []


_QUESTIONS = {
    'metadata_workflow': _ask_rule,
    'sales_receipt': _ask_receipt, 'sales_credit_note': _ask_credit, 'sales_invoice': _ask_invoice, 'sales_quote': _ask_rates,
    'finance_direct_bill': _both(lambda db, data, skip: _ask_gst_of_unregistered(db, data), _ask_bill, _ask_rates, _ask_old_date('bill_date')),
    'finance_expense': _both(_ask_expense, _ask_bill_number, _ask_old_date('date')), 'finance_po': _ask_order,
    'finance_payment': _ask_pay, 'finance_direct_bill_payment': _ask_pay, 'finance_advance': _ask_pay,
    'finance_transfer': _both(_ask_transfer, _ask_old_date('transfer_date')), 'finance_manual_journal': _ask_old_date('entry_date'),
    'finance_asset_register': _ask_asset,
    'create_project': _ask_project, 'update_project': _ask_project, 'create_task': _both(_ask_task, _ask_task_dates), 'update_task': _both(_ask_task, _ask_task_dates), 'time_log': _ask_time, 'time_edit': _ask_time,
    'finance_recurring_entry': _ask_repeating,
}
