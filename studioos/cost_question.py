"""'How much did we spend on cement at Harbour House?': added up here from posted Books entries, never by the AI.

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

_PERIOD = re.compile(r'\b(?:in\s+|for\s+)?(this month|last month|this year|is mahine|pichhle mahine|pichle mahine|today|so far|till now|until now|ab tak|in total|total)\b', re.I)
_ENGLISH = (
    re.compile(r'^(?:what|how much)(?:\s+money)?\s+(?:did|have|has)\s+(?:we|i|the (?:studio|office|company))\s+(?:spent|spend|paid|pay)\s+(?:on|for)\s+(?P<thing>.+)$', re.I),
    re.compile(r'^(?:what|how much)\s+(?:was|is|has been|got)\s+spent\s+(?:on|for)\s+(?P<thing>.+)$', re.I),
    re.compile(r'^(?:total\s+)?(?P<thing>.+?)\s+(?:pe|par|per|ka|ke liye)\s+(?:kitna|kitne|total|kul)?\s*(?:kharcha|kharch|paisa|paise|spend)(?:\s+(?:kitna|kitne))?(?:\s+(?:hua|huaa|gaya|gaye|laga|lage|kiya|hai|tha))*$', re.I),
)
_JOIN = re.compile(r'\s+(?:for|at|in|on|ke liye|me|mein|ka|ke|ki)\s*$', re.I)
_LEAD = re.compile(r'^(?:for|at|in|on|the|our|any|all|some|me|mein)\s+', re.I)
_NOT_A_THING = re.compile(r'\b(?:this|that|it|project|projects|site|everything|anything|and|or|per|each|every|budget|profit|than|between|from|since|week|quarter|'
                          r'yesterday|january|february|march|april|may|june|july|august|september|october|november|december|20\d\d|average|most|salary|salaries|wages)\b', re.I)


def read(message, project_names=()):
    """{'thing', 'project', 'period'}, or None when this is not a plain 'how much on X' question."""
    text = ' '.join(str(message or '').split()).strip(' ?.!')
    if len(text) > 200:
        return None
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
    text = ' '.join(text.split()).strip(' ?,')
    match = next(filter(None, (pattern.match(text) for pattern in _ENGLISH)), None)
    if not match:
        return None
    thing = _LEAD.sub('', _JOIN.sub('', match['thing'].strip()))
    if not thing or len(thing) > 60 or _NOT_A_THING.search(thing) or re.search(r'\d', thing):
        return None
    if re.search(r'\s(?:for|at|in|on|to|by|with)\s', thing, re.I):
        return None                                     # a place or person we could not recognise: do not answer for the whole office
    return {'thing': thing, 'project': project, 'period': period if period in ('this month', 'last month', 'this year', 'today') else None}


def _dates(period, today):
    if period == 'today':
        return today, today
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


def spent(db, thing, project_ids=None, start=None, end=None):
    """{'by_company': {id: paise}, 'entries': n, 'mixed': [paise]} for posted entries that name ``thing``.

    A reversal carries the words of the entry it undoes, so the two cancel out. A supplier bill line posts together with
    others on the same account, so a bill that mixes the thing with something else is counted apart, never guessed."""
    names = _names(thing)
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
    if project_ids is not None:
        query = query.where(GLLine.project_id.in_(project_ids))
    if start:
        query = query.where(day >= start.isoformat(), day <= end.isoformat())
    by_company, entries, mixed = {}, {}, {}
    for journal, entity, account, project, side, paise, account_name in db.execute(query):
        signed = int(paise) if side == 'debit' else -int(paise)
        origin = undone.get(journal, journal)
        lines = bills.get((origin, account, project), [])
        if names(account_name) or origin in named or (lines and all(lines)):
            by_company[entity] = by_company.get(entity, 0) + signed
            entries[origin] = entries.get(origin, 0) + signed
        elif any(lines):
            mixed[origin] = mixed.get(origin, 0) + signed
    return {'by_company': by_company, 'entries': sum(1 for total in entries.values() if total), 'mixed': [total for total in mixed.values() if total]}


def answer(db, user, message, today=None):
    """The reply for a cost question, or None so the rest of chat answers."""
    if user.role not in FINANCE_READ or not re.search(r'\b(?:spen[dt]|paid|pay|kharcha?|pais[ae])\b', str(message or ''), re.I):
        return None
    allowed = visible_project_ids(db, user)
    projects = [(row.id, row.name) for row in db.scalars(select(Project).where(Project.deleted_at.is_(None)))
                if allowed is None or row.id in allowed]
    asked = read(message, [name for _, name in projects])
    if not asked:
        return None
    from .chart_of_accounts import local_today
    ids = [ident for ident, name in projects if name == asked['project']] if asked['project'] else None if allowed is None else sorted(allowed)
    start, end = _dates(asked['period'], today or local_today())
    got = spent(db, asked['thing'], ids, start, end)
    where = f' at {asked["project"]}' if asked['project'] else ' across your projects' if allowed is not None else ' in all'
    when = f' from {start.day} {start:%b %Y} to {end.day} {end:%b %Y}' if start and start != end else ' today' if start else ''
    total, count = sum(got['by_company'].values()), got['entries']
    if count:
        text = f'{inr(total)} on {asked["thing"]}{where}{when}, from {count} saved {"entry" if count == 1 else "entries"}.'
        if len(got['by_company']) > 1:
            names = dict(db.execute(select(AccountingEntity.id, AccountingEntity.name)).all())
            text += ' ' + ', '.join(f'{names.get(ident)}: {inr(paise)}' for ident, paise in got['by_company'].items()) + '.'
    else:
        text = f'No saved cost names {asked["thing"]}{where}{when}.'
    if got['mixed']:
        n = len(got['mixed'])
        text += (f' {n} supplier {"bill mixes" if n == 1 else "bills mix"} {asked["thing"]} with other things ({inr(sum(got["mixed"]))}), '
                 'so I have not counted ' + ('it.' if n == 1 else 'them.'))
    return text + f' I counted entries whose account, category or note says “{asked["thing"]}”. Drafts waiting for approval are not counted.'
