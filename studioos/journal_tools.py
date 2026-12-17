"""Plan 17.3: journal templates, copy, import, print, reversing on a date, and the year-end adjustments view.
Every posting still goes through an approved `finance_manual_journal` ticket item; nothing here posts by itself."""
from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from .chart_of_accounts import chart_rows, local_date
from .db import (AccountingEntity, FinanceAutoReversal, FinanceJournalTemplate, FinanceManualJournal, GLAccount, GLLine, User)
from .validators import day_or_none

MAX_TEMPLATES = 50
MAX_IMPORT_JOURNALS = 50
LINE_KEYS = {'account_id', 'side', 'amount_paise', 'project_id', 'supplier_id'}


def _key(prefix: str, suffix: str) -> str:
    return re.sub(r'[^A-Za-z0-9_.:-]', '', f'{prefix}:{suffix}')[:120]


def clean_lines(db: Session, entity_id: int, lines) -> list[dict]:
    if not isinstance(lines, list) or not 2 <= len(lines) <= 50:
        raise ValueError('A journal needs between 2 and 50 lines.')
    out, debit, credit = [], 0, 0
    for ln in lines:
        if not isinstance(ln, dict) or set(ln) - LINE_KEYS or ln.get('side') not in ('debit', 'credit'):
            raise ValueError('Each line needs an account, a side (debit or credit) and an amount.')
        amt, aid = ln.get('amount_paise'), ln.get('account_id')
        if type(amt) is not int or amt <= 0 or type(aid) is not int:
            raise ValueError('Each line needs an account and an amount above zero (in paise).')
        a = db.get(GLAccount, aid)
        if a is None or a.entity_id != entity_id:
            raise ValueError('An account does not belong to this company.')
        debit += amt if ln['side'] == 'debit' else 0
        credit += amt if ln['side'] == 'credit' else 0
        out.append({k: v for k, v in ln.items() if v is not None})
    if debit != credit:
        raise ValueError(f'The journal does not balance: debits {debit} paise, credits {credit} paise.')
    return out


# ---------- templates
def save_template(db: Session, user: User, *, entity_id: int, name: str, narration: str, lines) -> FinanceJournalTemplate:
    if db.get(AccountingEntity, entity_id) is None:
        raise ValueError('Choose a company.')
    name = (name or '').strip()
    if not 2 <= len(name) <= 120:
        raise ValueError('Name the template (2 to 120 characters).')
    if db.scalar(select(FinanceJournalTemplate.id).where(FinanceJournalTemplate.owner_id == user.id, FinanceJournalTemplate.retired.is_(False))
                 .offset(MAX_TEMPLATES - 1).limit(1)):
        raise ValueError(f'You can keep up to {MAX_TEMPLATES} templates. Remove one first.')
    row = FinanceJournalTemplate(owner_id=user.id, entity_id=entity_id, name=name, narration=(narration or '')[:400], lines=clean_lines(db, entity_id, lines))
    db.add(row); db.flush()
    return row


def my_templates(db: Session, user: User, entity_id: int | None = None) -> list[FinanceJournalTemplate]:
    q = select(FinanceJournalTemplate).where(FinanceJournalTemplate.owner_id == user.id, FinanceJournalTemplate.retired.is_(False)).order_by(FinanceJournalTemplate.id)
    if entity_id is not None:
        q = q.where(FinanceJournalTemplate.entity_id == entity_id)
    return list(db.scalars(q))


def retire_template(db: Session, user: User, template_id: int) -> None:
    t = db.get(FinanceJournalTemplate, template_id)
    if t is None or t.owner_id != user.id:
        raise ValueError('Template not found.')
    t.retired = True


def template_payload(db: Session, user: User, template_id: int, entry_date: str, reference: str, request_key: str) -> dict:
    t = db.get(FinanceJournalTemplate, template_id)
    if t is None or t.owner_id != user.id or t.retired:
        raise ValueError('Template not found.')
    return {'entity_id': t.entity_id, 'entry_date': entry_date, 'reference': (reference or '')[:120], 'narration': t.narration or t.name,
            'lines': clean_lines(db, t.entity_id, t.lines), 'idempotency_key': _key(f'journal:{user.id}', request_key)}


