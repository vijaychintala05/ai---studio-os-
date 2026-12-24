"""'How much did we spend on cement at Harbour House?' and 'How much did we pay ABC Suppliers?': added up here from posted
Books entries, never by the AI.

It reads the same posted expense lines as the project cost screens (operating_totals). An entry counts when its account,
its category or its own words name the thing asked about. Read only.
"""
from __future__ import annotations

import datetime as dt
import re

from sqlalchemy import String, cast, func, select

from .access import visible_project_ids
from .db import (
    AccountingEntity, FinanceDirectBill, FinanceDirectBillLine, FinanceExpense, FinanceExpenseCategory, FinanceReversal,
    FinanceTextEntry, GLAccount, GLJournal, GLLine, Project,
)
from .money_format import inr
from .operating_totals import _posted_expenses
from .security import FINANCE_READ

_MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')
_MONTH_NAMES = '|'.join(f'{name}|{name[:3]}' for name in _MONTHS) + '|sept'
# "in March", "March 2026", "March mein": the word alone ("may", "march past") is not taken as a month.
_MONTH = re.compile(rf'\b(?:(?:in|during|for)\s+(?P<a>{_MONTH_NAMES})(?:\s+(?P<ay>20\d\d))?|(?P<b>{_MONTH_NAMES})\s+(?P<by>20\d\d)(?:\s+(?:me|mein))?|(?P<c>{_MONTH_NAMES})\s+(?:me|mein))\b', re.I)
_PERIOD = re.compile(r'\b(?:in\s+|for\s+)?(this month|last month|this year|is mahine|pichhle mahine|pichle mahine|today|yesterday|this week|last week|so far|till now|until now|ab tak|in total|total)\b', re.I)
_ENGLISH = (
    re.compile(r'^(?:what|how much)(?:\s+money)?\s+(?:did|have|has)\s+(?:we|i|the (?:studio|office|company))\s+(?:spent|spend|paid|pay)\s+(?:on|for)\s+(?P<thing>.+)$', re.I),
    re.compile(r'^(?:what|how much)\s+(?:was|is|has been|got)\s+spent\s+(?:on|for)\s+(?P<thing>.+)$', re.I),
    re.compile(r'^(?:total\s+)?(?P<thing>.+?)\s+(?:pe|par|per|ka|ke liye)\s+(?:kitna|kitne|total|kul)?\s*(?:kharcha|kharch|paisa|paise|spend)(?:\s+(?:kitna|kitne))?(?:\s+(?:hua|huaa|gaya|gaye|laga|lage|kiya|hai|tha))*$', re.I),
)
_JOIN = re.compile(r'\s+(?:for|at|in|on|ke liye|me|mein|ka|ke|ki)\s*$', re.I)
_LEAD = re.compile(r'^(?:for|at|in|on|the|our|any|all|some|me|mein)\s+', re.I)
_NOT_A_THING = re.compile(r'\b(?:this|that|it|project|projects|site|everything|anything|or|per|each|every|budget|profit|than|between|from|since|week|quarter|'
                          r'yesterday|january|february|march|april|may|june|july|august|september|october|november|december|20\d\d|average|most|salary|salaries|wages)\b', re.I)


def read(message, project_names=()):
    """{'thing', 'project', 'period'}, or None when this is not a plain 'how much on X' question."""
    text, project, period = _where_and_when(message, project_names)
    match = next(filter(None, (pattern.match(text) for pattern in _ENGLISH)), None)
    if not match:
        return None
    thing = _LEAD.sub('', _JOIN.sub('', match['thing'].strip()))
    if not thing or len(thing) > 60 or _NOT_A_THING.search(thing) or re.search(r'\d', thing):
        return None
    if re.search(r'\s(?:for|at|in|on|to|by|with)\s', thing, re.I):
        return None                                     # a place or person we could not recognise: do not answer for the whole office
    return {'thing': thing, 'project': project, 'period': period}


