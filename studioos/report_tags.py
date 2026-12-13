"""Plan 17.1: reporting tags. A company may define up to 5 tags with up to 200 options each, and mark posted entries with
one option per tag. Tags never change the books: they are an extra way to cut a report. Both steps are approved ticket items."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AccountingEntity, FinanceJournalTag, FinanceReportingTag, GLJournal, GLLine
from .financial_statements import INCOME_KINDS

TAG_TYPES = frozenset({'finance_tag_define', 'finance_tag_assign'})
TAG_FIELDS = {'finance_tag_define': {'entity_id', 'name', 'options'},
              'finance_tag_assign': {'entity_id', 'tag_id', 'option', 'journal_ids'}}
MAX_TAGS, MAX_OPTIONS, MAX_JOURNALS = 5, 200, 200


def current_tags(db: Session, entity_id: int) -> dict[str, FinanceReportingTag]:
    """The newest definition of each tag name for the company."""
    out = {}
    for t in db.scalars(select(FinanceReportingTag).where(FinanceReportingTag.entity_id == entity_id).order_by(FinanceReportingTag.id)):
        out[t.name.casefold()] = t
    return {k: v for k, v in out.items() if v.options is not None}


def _name(v, label, limit):
    v = re.sub(r'\s+', ' ', str(v or '')).strip()
    if not 1 <= len(v) <= limit or not v.isprintable():
        raise ValueError(f'{label} must be 1 to {limit} characters.')
    return v


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if not isinstance(d, dict) or set(d) - TAG_FIELDS[typ]:
        raise ValueError('Unrecognised details for this tag change')
    ent = d.get('entity_id')
    if type(ent) is not int or db.get(AccountingEntity, ent) is None:
        raise ValueError('Choose a company.')
    tags = current_tags(db, ent)
    if typ == 'finance_tag_define':
        name = _name(d.get('name'), 'Tag name', 60)
        opts = d.get('options')
        if not isinstance(opts, list) or not 1 <= len(opts) <= MAX_OPTIONS:
            raise ValueError(f'A tag has 1 to {MAX_OPTIONS} options.')
        clean = [_name(o, 'Option', 60) for o in opts]
        if len({o.casefold() for o in clean}) != len(clean):
            raise ValueError('Two options have the same name.')
        if name.casefold() not in tags and len(tags) >= MAX_TAGS:
            raise ValueError(f'A company can have up to {MAX_TAGS} reporting tags.')
        old = tags.get(name.casefold())
        if old:
            gone = {o for o in old.options} - set(clean)
            used = {t.option for t in db.scalars(select(FinanceJournalTag).where(FinanceJournalTag.tag_id == old.id))}
            if gone & used:
                raise ValueError('An option that is already on entries cannot be removed: ' + ', '.join(sorted(gone & used)))
        return {'entity_id': ent, 'name': name, 'options': clean}
    tag = db.get(FinanceReportingTag, d.get('tag_id')) if type(d.get('tag_id')) is int else None
    if tag is None or tag.entity_id != ent or tags.get(tag.name.casefold()) is None:
        raise ValueError('Choose one of the tags of this company.')
    live = tags[tag.name.casefold()]
    option = d.get('option')
    if option is not None and option not in live.options:
        raise ValueError('That is not an option of this tag.')
    ids = d.get('journal_ids')
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_JOURNALS or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError(f'Choose 1 to {MAX_JOURNALS} entries.')
    for i in ids:
        j = db.get(GLJournal, i)
        if j is None or j.entity_id != ent or j.status != 'posted':
            raise ValueError('An entry was not found in this company.')
    return {'entity_id': ent, 'tag_id': live.id, 'option': option, 'journal_ids': ids}


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    c = validate(db, typ, d, actor)
    if typ == 'finance_tag_define':
        return {'summary': f"Tag \"{c['name']}\" with {len(c['options'])} options", 'lines': []}
    return {'summary': f"Mark {len(c['journal_ids'])} entries as {c['option'] or 'no option'}", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    c = validate(db, item.item_type, item.after_data, actor)
    if item.item_type == 'finance_tag_define':
        row = FinanceReportingTag(entity_id=c['entity_id'], name=c['name'], options=c['options'], ticket_id=item.ticket_id)
        db.add(row); db.flush()
        return {'record_type': item.item_type, 'id': row.id}
    for jid in c['journal_ids']:
        db.add(FinanceJournalTag(journal_id=jid, tag_id=c['tag_id'], option=c['option'], ticket_id=item.ticket_id))
    db.flush()
    return {'record_type': item.item_type, 'count': len(c['journal_ids'])}


def options_by_journal(db: Session, tag: FinanceReportingTag) -> dict[int, str | None]:
    out = {}
    for r in db.scalars(select(FinanceJournalTag).where(FinanceJournalTag.tag_id == tag.id).order_by(FinanceJournalTag.id)):
        out[r.journal_id] = r.option
    return out


def pnl_by_tag(db: Session, entity_id: int, *, tag_name: str, date_from=None, date_to=None, project_ids=None) -> dict:
    """Income, expense and profit for each option of one tag. Entries without an option show as 'Untagged'."""
    from .financial_statements import _effective_date, _posted_lines
    tag = current_tags(db, entity_id).get(str(tag_name or '').casefold())
    if tag is None:
        raise ValueError('Choose one of the tags of this company.')
    mark = options_by_journal(db, tag)
    groups = {o: {'option': o, 'income_paise': 0, 'expense_paise': 0} for o in tag.options}
    groups['Untagged'] = {'option': 'Untagged', 'income_paise': 0, 'expense_paise': 0}
    for r in _posted_lines(db, entity_id, date_from=date_from, date_to=date_to):
        if project_ids is not None and r.project_id is not None and r.project_id not in project_ids:
            continue
        kind = (r.kind or '').lower()
        o = mark.get(r.journal_id) or 'Untagged'
        g = groups.get(o) or groups['Untagged']
        if kind in INCOME_KINDS:
            g['income_paise'] += r.amount_paise if r.side == 'credit' else -r.amount_paise
        elif kind == 'expense':
            g['expense_paise'] += r.amount_paise if r.side == 'debit' else -r.amount_paise
    rows = list(groups.values())
    for g in rows:
        g['profit_paise'] = g['income_paise'] - g['expense_paise']
    return {'tag': tag.name, 'options': rows}