# ---------- copy
def posted_lines(db: Session, mj: FinanceManualJournal) -> list[dict]:
    rows = db.scalars(select(GLLine).where(GLLine.journal_id == mj.journal_id).order_by(GLLine.id)).all()
    return [{k: v for k, v in {'account_id': r.account_id, 'side': r.side, 'amount_paise': r.amount_paise,
                               'project_id': r.project_id, 'supplier_id': r.supplier_id}.items() if v is not None} for r in rows]


def copy_payload(db: Session, user: User, manual_journal_id: int, entry_date: str, request_key: str) -> dict:
    mj = db.get(FinanceManualJournal, manual_journal_id)
    if mj is None or not mj.journal_id:
        raise ValueError('Journal not found.')
    return {'entity_id': mj.entity_id, 'entry_date': entry_date, 'reference': mj.reference or '', 'narration': mj.narration,
            'lines': clean_lines(db, mj.entity_id, posted_lines(db, mj)), 'idempotency_key': _key(f'journal:{user.id}', request_key)}


# ---------- reversing on a date
def reverse_payload(db: Session, mj: FinanceManualJournal, reverse_on: str, owner_id: int) -> dict:
    flipped = [{**ln, 'side': 'credit' if ln['side'] == 'debit' else 'debit'} for ln in posted_lines(db, mj)]
    return {'entity_id': mj.entity_id, 'entry_date': reverse_on, 'reference': (f'Reversal of {mj.reference}' if mj.reference else f'Reversal of journal {mj.id}')[:120],
            'narration': f'Reverses the entry of {mj.entry_date}: {mj.narration}'[:400], 'lines': clean_lines(db, mj.entity_id, flipped),
            'idempotency_key': _key('autorev', str(mj.id))}


def schedule_reversal(db: Session, user: User, manual_journal_id: int, reverse_on: str) -> FinanceAutoReversal:
    mj = db.get(FinanceManualJournal, manual_journal_id)
    if mj is None or not mj.journal_id:
        raise ValueError('Posted journal not found.')
    try:
        day = date.fromisoformat(reverse_on)
        if day.isoformat() != reverse_on:
            raise ValueError
    except ValueError:
        raise ValueError('The reversal date must be YYYY-MM-DD.')
    if reverse_on <= mj.entry_date:
        raise ValueError('The reversal must be dated after the journal.')
    if db.scalar(select(FinanceAutoReversal.id).where(FinanceAutoReversal.manual_journal_id == mj.id)):
        raise ValueError('A reversal is already planned for this journal.')
    row = FinanceAutoReversal(manual_journal_id=mj.id, owner_id=user.id, reverse_on=reverse_on)
    db.add(row); db.flush()
    return row


def run_due(db: Session, today: date) -> int:
    """On or after the planned day, draft the reversing journal for approval (once). Returns how many were drafted."""
    from .main import _manual_draft
    made = 0
    for r in db.scalars(select(FinanceAutoReversal).where(FinanceAutoReversal.ticket_id.is_(None), FinanceAutoReversal.reverse_on <= today.isoformat())):
        mj, owner = db.get(FinanceManualJournal, r.manual_journal_id), db.get(User, r.owner_id)
        if mj is None or owner is None or not owner.active:
            continue
        try:
            res = _manual_draft(db, owner, 'finance_manual_journal', reverse_payload(db, mj, r.reverse_on, owner.id),
                                evidence='Reversing journal planned in Books', request_key=_key('autorev', str(r.id)))
        except ValueError:
            continue   # a closed period or a retired account: the person sees it is still not drafted and does it by hand
        r.ticket_id = res['ticket_id']; made += 1
    return made