_PAID = (
    re.compile(r'^(?:what|how much)(?:\s+money)?\s+(?:did|have|has)\s+(?:we|i|the (?:studio|office|company))\s+(?:paid|pay|given|give)(?:\s+to)?\s+(?P<who>.+)$', re.I),
    re.compile(r'^(?:what|how much)(?:\s+money)?\s+(?:was|is|has been|got)\s+paid\s+to\s+(?P<who>.+)$', re.I),
    re.compile(r'^(?:total\s+)?paid\s+to\s+(?P<who>\D+)$', re.I),
    re.compile(r'^(?P<who>.+?)\s+ko\s+(?:total\s+|ab tak\s+)?(?:kitna|kitne)(?:\s+(?:paisa|paise|payment))?\s+(?:diy[ae]|pay kiy[ae])(?:\s+(?:hai|hain|gaya|gaye))*$', re.I),
)


def read_payee(message, project_names=()):
    """{'who', 'project', 'period'} for 'how much did we pay X', else None. Whether X is a supplier is checked by the caller."""
    text, project, period = _where_and_when(message, project_names)
    match = next(filter(None, (pattern.match(text) for pattern in _PAID)), None)
    who = _JOIN.sub('', match['who'].strip()) if match else ''
    if not 2 <= len(who) <= 120 or re.match(r'(?:for|on)\b', who, re.I):
        return None
    return {'who': re.sub(r'^the\s+', '', who, flags=re.I), 'project': project, 'period': period}


def _where_and_when(message, project_names):
    """The question without its project and its period, and the two of them. The text is empty when it is too long to be one."""
    text = ' '.join(str(message or '').split()).strip(' ?.!')
    if len(text) > 200:
        return '', None, None
    project = next((name for name in sorted(project_names, key=len, reverse=True)
                    if re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', text, re.I)), None)
    if project:
        text = re.sub(r'(?:\b(?:for|at|in|on)\s+)?(?<!\w)' + re.escape(project) + r'(?!\w)(?:\s+(?:ke liye|mein|me|pe|par|ka|ke|ki)\b(?=.*\bkharch))?', ' ', text, flags=re.I)
        text = re.sub(r'\b(?:for|at|in|on)\s+(?:this|the|that)\s+(?:project|site)\b', ' ', text, flags=re.I)
    period = None
    found = _PERIOD.search(text)
    if found:
        period = {'is mahine': 'this month', 'pichhle mahine': 'last month', 'pichle mahine': 'last month'}.get(found[1].lower(), found[1].lower())
        text = text[:found.start()] + ' ' + text[found.end():]
    else:
        month = _MONTH.search(text)
        if month:
            name, year = month['a'] or month['b'] or month['c'], month['ay'] or month['by']
            period = _MONTHS[next(n for n, full in enumerate(_MONTHS) if full.startswith(name[:3].lower()))] + (f' {year}' if year else '')
            text = text[:month.start()] + ' ' + text[month.end():]
    known = ('this month', 'last month', 'this year', 'today', 'yesterday', 'this week', 'last week')
    return ' '.join(text.split()).strip(' ?,'), project, period if period and (period in known or period.split()[0] in _MONTHS) else None


def _dates(period, today):
    if period == 'today':
        return today, today
    if period == 'yesterday':
        return (today - dt.timedelta(days=1),) * 2
    if period in ('this week', 'last week'):
        monday = today - dt.timedelta(days=today.weekday())
        return (monday, today) if period == 'this week' else (monday - dt.timedelta(days=7), monday - dt.timedelta(days=1))
    if period and period.split()[0] in _MONTHS:         # the latest one that has begun, unless the year was said
        name, _, year = period.partition(' ')
        month = _MONTHS.index(name) + 1
        start = dt.date(int(year) if year else today.year - (month > today.month), month, 1)
        end = (start + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)
        return start, max(start, min(end, today))
    if period == 'this year':
        return dt.date(today.year if today.month >= 4 else today.year - 1, 4, 1), today
    if period == 'this month':
        return today.replace(day=1), today
    if period == 'last month':
        end = today.replace(day=1) - dt.timedelta(days=1)
        return end.replace(day=1), end
    return None, None


def _names(thing):
    """A test for 'these words name the thing': every word asked about, whole, in either singular or plural."""
    words = [re.sub(r's$', '', w) if len(w) > 3 else w for w in re.findall(r'\w+', thing.casefold()) if w not in ('the', 'of', 'cost', 'costs', 'expense', 'expenses')]
    patterns = [re.compile(r'\b' + re.escape(w) + r'(?:s|es)?\b') for w in words]
    return lambda *texts: bool(patterns) and any(all(p.search(str(text or '').casefold()) for p in patterns) for text in texts)


def _things(db, thing):
    """['cement', 'steel'] for "cement and steel", but one thing when an account or category has that very name."""
    parts = [part.strip() for part in re.split(r'\s*,\s*(?:and\s+)?|\s+(?:and|aur)\s+|\s*&\s*', thing, flags=re.I) if part.strip()]
    if len(parts) < 2 or any(name and name.casefold() == thing.casefold()
                             for model in (GLAccount, FinanceExpenseCategory) for name in db.scalars(select(model.name))):
        return [thing]
    return list(dict.fromkeys(parts))


def spent(db, things, project_ids=None, start=None, end=None):
    """{'by_company': {id: paise}, 'entries': n, 'mixed': [paise]} for posted entries that name any of ``things``.

    A reversal carries the words of the entry it undoes, so the two cancel out. A supplier bill line posts together with
    others on the same account, so a bill that mixes the thing with something else is counted apart, never guessed."""
    tests = [_names(thing) for thing in ([things] if isinstance(things, str) else things)]
    def names(*texts): return any(test(*texts) for test in tests)
    undone = dict(db.execute(select(FinanceReversal.reversal_journal_id, FinanceReversal.original_journal_id)).all())
    named = {row for row, *texts in db.execute(
        select(FinanceExpense.journal_id, FinanceExpense.note, FinanceExpenseCategory.name)
        .join(FinanceExpenseCategory, FinanceExpenseCategory.id == FinanceExpense.category_id, isouter=True)) if names(*texts)}
    named |= {journal for journal, text, slots in db.execute(select(FinanceTextEntry.journal_id, FinanceTextEntry.narration, FinanceTextEntry.slots)
                                                             .where(FinanceTextEntry.journal_id.is_not(None)))
              if names((slots or {}).get('item') or text)}
    bills = {}                                          # (journal, account, project) -> [does each line name it?]
    for journal, note, account, project, text in db.execute(
            select(FinanceDirectBill.journal_id, FinanceDirectBill.note, FinanceDirectBillLine.account_id, FinanceDirectBillLine.project_id,
                   FinanceDirectBillLine.description)
            .join(FinanceDirectBillLine, FinanceDirectBillLine.bill_id == FinanceDirectBill.id)
            .where(FinanceDirectBill.journal_id.is_not(None))):
        bills.setdefault((journal, account, project), []).append(names(text or note))
    day = func.coalesce(GLJournal.entry_date, cast(func.date(GLJournal.posted_at), String))
    query = _posted_expenses(GLJournal.id, GLJournal.entity_id, GLLine.account_id, GLLine.project_id, GLLine.side, GLLine.amount_paise, GLAccount.name)
    dates = (day >= start.isoformat(), day <= end.isoformat()) if start else ()
    # A bill shared between projects on one account posts with no project: read each project's part instead.
    from .project_split import split_costs
    shared = split_costs(db, GLAccount.kind == 'expense', *dates)
    query = query.where(*dates, GLLine.id.not_in([cost.line.id for cost in shared]))
    if project_ids is not None:
        query = query.where(GLLine.project_id.in_(project_ids))
    posted = [*db.execute(query), *((c.journal.id, c.journal.entity_id, c.account.id, project, c.line.side, paise, c.account.name)
                                    for c in shared for project, paise in c.parts.items()
                                    if project_ids is None or (project is not None and project in project_ids))]
    by_company, entries, mixed = {}, {}, {}
    for journal, entity, account, project, side, paise, account_name in posted:
        signed = int(paise) if side == 'debit' else -int(paise)
        origin = undone.get(journal, journal)
        lines = bills.get((origin, account, project), [])
        if names(account_name) or origin in named or (lines and all(lines)):
            by_company[entity] = by_company.get(entity, 0) + signed
            entries[origin] = entries.get(origin, 0) + signed
        elif any(lines):
            mixed[origin] = mixed.get(origin, 0) + signed
    return {'by_company': by_company, 'entries': sum(1 for total in entries.values() if total), 'mixed': [total for total in mixed.values() if total]}


def _place_and_time(allowed, project, start, end):
    where = f' at {project}' if project else ' across your projects' if allowed is not None else ' in all'
    if not start:
        return where, ''
    if start == end:
        return where, f' on {start.day} {start:%b %Y}'
    return where, f' from {start.day} {start:%b %Y} to {end.day} {end:%b %Y}'


def _typed_payment_owner(party_id, journal_parties):
    """The approved identity wins; a legacy record can use an unambiguous ledger link."""
    if party_id is not None:
        return party_id
    return next(iter(journal_parties)) if len(journal_parties) == 1 else None


def paid_to(db, supplier, project_ids=None, start=None, end=None, unlinked=None):
    """[(what, paise, how many)] of money that went to one saved supplier: bill payments from their own account statement,
    advances, expenses and payments typed as text. An advance used on a bill is counted once, when it was paid.
    If supplied, unlinked receives legacy journal IDs with no unambiguous supplier identity."""
    from .db import FinanceSupplierAdvance, FinanceSupplierCashAdvance, GLPostingRecipe
    from .supplier_account import supplier_account
    first, last = (start.isoformat(), end.isoformat()) if start else (None, None)
    standing = lambda column: column.is_not(None) & column.not_in(select(FinanceReversal.original_journal_id))
    def within(query, day, project):
        if first:
            query = query.where(day >= first, day <= last)
        return query if project_ids is None else query.where(project.in_(project_ids))
    account = supplier_account(db, supplier.id, allowed_projects=project_ids, date_from=first, date_to=last)
    found = {'bill payments': [row['credit_paise'] for row in account['activity'] if row['kind'] == 'payment'], 'advances': []}
    for model in (FinanceSupplierAdvance, FinanceSupplierCashAdvance):
        day = func.coalesce(model.payment_date, GLJournal.entry_date, cast(func.date(GLJournal.posted_at), String))
        found['advances'] += db.scalars(within(select(model.amount_paise).join(GLJournal, GLJournal.id == model.journal_id).where(
            model.supplier_id == supplier.id, standing(model.journal_id)), day, model.project_id)).all()
    found['expenses'] = db.scalars(within(select(FinanceExpense.amount_paise).where(
        FinanceExpense.vendor_id == supplier.id, standing(FinanceExpense.journal_id)), FinanceExpense.date, FinanceExpense.project_id)).all()
    # An Expense paid card also posts through FinanceTextEntry. Link it by the
    # approved supplier ID, not the words in the chat, and apply the same date,
    # project and reversal filters as the ordinary expense register.
    found['typed expenses'] = db.scalars(within(select(FinanceTextEntry.total_paise)
        .join(GLPostingRecipe, GLPostingRecipe.id == FinanceTextEntry.recipe_id).where(
            GLPostingRecipe.key == 'expense', FinanceTextEntry.party_id == supplier.id,
            standing(FinanceTextEntry.journal_id)), FinanceTextEntry.entry_date, FinanceTextEntry.project_id)).all()
    typed = db.execute(within(select(FinanceTextEntry.total_paise, FinanceTextEntry.party_id, FinanceTextEntry.journal_id)
        .join(GLPostingRecipe, GLPostingRecipe.id == FinanceTextEntry.recipe_id).where(
            GLPostingRecipe.key == 'vendor_payment', standing(FinanceTextEntry.journal_id)),
        FinanceTextEntry.entry_date, FinanceTextEntry.project_id)).all()
    legacy = {journal for _, party, journal in typed if party is None}
    links = {}
    if legacy:
        for journal, vendor_id, party_id in db.execute(select(GLLine.journal_id, GLLine.supplier_id, GLLine.party_id)
                                                      .where(GLLine.journal_id.in_(legacy))):
            links.setdefault(journal, set()).update(p for p in (vendor_id, party_id) if p is not None)
    found['typed payments'] = []
    for paise, party, journal in typed:
        owner = _typed_payment_owner(party, links.get(journal, set()))
        if owner == supplier.id:
            found['typed payments'].append(paise)
        elif owner is None and unlinked is not None:
            # The name in the original message is not proof of identity after
            # a rename or re-use. Report this limitation rather than guess.
            unlinked.append(journal)
    return [(what, int(sum(rows)), len(rows)) for what, rows in found.items() if rows]


def _paid_answer(db, user, message, projects, allowed, today):
    asked = read_payee(message, [name for _, name in projects])
    if not asked:
        return None
    from .books_chat import _visible_vendors
    wanted, rows = asked['who'].casefold(), list(_visible_vendors(db, user))
    same = [row for row in rows if row.name.strip().casefold() == wanted]
    words = set(re.findall(r'\w+', wanted))
    matches = same or [row for row in rows if words and words <= set(re.findall(r'\w+', row.name.casefold()))]
    if not matches:
        return None                                     # not a saved supplier: the rest of chat answers
    if len(matches) > 1:
        return 'More than one supplier fits that name: ' + ', '.join(sorted(row.name for row in matches)[:6]) + '. Ask again with the full name.'
    supplier = matches[0]
    ids = [ident for ident, name in projects if name == asked['project']] if asked['project'] else None if allowed is None else sorted(allowed)
    start, end = _dates(asked['period'], today)
    where, when = _place_and_time(allowed, asked['project'], start, end)
    unlinked = []
    found = paid_to(db, supplier, ids, start, end, unlinked=unlinked)
    tail = ' Drafts waiting for approval and bills not yet paid are not counted. Refunds from a supplier are not taken off.'
    if unlinked:
        tail += ' Some older typed payments in this scope have no confirmed supplier link, so they are not included. Check the ledger.'
    if not found:
        qualifier = 'confirmed' if unlinked else 'saved'
        return f'No {qualifier} payment to {supplier.name}{where}{when}.' + tail
    text = f'{inr(sum(paise for _, paise, _ in found))} paid to {supplier.name}{where}{when}'
    return text + ': ' + ', '.join(f'{inr(paise)} in {what} ({count})' for what, paise, count in found) + '.' + tail


def answer(db, user, message, today=None):
    """The reply for a cost question, or None so the rest of chat answers."""
    if user.role not in FINANCE_READ or not re.search(r'\b(?:spen[dt]|paid|pay|give|given|diy[ae]|kharcha?|pais[ae])\b', str(message or ''), re.I):
        return None
    from .chart_of_accounts import local_today
    today = today or local_today()
    allowed = visible_project_ids(db, user)
    projects = [(row.id, row.name) for row in db.scalars(select(Project).where(Project.deleted_at.is_(None)))
                if allowed is None or row.id in allowed]
    asked = read(message, [name for _, name in projects])
    if not asked:
        return _paid_answer(db, user, message, projects, allowed, today)
    ids = [ident for ident, name in projects if name == asked['project']] if asked['project'] else None if allowed is None else sorted(allowed)
    start, end = _dates(asked['period'], today)
    things = _things(db, asked['thing'])
    got = spent(db, things, ids, start, end)
    where, when = _place_and_time(allowed, asked['project'], start, end)
    total, count = sum(got['by_company'].values()), got['entries']
    if count:
        text = f'{inr(total)} on {asked["thing"]}{where}{when}, from {count} saved {"entry" if count == 1 else "entries"}.'
        if len(things) > 1:
            each = {thing: sum(spent(db, thing, ids, start, end)['by_company'].values()) for thing in things}
            text += ' ' + ', '.join(f'{thing}: {inr(paise)}' for thing, paise in each.items()) + '.'
            if sum(each.values()) != total:
                text += ' An entry that names more than one of them is counted once in the total.'
        if len(got['by_company']) > 1:
            names = dict(db.execute(select(AccountingEntity.id, AccountingEntity.name)).all())
            text += ' ' + ', '.join(f'{names.get(ident)}: {inr(paise)}' for ident, paise in got['by_company'].items()) + '.'
    else:
        text = f'No saved cost names {" or ".join(things)}{where}{when}.'
    if got['mixed']:
        n = len(got['mixed'])
        text += (f' {n} supplier {"bill mixes" if n == 1 else "bills mix"} {asked["thing"]} with other things ({inr(sum(got["mixed"]))}), '
                 'so I have not counted ' + ('it.' if n == 1 else 'them.'))
    return text + ' I counted entries whose account, category or note says ' + ' or '.join(f'“{thing}”' for thing in things) + '. Drafts waiting for approval are not counted.'