# ---------- import
def parse_import(db: Session, entity_id: int, text: str) -> list[dict]:
    """Journals from a CSV with the columns date, reference, narration, account (code or name), debit, credit (₹).
    Rows with the same date and reference make one journal."""
    text = (text or '').strip()
    if not text or len(text) > 1_000_000:
        raise ValueError('Paste or upload a CSV of up to 1 MB.')
    reader = csv.DictReader(io.StringIO(text))
    heads = {(h or '').strip().lower() for h in (reader.fieldnames or [])}
    if not {'date', 'account', 'debit', 'credit'} <= heads:
        raise ValueError('The CSV needs the columns date, reference, narration, account, debit and credit.')
    rows = chart_rows(db, entity_id)
    by_code = {}
    for aid, r in rows.items():
        for key in (r.get('code'), r.get('display_code'), r.get('name')):
            if key:
                by_code.setdefault(str(key).strip().casefold(), aid)
    groups: dict[tuple, dict] = {}
    for n, r in enumerate(reader, start=2):
        r = {(k or '').strip().lower(): (v or '').strip() for k, v in r.items()}
        if not any(r.values()):
            continue
        try:
            d = day_or_none(r.get('date', ''))
            if d is None:
                raise ValueError
            d = d.isoformat()
            deb = Decimal(r.get('debit', '').replace(',', '') or '0'); cre = Decimal(r.get('credit', '').replace(',', '') or '0')
        except (ValueError, InvalidOperation):
            raise ValueError(f'Line {n}: the date must be YYYY-MM-DD and debit and credit must be numbers.')
        aid = by_code.get(r.get('account', '').casefold())
        if aid is None:
            raise ValueError(f'Line {n}: no account called "{r.get("account", "")}" in this company.')
        if (deb > 0) == (cre > 0) or deb < 0 or cre < 0 or (deb * 100) % 1 or (cre * 100) % 1:
            raise ValueError(f'Line {n}: give either a debit or a credit, above zero, with at most two decimals.')
        g = groups.setdefault((d, r.get('reference', '')), {'entry_date': d, 'reference': r.get('reference', '')[:120], 'narration': '', 'lines': []})
        g['narration'] = g['narration'] or r.get('narration', '')
        g['lines'].append({'account_id': aid, 'side': 'debit' if deb > 0 else 'credit', 'amount_paise': int((deb or cre) * 100)})
    if not groups:
        raise ValueError('The CSV has no journal rows.')
    if len(groups) > MAX_IMPORT_JOURNALS:
        raise ValueError(f'Import up to {MAX_IMPORT_JOURNALS} journals at a time.')
    out = []
    for g in groups.values():
        g['narration'] = g['narration'] or 'Imported journal'
        g['lines'] = clean_lines(db, entity_id, g['lines'])
        out.append(g)
    return out


# ---------- print and year-end
def print_data(db: Session, mj: FinanceManualJournal) -> dict:
    meta = chart_rows(db, mj.entity_id)
    lines = [{'account': f"{(meta.get(l['account_id']) or {}).get('code', '')} {(meta.get(l['account_id']) or {}).get('name', '')}".strip(),
              'debit_paise': l['amount_paise'] if l['side'] == 'debit' else 0, 'credit_paise': l['amount_paise'] if l['side'] == 'credit' else 0}
             for l in posted_lines(db, mj)]
    return {'report': {'kind': 'journal', 'title': f'Journal {mj.reference or mj.id}', 'filters': {'date_from': mj.entry_date, 'date_to': mj.entry_date}},
            'narration': mj.narration, 'total_paise': mj.total_paise, 'lines': lines}


def fiscal_year_end(day: str) -> str:
    from .chart_of_accounts import fy_end
    return fy_end(date.fromisoformat(day)).isoformat()


def year_end_adjustments(db: Session, entity_id: int) -> dict:
    """Manual journals entered after the financial year they belong to had ended: the accountant's year-end adjustments."""
    from .db import ApprovalTicket
    out = []
    for mj in db.scalars(select(FinanceManualJournal).where(FinanceManualJournal.entity_id == entity_id, FinanceManualJournal.journal_id.is_not(None))
                         .order_by(FinanceManualJournal.entry_date.desc(), FinanceManualJournal.id.desc())):
        t = db.get(ApprovalTicket, mj.ticket_id)
        made = (mj.created_at or (t.created_at if t else None))
        if made is None:
            continue
        end = fiscal_year_end(mj.entry_date)
        if local_date(made).isoformat() > end:
            out.append({'journal_id': mj.journal_id, 'entry_date': mj.entry_date, 'financial_year_ended': end, 'entered_on': local_date(made).isoformat(),
                        'reference': mj.reference or '', 'narration': mj.narration, 'total_paise': mj.total_paise, 'ticket_id': mj.ticket_id})
    return {'adjustments': out, 'note': 'Journals dated in a financial year but entered after it ended. A closed period still refuses new entries.'}
