"""Chart of accounts in groups, approved posting recipes and text entries (v0.9.14).

Built on the v0.9.13 protected ledger, not beside it: accounts are GLAccount rows,
every entry is a GLJournal with GLLine rows posted by accounting_kernel._post_lines,
and every change arrives as an approved ticket item:

  finance_install_chart        install or update a standard (groups, accounts, recipes)
  finance_open_account         a new account, usually suggested because nothing matched
  finance_text_entry           "Bought 50 bags of cement from Sri Ram Traders ..." posted
                               through an approved recipe
  finance_reverse_text_entry   a linked reversing journal for a posted text entry

What the AI (or the offline reader) supplies is only VALUES: amount, item words, party
words, GST rate. Which accounts may be used, and how the lines are formed, comes from
the approved recipe; the chosen accounts are shown to a person and approved; and the
lines are worked out again from the recipe at the moment of posting.
"""
from __future__ import annotations
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .validators import day_or_none
from .db import (AccountingEntity, GLAccount, GLAccountProfile, GLJournal, GLLine, GLPostingRecipe,
                 FinanceStandardInstall, FinanceTextEntry, FinanceReversal, RegisteredBank, ClosedAccountingPeriod,
                 ApprovalTicketItem, Party, Project, add_audit, FinanceChartSettings, FinanceDefaultAccount)
from . import finance_text as T
from .chart_rules import ACCOUNT_PURPOSES, ACCOUNT_TYPES, name_key, next_profile, latest_profile, purpose_is_locked, posting_allowed, bank_mask

NO_CHILD_TYPES = ('bank', 'credit_card')   # accounts that stay leaves (plan 5.F)
PENDING_ITEM_STATES = ('pending', 'confirmed', 'draft')
DISPLAY_CODE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,29}')
STANDARDS = Path(__file__).resolve().parent / 'finance_standards'
KIND_NATURE = {'expense': 'expense', 'payable': 'liability', 'bank': 'asset', 'advance': 'asset', 'inventory': 'asset',
               'grni': 'liability', 'cash': 'asset', 'input_tax': 'asset', 'output_tax': 'liability', 'asset': 'asset',
               'liability': 'liability', 'equity': 'equity', 'income': 'income', 'creditor': 'liability', 'debtor': 'asset',
               'credit_card': 'liability'}

ZOHO_ACCOUNT_TYPES = ACCOUNT_TYPES   # the one list lives in chart_rules.py

CHART_TYPES = ('finance_chart_settings', 'finance_default_account', 'finance_move_entries', 'finance_merge_accounts', 'finance_account_alias', 'finance_install_chart', 'finance_open_account',
                  'finance_open_bank_account', 'finance_update_account',
                  'finance_text_entry', 'finance_reverse_text_entry', 'finance_opening_balances')
CHART_FIELDS = {
    'finance_chart_settings': {'entity_id', 'auto_codes', 'require_code', 'code_series', 'why'},
    'finance_default_account': {'entity_id', 'purpose', 'account_id', 'why'},
    'finance_move_entries': {'entity_id', 'from_account_id', 'to_account_id', 'line_ids', 'date_rule', 'reason', 'idempotency_key'},
    'finance_merge_accounts': {'entity_id', 'from_account_id', 'into_account_id', 'date_rule', 'reason', 'idempotency_key'},
    'finance_account_alias': {'entity_id','account_id','alias','why'},
    'finance_install_chart': {'entity_id', 'standard'},
    'finance_opening_balances': {'entity_id','as_of','balances'},
    'finance_open_account': {'entity_id', 'name', 'parent_id', 'account_type', 'code', 'display_code', 'description', 'is_group', 'aliases', 'why'},
    'finance_open_bank_account': {'entity_id', 'name', 'code', 'masked_identifier', 'parent_id', 'description', 'kind'},
    'finance_update_account': {'entity_id', 'account_id', 'parent_id', 'account_type', 'description', 'is_active', 'why',
                               'name', 'display_code', 'aliases_add', 'aliases_remove', 'masked_identifier', 'is_group'},
    'finance_text_entry': {'entity_id', 'recipe', 'slots', 'accounts', 'project_id', 'idempotency_key'},
    'finance_reverse_text_entry': {'entry_id', 'reason'},
}
SLOT_FIELDS = [('amount', 'Amount', 'money'), ('item', 'For', 'text'), ('from_party', 'From', 'text'), ('to_party', 'To', 'text'),
               ('gst_mode', 'GST', 'choice'), ('gst_rate', 'GST rate %', 'decimal'), ('gst_amount', 'GST amount', 'money'),
               ('gst_type', 'GST type', 'choice'), ('settlement', 'Paid by', 'choice'), ('bank', 'Bank', 'text'),
               ('date', 'Date', 'date'), ('reference', 'Bill number', 'text'), ('quantity', 'Quantity', 'text')]
SLOT_CHOICES = {'gst_mode': ['none', 'extra', 'included', 'unknown'], 'settlement': ['credit', 'cash', 'bank'], 'gst_type': ['intra', 'inter']}
CHOICE_LABELS = {'none': 'No GST', 'extra': 'Added on top', 'included': 'Included in the amount', 'unknown': 'Not clear', 'credit': 'On credit',
                 'cash': 'Cash', 'bank': 'Bank', 'intra': 'Within the state (CGST + SGST)', 'inter': 'Other state (IGST)'}


def local_today() -> date:
    """The firm's calendar day (STUDIOOS_TIMEZONE, default India), not the server's UTC day."""
    import os
    try:
        from zoneinfo import ZoneInfo
        from .runtime_clock import utc_now
        return utc_now().astimezone(ZoneInfo(os.getenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata'))).date()
    except Exception:
        if os.getenv('STUDIOOS_SIMULATION_CLOCK'):raise
        return datetime.now(timezone.utc).date()


FY_START_MONTH = 4   # the Indian financial year runs 1 April to 31 March; every year rule reads this


def fy_start(day: date | None = None) -> date:
    """1 April of the financial year that the day (the firm's today when left out) falls in."""
    day = day or local_today()
    return date(day.year if day.month >= FY_START_MONTH else day.year - 1, FY_START_MONTH, 1)


def fy_end(day: date | None = None) -> date:
    """31 March that ends the financial year the day falls in."""
    start = fy_start(day)
    return date(start.year + 1, FY_START_MONTH, 1) - timedelta(days=1)


def local_date(when: datetime | None) -> date | None:
    """The firm's calendar day for a stored time. A time without a zone is UTC (how the database keeps it)."""
    if when is None:
        return None
    import os
    from zoneinfo import ZoneInfo
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(ZoneInfo(os.getenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata'))).date()

from .money_format import inr   # the one rupee formatter


# ------------------------------------------------------------------ standards (data files)

def standard_file(key: str) -> tuple[dict, str]:
    if not re.fullmatch(r'[a-z][a-z_]{1,40}', str(key or '')):
        raise ValueError('Unknown chart of accounts standard')
    path = STANDARDS / f'{key}.json'
    if not path.is_file():
        raise ValueError('Unknown chart of accounts standard')
    raw = path.read_bytes()
    try:
        return T.check_standard(json.loads(raw)), hashlib.sha256(raw).hexdigest()
    except T.StandardError as ex:
        raise ValueError(f'The standard file is not well formed: {ex}')


def installed(db: Session, entity_id: int) -> FinanceStandardInstall | None:
    return db.scalar(select(FinanceStandardInstall).where(FinanceStandardInstall.entity_id == entity_id)
                     .order_by(FinanceStandardInstall.version.desc(), FinanceStandardInstall.id.desc()).limit(1))


def available_standards(db: Session, entity_id: int) -> list[dict]:
    have = installed(db, entity_id)
    out = []
    for path in sorted(STANDARDS.glob('*.json')):
        std, _ = standard_file(path.stem)
        state = 'not installed' if have is None or have.standard_key != std['key'] else \
            'installed' if have.version >= std['version'] else 'update available'
        out.append({'key': std['key'], 'title': std['title'], 'version': std['version'], 'description': std['description'],
                    'accounts': sum(1 for a in std['accounts'] if not a.get('group')), 'groups': sum(1 for a in std['accounts'] if a.get('group')),
                    'recipes': [r['title'] for r in std['recipes']], 'state': state,
                    'installed_version': have.version if have and have.standard_key == std['key'] else None})
    return out


# ------------------------------------------------------------------ the chart as it stands

def chart_rows(db: Session, entity_id: int) -> dict[int, dict]:
    """Every account of the entity with its CURRENT place (newest profile row)."""
    rows, _ = _chart_snapshot(db, entity_id)
    return rows


def _infer_account_type(row: dict, rows: dict) -> str:
    """Derive a Zoho account_type for accounts whose profile predates account_type."""
    explicit = row.get('account_type') or ''
    if explicit in ZOHO_ACCOUNT_TYPES:
        return explicit
    code = (row.get('code') or '').upper()
    kind = (row.get('kind') or '').lower()
    if kind == 'bank' or code == 'BANK_ACCOUNTS':
        return 'bank'
    if kind == 'cash' or code == 'CASH':
        return 'cash'
    if kind == 'credit_card':
        return 'credit_card'
    if kind == 'input_tax' or code == 'INPUT_TAX':
        return 'input_tax'
    if kind == 'output_tax' or code == 'DUTIES_TAXES':
        return 'output_tax'
    if kind == 'debtor' or code == 'SUNDRY_DEBTORS':
        return 'accounts_receivable'
    if kind in ('payable', 'creditor') or code == 'SUNDRY_CREDITORS':
        return 'accounts_payable'
    if kind == 'inventory':
        return 'stock'
    if code == 'FIXED_ASSETS':
        return 'fixed_asset'
    if code == 'OTHER_INCOME':
        return 'other_income'
    if code in ('DIRECT_COSTS', 'DIRECT_MATERIAL', 'DIRECT_LABOUR'):
        return 'cost_of_goods_sold'
    if code == 'LOANS':
        return 'long_term_liability'
    # Walk ancestors to inherit Fixed Assets / Direct Project Costs (COGS) / etc.
    seen, pid = {row['id']}, row.get('parent')
    while pid is not None and pid not in seen:
        seen.add(pid)
        anc = rows.get(pid)
        if anc is None:
            break
        anc_type = anc.get('account_type') or ''
        if anc_type in ZOHO_ACCOUNT_TYPES:
            return anc_type
        acode = (anc.get('code') or '').upper()
        if acode == 'DIRECT_COSTS':
            return 'cost_of_goods_sold'
        if acode == 'FIXED_ASSETS':
            return 'fixed_asset'
        if acode == 'BANK_ACCOUNTS':
            return 'bank'
        if acode == 'SUNDRY_DEBTORS':
            return 'accounts_receivable'
        if acode == 'SUNDRY_CREDITORS':
            return 'accounts_payable'
        if acode == 'INPUT_TAX':
            return 'input_tax'
        if acode == 'DUTIES_TAXES':
            return 'output_tax'
        pid = anc.get('parent')
    nature = row.get('nature') or KIND_NATURE.get(kind, 'asset')
    return {
        'asset': 'other_current_asset',
        'liability': 'other_current_liability',
        'equity': 'equity',
        'income': 'income',
        'expense': 'expense',
    }.get(nature, 'other_current_asset')


def _chart_snapshot(db: Session, entity_id: int):
    """The company's accounts as they stand. A screen that only reads (deps.get_db) works them out once, however many waiting
    entries it lists; a save always reads them afresh."""
    if 'kept' not in db.info:
        return _read_chart(db, entity_id)
    charts = db.info.setdefault('charts', {})
    if entity_id not in charts:
        charts[entity_id] = _read_chart(db, entity_id)
    rows, accounts = charts[entity_id]
    return {i: dict(row) for i, row in rows.items()}, dict(accounts)


def _read_chart(db: Session, entity_id: int):
    latest_id = (select(func.max(GLAccountProfile.id)).where(GLAccountProfile.account_id == GLAccount.id)
                 .correlate(GLAccount).scalar_subquery())
    query = (select(GLAccount, GLAccountProfile).outerjoin(GLAccountProfile, GLAccountProfile.id == latest_id)
             .where(GLAccount.entity_id == entity_id))
    rows, accounts = {}, {}
    for a, p in db.execute(query):
        accounts[a.id] = a
        prof_active = True if p is None or p.is_active is None else bool(p.is_active)
        is_active = bool(a.active and prof_active)
        rows[a.id] = {'id': a.id, 'code': a.code, 'name': (p.name if p and p.name else a.name), 'kind': a.kind, 'active': is_active,
                      'postable': bool(posting_allowed(a, p) and is_active and not (p and p.is_group)),
                      'parent': p.parent_id if p else None, 'is_group': bool(p and p.is_group),
                      'nature': p.nature if p else KIND_NATURE.get(a.kind, 'asset'),
                      'account_type': (p.account_type or '') if p else '',
                      'description': (p.description or '') if p else '',
                      'child_kind': p.child_kind if p else '', 'aliases': list(p.aliases or []) if p else [],
                      'party_id': p.party_id if p else None,
                      'system_key': (p.system_key or '') if p else '', 'locked': purpose_is_locked(p.system_key) if p else False,
                      'display_code': (p.display_code or '') if p else '', 'own_name': a.name}
    for r in rows.values():
        r['account_type'] = _infer_account_type(r, rows)
    return rows, accounts


def _subtree(rows: dict, codes) -> set[int]:
    roots = {i for i, r in rows.items() if r['code'] in set(codes or ())}
    children = {}
    for i, r in rows.items():
        children.setdefault(r['parent'], []).append(i)
    out, stack = set(), list(roots)
    while stack:
        node = stack.pop()
        for child in children.get(node, []):
            if child not in out:
                out.add(child)
                stack.append(child)
    return out


def group_by_code(rows: dict, code: str) -> dict | None:
    return next((r for r in rows.values() if r['code'] == code and r['is_group']), None)


def _banks(db: Session, entity_id: int, rows: dict) -> list[dict]:
    out = []
    for b in db.scalars(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id).order_by(RegisteredBank.id)).all():
        r = rows.get(b.gl_account_id)
        if r and r['postable'] and r['kind'] == 'bank':
            mask = bank_mask(db, b)
            out.append({'id': r['id'], 'name': b.display_name, 'aliases': [mask] if mask else []})
    return out


def _pending_accounts(db: Session, ticket_id: int | None) -> list[dict]:
    """Accounts suggested earlier in the same ticket, so one draft can use another's suggestion."""
    if ticket_id is None:
        return []
    out = []
    for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket_id,
                                                            ApprovalTicketItem.item_type == 'finance_open_account',
                                                            ApprovalTicketItem.status != 'rejected').order_by(ApprovalTicketItem.id)).all():
        d = item.after_data or {}
        out.append({'id': f'@item:{item.id}', 'name': d.get('name', ''), 'aliases': d.get('aliases') or [], 'parent': d.get('parent_id')})
    return out


def finder(db: Session, entity_id: int, ticket_id: int | None, fixed: dict, rows: dict):
    """The account lookup a recipe uses. With `fixed` (the approved choices) it only
    checks those choices are allowed; without, it searches."""
    def allowed_ids(spec) -> set:
        return _subtree(rows, spec['under'])

    def find(spec):
        if spec.get('role') == 'bank':
            banks = _banks(db, entity_id, rows)
            if 'bank' in fixed:
                b = next((x for x in banks if x['id'] == fixed['bank']), None)
                return b
            if spec.get('choice'):
                r = T.search(banks, spec['choice'])
                if r['match']:
                    return r['match']
            if len(banks) == 1:
                return banks[0]
            return {'ambiguous': True, 'choices': banks} if banks else None
        if 'code' in spec:
            r = next((x for x in rows.values() if x['code'] == spec['code']), None)
            return {'id': r['id'], 'name': r['name']} if r and r['postable'] else None
        slot = spec.get('slot')
        pool_ids = allowed_ids(spec)
        choice = fixed.get(slot)
        if type(choice) is int:
            r = rows.get(choice)
            ok = r is not None and r['postable'] and choice in pool_ids
            return {'match': {'id': r['id'], 'name': r['name'], 'how': 'chosen account'} if ok else None,
                    'ambiguous': False, 'choices': [], 'refused': not ok}
        create_group = group_by_code(rows, spec['create_under']) if spec.get('create_under') else None
        pending = [p for p in _pending_accounts(db, ticket_id)
                   if p['parent'] in pool_ids | {r['id'] for r in rows.values() if r['code'] in set(spec['under'])}
                   or (create_group and p['parent'] == create_group['id'])]
        if isinstance(choice, str):
            p = next((x for x in pending if x['id'] == choice), None)
            return {'match': {'id': p['id'], 'name': p['name'], 'how': 'new account, approved with this entry'} if p else None,
                    'ambiguous': False, 'choices': [], 'refused': p is None}
        pool = [r for i, r in rows.items() if i in pool_ids and r['postable']] + pending
        result = T.search(pool, spec['phrase'])
        return {'match': result['match'], 'ambiguous': result['ambiguous'], 'choices': [c for _, c in result['ranked']]}
    return find


def candidates_for(db: Session, entity_id: int, recipe: dict, slot: str, ticket_id=None) -> list[dict]:
    """Accounts a person may choose for this part of the entry (for the card's picker)."""
    rows = chart_rows(db, entity_id)
    if slot == 'bank':
        return _banks(db, entity_id, rows)
    groups = set()
    for ln in recipe['lines']:
        specs = [ln['account']] + list((ln['account'].get('settle') or {}).values())
        for spec in specs:
            if spec.get('find') == slot:
                groups |= {spec['under'], spec.get('also_under')} - {None}
    ids = _subtree(rows, groups)
    out = [{'id': r['id'], 'name': r['name']} for i, r in rows.items() if i in ids and r['postable']]
    out += [{'id': p['id'], 'name': p['name'] + ' (new)'} for p in _pending_accounts(db, ticket_id)]
    return sorted(out, key=lambda x: str(x['name']).casefold())[:200]


# ------------------------------------------------------------------ recipes

def recipes(db: Session, entity_id: int) -> list[GLPostingRecipe]:
    """The newest version of each recipe for the entity."""
    newest = {}
    for r in db.scalars(select(GLPostingRecipe).where(GLPostingRecipe.entity_id == entity_id).order_by(GLPostingRecipe.version)).all():
        newest[r.key] = r
    return list(newest.values())


def recipe(db: Session, entity_id: int, key: str) -> GLPostingRecipe | None:
    return db.scalar(select(GLPostingRecipe).where(GLPostingRecipe.entity_id == entity_id, GLPostingRecipe.key == key)
                     .order_by(GLPostingRecipe.version.desc()).limit(1))


def _clean_slots(slots) -> dict:
    if not isinstance(slots, dict):
        raise ValueError('Entry details must be a set of values')
    clean = {}
    for name, value in slots.items():
        if name not in T.SLOT_NAMES or name in ('party', 'project'):
            raise ValueError(f'"{name}" is not a detail of an entry')
        value = coerce_slot(name, value)
        if value is not None:
            clean[name] = value
    if clean.get('gst_mode') == 'none':
        clean.pop('gst_rate', None)
        clean.pop('gst_amount', None)
    return clean


def coerce_slot(name: str, value):
    kind = next((k for n, _, k in SLOT_FIELDS if n == name), 'text')
    if value in (None, ''):
        return None
    if kind == 'money':
        if isinstance(value,float):
            raise ValueError('Money uses whole paise as an integer or rupees as text, never a decimal JSON number')
        if type(value) is int:
            paise = value
        else:
            text = str(value).replace(',', '').replace('₹', '').strip()
            if not re.fullmatch(r'\d{1,13}(?:\.\d{1,2})?', text):
                raise ValueError('Give an amount like 21000 or 21,000.50')
            rupees, _, p = text.partition('.')
            paise = int(rupees) * 100 + int((p + '00')[:2])
        if not 0 < paise < 10 ** 14:
            raise ValueError('The amount must be more than zero')
        return paise
    if kind == 'decimal':
        try:
            number = float(str(value).replace('%', '').strip())
        except ValueError:
            raise ValueError('Give a rate like 18')
        if not 0 <= number <= 50:
            raise ValueError('GST rate must be between 0 and 50')
        return number
    if kind == 'choice':
        v = str(value).strip().casefold()
        if v not in SLOT_CHOICES[name]:
            raise ValueError('Choose one of: ' + ', '.join(CHOICE_LABELS[c] for c in SLOT_CHOICES[name] if c != 'unknown'))
        return v
    if kind == 'date':
        day = day_or_none(value)
        if day is None:
            raise ValueError('Give the date as YYYY-MM-DD')
        return day.isoformat()
    text = str(value).strip()
    if len(text) > 120:
        raise ValueError('Keep it under 120 characters')
    return text or None


def plan_entry(db: Session, d: dict, ticket_id: int | None) -> dict:
    """Recipe + values (+ chosen accounts) -> lines and anything still missing."""
    rec = recipe(db, d.get('entity_id'), d.get('recipe')) if type(d.get('entity_id')) is int else None
    if rec is None:
        raise ValueError('This kind of entry is not set up for the company; install a chart of accounts standard first')
    slots = _clean_slots(d.get('slots') or {})
    accounts = d.get('accounts') or {}
    if not isinstance(accounts, dict) or any(k not in ('item', 'party', 'bank') for k in accounts) or \
            any(not (type(v) is int or (isinstance(v, str) and re.fullmatch(r'@item:\d+', v))) for v in accounts.values()):
        raise ValueError('Chosen accounts must be existing accounts or accounts suggested in this ticket')
    rows, ledger_accounts = _chart_snapshot(db, d['entity_id'])
    find = finder(db, d['entity_id'], ticket_id, accounts, rows)
    plan = T.plan(rec.definition, slots, find)
    return {'recipe': rec, 'slots': slots, 'plan': plan, 'chart_rows': rows, 'ledger_accounts': ledger_accounts}


# ------------------------------------------------------------------ validation

def _entity(db: Session, entity_id) -> AccountingEntity:
    entity = db.get(AccountingEntity, entity_id) if type(entity_id) is int else None
    if entity is None or entity.base_currency != 'INR':
        raise ValueError('An approved INR company (accounting entity) is required')
    return entity


def _month_closed(db: Session, entity_id: int, day: str) -> bool:
    return bool(db.scalar(select(ClosedAccountingPeriod.id).where(ClosedAccountingPeriod.entity_id == entity_id,
                                                                  ClosedAccountingPeriod.year_month == day[:7])))


def _same_name(rows: dict, name: str, exclude=None) -> dict | None:
    """An account whose name OR one of its other names is the same as ``name`` (case, spaces and dashes ignored)."""
    want = name_key(name)
    return next((r for r in rows.values() if r['id'] != exclude
                 and (name_key(r['name']) == want or any(name_key(x) == want for x in r['aliases']))), None)


def _pending_name_clash(db: Session, entity_id: int, name: str, ticket_id: int | None, account_id=None) -> bool:
    """True when another waiting ticket already wants this name for a different account (trap T20)."""
    want = name_key(name)
    for it in db.scalars(select(ApprovalTicketItem).where(
            ApprovalTicketItem.item_type.in_(('finance_open_account', 'finance_open_bank_account', 'finance_update_account')),
            ApprovalTicketItem.status.in_(PENDING_ITEM_STATES))):
        if it.ticket_id == ticket_id:
            continue
        data = it.after_data or {}
        if data.get('entity_id') != entity_id or (account_id is not None and data.get('account_id') == account_id):
            continue
        if name_key(str(data.get('name') or '')) == want:
            return True
    return False


def _sub_account_rules(db: Session, rows: dict, parent: dict, child_id: int | None = None) -> None:
    """What may sit under ``parent`` (plan 5.F). Raises a plain-English refusal."""
    if not parent['active']:
        raise ValueError('Cannot add a sub-account under an inactive account')
    if parent['locked']:
        raise ValueError(f'"{parent["name"]}" is a system account and cannot have sub-accounts')
    if not parent['is_group'] and parent['account_type'] in NO_CHILD_TYPES:
        raise ValueError(f'A {ZOHO_ACCOUNT_TYPES[parent["account_type"]][2]} account cannot have sub-accounts')
    if not parent['is_group'] and _posted_line_count(db, parent['id']) and parent['id'] != child_id:
        raise ValueError(f'"{parent["name"]}" already has entries, so it cannot become a parent. Open a new parent account '
                         'and move this one under it.')


def typed_party(db, entity_id, plan, slots, recipe, ticket_id=None, rows=None):
    """Resolve a named contact, including the contact represented by a reviewed account."""
    def key(value):
        return ' '.join(value.split()).casefold() if isinstance(value, str) else ''

    kind = 'client' if recipe.key in ('client_invoice', 'client_receipt') else 'vendor'
    word = slots.get(_party_slot(recipe.definition))
    if not word and recipe.key == 'expense':
        word = slots.get('from_party')
    party_line = next((line for line in plan['lines'] if line.get('slot') == 'party'), None)
    account = party_line['account'] if party_line else None
    row = None
    if type(account) is int:
        row = (chart_rows(db, entity_id) if rows is None else rows).get(account)
    elif isinstance(account, str):
        row = next((row for row in _pending_accounts(db, ticket_id) if row['id'] == account), None)
    if row is not None:
        registered = db.get(Party, row['party_id']) if row.get('party_id') else None
        if registered and (registered.deleted_at or registered.kind != kind):
            raise ValueError(f'Choose an account for an active {kind}.')
        names = [row['name'], *row['aliases'], registered.name if registered else None]
        if not word or key(word) not in {key(name) for name in names if name}:
            raise ValueError(f'The selected account belongs to a different {kind}. Choose the right account or fix the name.')
        if registered:
            return registered
        word = row['name']
    if not key(word):
        from .expense_entry import _no_vendor_limit

        total = sum(line['amount'] for line in plan['lines'] if line['side'] == 'debit')
        if recipe.key == 'expense' and 0 < total < _no_vendor_limit(db):
            return None
        raise ValueError(f'Choose the {kind} for this entry.')
    matches = db.scalars(select(Party).where(
        Party.kind == kind, Party.deleted_at.is_(None), func.lower(func.trim(Party.name)) == key(word),
    ).limit(2)).all()
    if len(matches) > 1:
        raise ValueError(f'More than one {kind} has this name. Ask accounts to check the contact.')
    if matches:
        return matches[0]
    if row is not None:
        # The reviewer sees the canonical contact name on the approved account.
        return Party(kind=kind, name=word)
    raise ValueError(f'Choose an approved {kind} for this entry.')


def _check_typed_links(entity_id, plan, recipe, party, ledger_accounts):
    from .accounting_kernel import require_three_links

    if any(type(line['account']) is not int for line in plan['lines']):
        return  # Suggested accounts are rechecked after they are created in the same approval.
    source_side = 'debit' if recipe.key in ('client_invoice', 'client_receipt') else 'credit'
    account_slot = 'party' if recipe.key in ('vendor_payment', 'client_receipt') else 'item'
    source = next((line['account'] for line in plan['lines'] if line['side'] == source_side), None)
    ledger = next((line['account'] for line in plan['lines'] if line.get('slot') == account_slot), None)
    require_three_links(f'typed_{recipe.key}', entity_id=entity_id, party=party,
                        source=ledger_accounts.get(source), account=ledger_accounts.get(ledger),
                        no_vendor=party is None and recipe.key == 'expense')


MAX_OPENING_LINES = 500


def live_opening_journal(db: Session, entity_id: int):
    """The company's opening journal that has not been reversed, or None. Only one may stand at a time."""
    from .db import FinanceReversal
    for j in db.scalars(select(GLJournal).where(GLJournal.entity_id == entity_id, GLJournal.source_event == 'OPENING_BALANCES').order_by(GLJournal.id)):
        if not db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == j.id)):
            return j
    return None


def opening_plan(db: Session, d: dict) -> list[dict]:
    if set(d) != {'entity_id','as_of','balances'}:
        raise ValueError('Opening balances need company, cutover date and signed integer-paise balances')
    _entity(db,d['entity_id'])
    try:
        opening_date=date.fromisoformat(d['as_of'])
        if opening_date.isoformat()!=d['as_of'] or opening_date>local_today():raise ValueError()
    except (ValueError,TypeError):raise ValueError('Opening date must be YYYY-MM-DD and not in the future')
    if installed(db,d['entity_id']) is None:raise ValueError('Install the approved chart first')
    if _month_closed(db,d['entity_id'],d['as_of']):raise ValueError('Opening period is closed')
    if live_opening_journal(db,d['entity_id']) is not None:
        raise ValueError('Opening balances are already posted. To correct them, reverse the opening journal first, then enter them again.')
    from .period_rules import check_document_date
    check_document_date(db,d['entity_id'],'accounts',d['as_of'])
    balances=d['balances']
    if not isinstance(balances,list) or not 1<=len(balances)<=MAX_OPENING_LINES:raise ValueError(f'Use 1 to {MAX_OPENING_LINES} opening account balances')
    rows=chart_rows(db,d['entity_id']);seen=set();plan=[]
    adjust=next((r for r in rows.values() if r['system_key']=='opening_balance_adjustments'),None)
    for value in balances:
        if not isinstance(value,dict) or set(value)!={'account_id','signed_paise'}:raise ValueError('Each balance needs account_id and signed_paise')
        aid=value['account_id'];amount=value['signed_paise']
        if type(aid) is not int or type(amount) is not int or not 0<abs(amount)<=9_000_000_000_000_000:
            raise ValueError('Opening balances are exact nonzero integer paise within the supported range')
        if aid in seen:raise ValueError('An opening account appears more than once')
        seen.add(aid);account=rows.get(aid)
        if not account or account['is_group'] or not account['postable'] or not account['active']:
            raise ValueError('Opening account is inactive, nonpostable or belongs to another company')
        # The bill subledger cannot be invented by an opening GL entry. Text-path
        # supplier balances use their reviewed individual creditor accounts.
        if account['kind']=='payable':raise ValueError('Accounts Payable cannot take an opening balance, because each unpaid supplier bill must be on record. Enter unpaid supplier bills as bills dated before the opening date.')
        if adjust is not None and aid==adjust['id']:raise ValueError('Leave "Opening Balance Adjustments" out: it is added for you to balance the rest.')
        plan.append({'account_id':aid,'account':account['name'],'side':'debit' if amount>0 else 'credit','amount_paise':abs(amount)})
    gap=sum(v['signed_paise']for v in balances)
    if gap!=0:
        if adjust is None:raise ValueError('Opening debits and credits do not balance. Update the chart of accounts to add "Opening Balance Adjustments", or fix the amounts.')
        plan.append({'account_id':adjust['id'],'account':adjust['name'],'side':'credit' if gap>0 else 'debit','amount_paise':abs(gap),'adjustment':True})
    return plan


def validate(db: Session, typ: str, d: dict, ticket_id: int | None = None, actor=None) -> None:
    if not isinstance(d, dict) or set(d) - CHART_FIELDS[typ]:
        raise ValueError('Unrecognised details for this entry')
    if typ == 'finance_account_alias':
        if set(d)!={'entity_id','account_id','alias','why'}:raise ValueError('Account wording needs a company, account, wording and reason')
        _entity(db,d['entity_id']);rows=chart_rows(db,d['entity_id'])
        row=rows.get(d['account_id'])if type(d['account_id'])is int else None
        if not row or not row['postable']:raise ValueError('Choose an active posting account of this company')
        alias=d['alias'];why=d['why']
        if not isinstance(alias,str)or not 2<=len(alias.strip())<=60:raise ValueError('Account wording must be 2 to 60 characters')
        if not isinstance(why,str)or not 10<=len(why.strip())<=400:raise ValueError('Explain the account mapping in 10 to 400 characters')
        key=' '.join(alias.split()).casefold()
        for candidate in rows.values():
            if key in {' '.join(str(x).split()).casefold()for x in [candidate['name'],candidate['code']]+candidate['aliases']}:
                raise ValueError('This wording already identifies '+('this account'if candidate['id']==row['id']else'another account'))
        if len(row['aliases'])>=30:raise ValueError('This account already has 30 alternative wordings')
        if not db.scalar(select(GLAccountProfile.id).where(GLAccountProfile.account_id==row['id'])):raise ValueError('Install the approved account profile first')
        return
    if typ == 'finance_opening_balances':
        opening_plan(db,d)
        return
    if typ == 'finance_install_chart':
        if set(d) != {'entity_id', 'standard'}:
            raise ValueError('Name the company and the standard to install')
        _entity(db, d['entity_id'])
        std, _ = standard_file(d['standard'])
        have = installed(db, d['entity_id'])
        if have is not None and have.standard_key != std['key']:
            raise ValueError(f'The company already follows "{have.standard_key}"; changing standard is not supported')
        if have is not None and have.version >= std['version']:
            raise ValueError('This standard is already installed')
        rows = chart_rows(db, d['entity_id'])
        by_code = {r['code']: r for r in rows.values()}
        for a in std['accounts']:
            r = by_code.get(a['code'])
            if r is not None and r['is_group'] != bool(a.get('group')):
                raise ValueError(f'Account code {a["code"]} is already used for something else in this company')
        return
    if typ == 'finance_open_account':
        if not {'entity_id', 'name'} <= set(d):
            raise ValueError('A new account needs a company and a name')
        _entity(db, d['entity_id'])
        rows = chart_rows(db, d['entity_id'])
        name = d.get('name')
        if not isinstance(name, str) or not 2 <= len(name.strip()) <= 180:
            raise ValueError('Give the account a name (2 to 180 characters)')
        if _same_name(rows, name):
            raise ValueError(f'An account named "{name.strip()}" already exists; use it instead')
        if _pending_name_clash(db, d['entity_id'], name, ticket_id):
            raise ValueError(f'Another waiting request already opens an account named "{name.strip()}"')
        code = d.get('code')
        if code is not None and code != '':
            if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{2,30}', code.strip()):
                raise ValueError('Account code must be 2 to 30 letters, digits, hyphens or underscores')
            if any(r['code'].casefold() == code.strip().casefold() for r in rows.values()):
                raise ValueError(f'Account code "{code.strip()}" is already used in this company')
        from .chart_codes import code_ok, current_settings, taken_codes
        dcode = d.get('display_code')
        if dcode:
            if not code_ok(dcode):
                raise ValueError('A code is 1 to 30 letters, digits, dots, dashes or underscores')
            if dcode.strip().casefold() in taken_codes(rows):
                raise ValueError(f'The code "{dcode.strip()}" is already used in this company')
        cfg = current_settings(db, d['entity_id'])
        if cfg['require_code'] and not (dcode or code) and not (cfg['auto_codes'] and cfg['code_series'].get(str(d.get('account_type') or '').strip().lower())):
            raise ValueError('This company asks for a code on every new account. Give one, or set up a code series for this type.')
        is_group = bool(d.get('is_group', False))
        acc_type = str(d.get('account_type') or '').strip().lower()
        if acc_type and acc_type not in ZOHO_ACCOUNT_TYPES:
            raise ValueError('Choose a supported account type')
        if acc_type == 'bank' and not is_group:
            raise ValueError('Use Add Bank Account to open a new bank account')
        parent_id = d.get('parent_id')
        parent = rows.get(parent_id) if type(parent_id) is int else None
        if parent_id is not None and parent is None:
            raise ValueError('Choose a valid parent account or group in this company')
        if parent is None and not acc_type:
            raise ValueError('Choose a parent account/group or an account type')
        if parent is not None:
            _sub_account_rules(db, rows, parent)
            if parent['is_group'] and parent['child_kind'] in ('bank', 'payable', 'group') and not acc_type and not is_group:
                raise ValueError(f'New accounts cannot be opened directly inside "{parent["name"]}"')
            if acc_type and ZOHO_ACCOUNT_TYPES[acc_type][0] != parent['nature']:
                raise ValueError(f'Account type "{ZOHO_ACCOUNT_TYPES[acc_type][2]}" does not match parent nature ({parent["nature"]})')
            # Depth guard (max 5 levels deep)
            depth, cur, seen = 1, parent['parent'], {parent['id']}
            while cur is not None and cur not in seen:
                seen.add(cur)
                depth += 1
                cur = rows.get(cur, {}).get('parent')
            if depth >= 6:
                raise ValueError('Sub-accounts can be nested up to 5 levels deep')
        desc = d.get('description')
        if desc is not None and (not isinstance(desc, str) or len(desc) > 300):
            raise ValueError('Description must be 300 characters or fewer')
        aliases = d.get('aliases', [])
        if not isinstance(aliases, list) or len(aliases) > 30 or any(not isinstance(x, str) or not 1 <= len(x) <= 60 for x in aliases):
            raise ValueError('Other names must be up to 30 short words')
        if d.get('why') is not None and (not isinstance(d['why'], str) or len(d['why']) > 400):
            raise ValueError('The reason must be under 400 characters')
        return
    if typ == 'finance_open_bank_account':
        if not {'entity_id', 'name', 'masked_identifier'} <= set(d):
            raise ValueError('A new bank account needs a company, display name and masked identifier (last 4 digits)')
        if d.get('kind') not in (None, 'bank', 'card'):
            raise ValueError('The account kind must be bank or card')
        _entity(db, d['entity_id'])
        rows = chart_rows(db, d['entity_id'])
        name = d.get('name')
        if not isinstance(name, str) or not 2 <= len(name.strip()) <= 150:
            raise ValueError('Bank display name must be 2 to 150 characters')
        if _same_name(rows, name) or db.scalar(select(RegisteredBank.id).where(
                RegisteredBank.entity_id == d['entity_id'], func.lower(RegisteredBank.display_name) == name.strip().casefold())):
            raise ValueError(f'A bank account named "{name.strip()}" already exists')
        _check_mask(d.get('masked_identifier'))
        code = d.get('code')
        if code is not None and code != '':
            if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{2,30}', code.strip()):
                raise ValueError('Account code must be 2 to 30 letters, digits, hyphens or underscores')
            if any(r['code'].casefold() == code.strip().casefold() for r in rows.values()):
                raise ValueError(f'Account code "{code.strip()}" is already used in this company')
        parent_id = d.get('parent_id')
        if parent_id is not None:
            parent = rows.get(parent_id) if type(parent_id) is int else None
            if parent is None or parent['nature'] != 'asset':
                raise ValueError('Choose an active Asset parent account or Bank Accounts group')
        desc = d.get('description')
        if desc is not None and (not isinstance(desc, str) or len(desc) > 300):
            raise ValueError('Description must be 300 characters or fewer')
        return
    if typ == 'finance_update_account':
        if not {'entity_id', 'account_id'} <= set(d):
            raise ValueError('Choose the company and account to update')
        _entity(db, d['entity_id'])
        rows = chart_rows(db, d['entity_id'])
        row = rows.get(d['account_id']) if type(d.get('account_id')) is int else None
        if row is None:
            raise ValueError('Account not found in this company')
        if row['locked']:
            label = ACCOUNT_PURPOSES[row['system_key']][0]
            if d.get('is_active') is False:
                raise ValueError(f'"{row["name"]}" is a system account ({label}) and cannot be made inactive.')
            if d.get('account_type') and str(d['account_type']).strip().lower() != row['account_type']:
                raise ValueError(f'"{row["name"]}" is a system account ({label}); its type cannot change.')
            if 'parent_id' in d and d['parent_id'] != row['parent']:
                raise ValueError(f'"{row["name"]}" is a system account ({label}); it stays where it is in the chart.')
        if 'parent_id' in d and d['parent_id'] is not None:
            pid = d['parent_id']
            parent = rows.get(pid) if type(pid) is int else None
            if parent is None:
                raise ValueError('Choose a valid parent account in this company')
            if pid == row['id']:
                raise ValueError('An account cannot be its own parent')
            if parent['nature'] != row['nature']:
                raise ValueError(f'Parent account must have the same nature ({row["nature"]})')
            if pid != row['parent']:
                _sub_account_rules(db, rows, parent, row['id'])
            # Cycle check
            cur, seen = parent['parent'], {pid}
            while cur is not None and cur not in seen:
                if cur == row['id']:
                    raise ValueError('Cannot move an account under one of its own sub-accounts')
                seen.add(cur)
                cur = rows.get(cur, {}).get('parent')
        if 'account_type' in d and d['account_type']:
            at = str(d['account_type']).strip().lower()
            if at not in ZOHO_ACCOUNT_TYPES:
                raise ValueError('Choose a supported account type')
            if ZOHO_ACCOUNT_TYPES[at][0] != row['nature']:
                raise ValueError(f'Account type "{ZOHO_ACCOUNT_TYPES[at][2]}" does not match account nature ({row["nature"]})')
            if at != row['account_type'] and not row['is_group'] and ZOHO_ACCOUNT_TYPES[at][1] != row['kind']:
                raise ValueError(f'This account is kept as "{row["kind"]}" in the ledger, so it cannot become a '
                                 f'{ZOHO_ACCOUNT_TYPES[at][2]}. Open a new account of that type instead.')
            if at != row['account_type'] and _posted_line_count(db, row['id']):
                raise ValueError('This account already has entries, so its type cannot change: past reports would change too. '
                                 'Open a new account of the right type and move the entries instead.')
        if 'description' in d and d['description'] is not None:
            if not isinstance(d['description'], str) or len(d['description']) > 300:
                raise ValueError('Description must be 300 characters or fewer')
        if d.get('name') is not None:
            nm = d['name']
            if not isinstance(nm, str) or not 2 <= len(nm.strip()) <= 180:
                raise ValueError('Give the account a name (2 to 180 characters)')
            if _same_name(rows, nm, exclude=row['id']):
                raise ValueError(f'An account named "{nm.strip()}" already exists; use it instead')
            if _pending_name_clash(db, d['entity_id'], nm, ticket_id, account_id=row['id']):
                raise ValueError(f'Another waiting request already uses the name "{nm.strip()}"')
        if d.get('display_code') is not None:
            dc = d['display_code']
            if dc != '' and (not isinstance(dc, str) or not DISPLAY_CODE.fullmatch(dc.strip())):
                raise ValueError('A code is 1 to 30 letters, digits, dots, dashes or underscores')
            if dc != '' and any(r['id'] != row['id'] and dc.strip().casefold() in (r['code'].casefold(), (r['display_code'] or '').casefold())
                                for r in rows.values()):
                raise ValueError(f'The code "{dc.strip()}" is already used in this company')
        for key in ('aliases_add', 'aliases_remove'):
            vals = d.get(key)
            if vals is not None and (not isinstance(vals, list) or len(vals) > 30 or any(not isinstance(x, str) or not 1 <= len(x.strip()) <= 60 for x in vals)):
                raise ValueError('Other names must be up to 30 short words')
        for extra in d.get('aliases_add') or []:
            clash = _same_name(rows, extra, exclude=row['id'])
            if clash:
                raise ValueError(f'"{extra.strip()}" is already a name of the account "{clash["name"]}"')
        if d.get('masked_identifier') is not None:
            if db.scalar(select(RegisteredBank.id).where(RegisteredBank.gl_account_id == row['id'])) is None:
                raise ValueError('Only a bank or card account has a masked bank number')
            _check_mask(d['masked_identifier'])
        if 'is_group' in d and d['is_group'] is not None:
            _check_group_change(db, d['entity_id'], rows, row, d['is_group'])
        if 'is_active' in d and d['is_active'] is False:
            from .db import AccountingPolicy
            pol = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == d['entity_id']))
            if pol and row['id'] in (pol.expense_account_id, pol.payable_account_id):
                raise ValueError('Cannot archive a company control account')
            if any(c['parent'] == row['id'] and c['active'] for c in rows.values()):
                raise ValueError('Archive or move active sub-accounts first before archiving this parent account')
            balance = _posted_balance(db, row['id'])
            if balance:
                raise ValueError(f'This account still holds {inr(abs(balance))}. Move it to another account first, then make this one inactive.')
            from .chart_usage import where_used, blockers_text
            blocked = [r for r in where_used(db, d['entity_id'], row['id'], rows) if r['key'] not in ('balance', 'sub_accounts', 'pending_ticket')]
            if blocked:
                raise ValueError(f'"{row["name"]}" cannot be made inactive yet: {blockers_text(blocked)}.')
        return
    if typ == 'finance_chart_settings':
        from .chart_codes import validate_settings
        _entity(db, d.get('entity_id'))
        validate_settings(d)
        return
    if typ == 'finance_default_account':
        from .chart_rules import DEFAULT_GL_KINDS
        if not {'entity_id', 'purpose', 'account_id'} <= set(d):
            raise ValueError('Name the company, the purpose and the account')
        _entity(db, d['entity_id'])
        purpose = d['purpose']
        if purpose not in DEFAULT_GL_KINDS:
            raise ValueError('That purpose is not chosen here yet. Choose from: ' + ', '.join(ACCOUNT_PURPOSES[p][0] for p in DEFAULT_GL_KINDS))
        rows = chart_rows(db, d['entity_id'])
        row = rows.get(d['account_id']) if type(d.get('account_id')) is int else None
        if row is None:
            raise ValueError('Choose an account of this company')
        label, natures, types, _ = ACCOUNT_PURPOSES[purpose]
        if row['is_group'] or not row['active'] or row['kind'] != DEFAULT_GL_KINDS[purpose]:
            raise ValueError(f'"{row["name"]}" cannot be used for {label}: choose an active {DEFAULT_GL_KINDS[purpose]} account')
        if row['nature'] not in natures:
            raise ValueError(f'"{row["name"]}" is a {row["nature"]} account; {label} needs a {" or ".join(natures)} account')
        return
    if typ in ('finance_move_entries', 'finance_merge_accounts'):
        merging = typ == 'finance_merge_accounts'
        need = {'entity_id', 'from_account_id', 'into_account_id' if merging else 'to_account_id', 'reason'} | (set() if merging else {'line_ids'})
        if not need <= set(d):
            raise ValueError('Name the company, the two accounts, the reason' + ('' if merging else ' and the entries'))
        from .chart_moves import validate_move
        validate_move(db, d, actor, merging)
        return
    if typ == 'finance_text_entry':
        if not {'entity_id', 'recipe', 'slots', 'accounts', 'idempotency_key'} <= set(d):
            raise ValueError('An entry needs a company, what kind of entry it is, its details and the accounts used')
        _entity(db, d['entity_id'])
        key = d.get('idempotency_key')
        if not isinstance(key, str) or not 8 <= len(key) <= 120:
            raise ValueError('An entry needs a unique reference')
        if db.scalar(select(FinanceTextEntry.id).where(FinanceTextEntry.idempotency_key == key)):
            raise ValueError('This entry has already been posted')
        if d.get('project_id') is not None:
            project = db.get(Project, d['project_id']) if type(d['project_id']) is int else None
            if project is None or project.deleted_at:
                raise ValueError('Project not found')
            if actor is not None:
                from .access import require_project_access
                require_project_access(db, actor, project.id)
            from .project_links import require_project_company
            require_project_company(db, project, d['entity_id'])
        worked = plan_entry(db, d, ticket_id)
        plan, slots = worked['plan'], worked['slots']
        problems = [describe_missing(m, slots, worked['recipe'].definition) for m in plan['missing']]
        refused = [s for s in ('item', 'party', 'bank') if s in (d.get('accounts') or {}) and not _account_used(plan, s)]
        unchosen = sorted({l['slot'] for l in plan['lines'] if l.get('slot') and l['slot'] not in (d.get('accounts') or {})})
        if unchosen:
            problems.append('The account for ' + ' and '.join(unchosen) + ' has not been confirmed on the draft')
        if refused:
            problems.append('An account chosen for this entry is not allowed for it any more; choose again')
        if plan['suggestions']:
            problems.append('An account still has to be chosen or suggested')
        if problems:
            raise ValueError('; '.join(dict.fromkeys(problems)))
        lines = plan['lines']
        if len(lines) < 2 or sum(l['amount'] for l in lines if l['side'] == 'debit') != sum(l['amount'] for l in lines if l['side'] == 'credit'):
            raise ValueError('The entry does not balance; nothing can be posted')
        rec = worked['recipe']
        party = typed_party(db, d['entity_id'], plan, slots, rec, ticket_id, worked['chart_rows'])
        _check_typed_links(d['entity_id'], plan, rec, party, worked['ledger_accounts'])
        day = slots.get('date') or local_today().isoformat()
        if day > local_today().isoformat():
            raise ValueError('An entry cannot be dated in the future')
        if _month_closed(db, d['entity_id'], day) or _month_closed(db, d['entity_id'], local_today().isoformat()):
            raise ValueError('That accounting month is closed')
        return
    if typ == 'finance_reverse_text_entry':
        if set(d) != {'entry_id', 'reason'}:
            raise ValueError('Name the entry and say why it is being reversed')
        entry = db.get(FinanceTextEntry, d['entry_id']) if type(d.get('entry_id')) is int else None
        if entry is None or entry.journal_id is None:
            raise ValueError('Only a posted entry can be reversed')
        if db.scalar(select(FinanceReversal.id).where(FinanceReversal.original_journal_id == entry.journal_id)):
            raise ValueError('This entry has already been reversed')
        if not isinstance(d['reason'], str) or not 3 <= len(d['reason'].strip()) <= 400:
            raise ValueError('Give a reason (3 to 400 characters)')
        if actor is not None and entry.project_id is not None:
            from .access import require_project_access
            require_project_access(db, actor, entry.project_id)
        return
    raise ValueError('Unsupported entry')


def _check_open_day(db: Session, entity_id: int, day, label: str) -> None:
    """A posting dated ``day`` must fall in an open month. The final close and the books' area locks both apply."""
    from .accounting_kernel import _check_open
    from .period_rules import check_document_date
    check_document_date(db, entity_id, 'accounts', day.isoformat())
    _check_open(db, entity_id, day.isoformat())


def next_profile_for_update(db: Session, account_id: int, ticket_id: int, **changes):
    """A new profile row for an account: everything from its newest row, then ``changes`` (an approved ticket's doing)."""
    return next_profile(latest_profile(db, account_id), account_id=account_id, ticket_id=ticket_id, **changes)


def _check_mask(value) -> str:
    """The same rule for a masked bank number when a bank account is opened and when it is changed."""
    mask = str(value or '').strip()
    if not 2 <= len(mask) <= 40:
        raise ValueError('Enter a masked bank identifier (for example XXXX1234)')
    if len(mask) > 4 and mask.isdigit():
        raise ValueError('Do not store full bank account numbers; use a masked identifier like XXXX1234')
    return mask


def _check_group_change(db: Session, entity_id: int, rows: dict, row: dict, is_group) -> None:
    """An account can become group-only, or stop being one, only while nothing depends on what it is now."""
    if type(is_group) is not bool:
        raise ValueError('Group only is yes or no')
    if is_group == row['is_group']:
        return
    if row['locked']:
        raise ValueError(f'"{row["name"]}" is a system account; it stays as it is.')
    if db.scalar(select(RegisteredBank.id).where(RegisteredBank.gl_account_id == row['id'])) is not None:
        raise ValueError('A bank or card account takes entries, so it cannot be group-only')
    if is_group:
        if _posted_line_count(db, row['id']):
            raise ValueError('This account already has entries, so it cannot become group-only. Open a group and move '
                             'this account under it instead.')
        from .chart_usage import where_used, blockers_text
        blocked = [r for r in where_used(db, entity_id, row['id'], rows) if r['key'] not in ('balance', 'sub_accounts', 'pending_ticket')]
        if blocked:
            raise ValueError(f'"{row["name"]}" cannot become group-only yet: {blockers_text(blocked)}.')
    elif any(c['parent'] == row['id'] for c in rows.values()):
        raise ValueError('This group has sub-accounts, so it stays a group. Move them out first.')


def _posted_line_count(db: Session, account_id: int) -> int:
    return db.scalar(select(func.count()).select_from(GLLine).where(GLLine.account_id == account_id)) or 0


def _posted_balance(db: Session, account_id: int) -> int:
    """Debits minus credits in paise over every posted line, reversals included."""
    debit = db.scalar(select(func.coalesce(func.sum(GLLine.amount_paise), 0)).where(GLLine.account_id == account_id, GLLine.side == 'debit')) or 0
    credit = db.scalar(select(func.coalesce(func.sum(GLLine.amount_paise), 0)).where(GLLine.account_id == account_id, GLLine.side == 'credit')) or 0
    return int(debit) - int(credit)


def _account_used(plan: dict, slot: str) -> bool:
    return any(l.get('slot') == slot for l in plan['lines'])


def describe_missing(name: str, slots: dict, rec: dict) -> str:
    if name.startswith('choose:'):
        what = name[7:]
        return 'Choose which bank' if what == 'bank' else f'More than one account fits "{slots.get(what) or slots.get(_party_slot(rec)) or what}"; choose one'
    if name.startswith('account:'):
        return 'No bank is registered for the company' if name == 'account:bank' else f'The standard account {name[8:]} is missing from the chart'
    return {'amount': 'Still needed: the amount', 'item': 'Still needed: what it was for', 'party': 'Still needed: who it was with',
            'gst_rate': 'Still needed: the GST rate', 'gst_amount': 'Still needed: the GST amount'}.get(name, f'Still needed: {name}')


def _party_slot(rec: dict) -> str:
    return (rec.get('party_word') or 'from') + '_party'


# ------------------------------------------------------------------ saving (only inside an approved ticket commit)

def _code_for(db: Session, entity_id: int, name: str) -> str:
    base = re.sub(r'[^A-Z0-9]+', '_', name.upper()).strip('_')[:24] or 'ACCOUNT'
    code, n = base, 1
    while db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.code == code)):
        n += 1
        code = f'{base[:24]}_{n}'
    return code


def _resolve(db: Session, value):
    if isinstance(value, str) and value.startswith('@item:'):
        made = db.info.get('finance_created') or {}
        item_id = int(value.split(':', 1)[1])
        if item_id not in made:
            raise ValueError('This entry uses a suggested account that was not approved. Approve it, or choose an existing account.')
        return made[item_id]
    return value


def apply(db: Session, item, actor: str) -> dict:
    typ, d = item.item_type, item.after_data or {}
    from .accounting_kernel import _post_lines
    entity_id = d.get('entity_id')
    if typ == 'finance_reverse_text_entry':
        entry = db.scalar(select(FinanceTextEntry).where(FinanceTextEntry.id == d['entry_id']).with_for_update())
        entity_id = entry.entity_id if entry else None
    if type(entity_id) is int:
        db.scalar(select(AccountingEntity).where(AccountingEntity.id == entity_id).with_for_update())
    validate(db, typ, d, item.ticket_id)
    if typ=='finance_text_entry':
        if (item.field_evidence or {}).get('finance_source'):
            from .finance_intake import validate_source
            validate_source(db,item)
        from .finance_review import require_current_confirmation
        require_current_confirmation(db,item)
    if typ == 'finance_chart_settings':
        from .chart_codes import validate_settings
        clean = validate_settings(d)
        row = FinanceChartSettings(entity_id=d['entity_id'], ticket_id=item.ticket_id, **clean)
        db.add(row)
        db.flush()
        add_audit(db, 'finance_chart_settings', 'finance_chart_settings', row.id, f'Ticket #{item.ticket_id}: account code rules changed', actor=actor)
        return {'type': 'finance_chart_settings', 'id': row.id, 'item_id': item.id, 'journal_id': None}
    if typ == 'finance_default_account':
        row = FinanceDefaultAccount(entity_id=d['entity_id'], purpose=d['purpose'], account_id=d['account_id'], ticket_id=item.ticket_id)
        db.add(row)
        db.flush()
        add_audit(db, 'finance_default_account', 'finance_default_account', row.id,
                  f'Ticket #{item.ticket_id}: default account for {d["purpose"]} set to #{d["account_id"]} (future entries only)', actor=actor)
        return {'type': 'finance_default_account', 'id': row.id, 'item_id': item.id, 'journal_id': None}
    if typ in ('finance_move_entries', 'finance_merge_accounts'):
        from .chart_moves import apply_move, apply_merge
        return apply_merge(db, item, actor) if typ == 'finance_merge_accounts' else apply_move(db, item, actor)
    if typ == 'finance_account_alias':
        previous=db.scalar(select(GLAccountProfile).where(GLAccountProfile.account_id==d['account_id']).order_by(GLAccountProfile.id.desc()))
        row=next_profile(previous,account_id=previous.account_id,ticket_id=item.ticket_id,
            aliases=list(previous.aliases or [])+[' '.join(d['alias'].split())])
        db.add(row);db.flush()
        add_audit(db,'finance_account_alias','gl_account_profile',row.id,f'Ticket #{item.ticket_id}: account #{row.account_id} wording approved: {d["why"]}',actor=actor)
        return {'type':'gl_account_profile','id':row.id,'item_id':item.id,'journal_id':None}
    if typ == 'finance_opening_balances':
        plan=opening_plan(db,d)
        earlier=db.scalar(select(func.count()).select_from(GLJournal).where(GLJournal.entity_id==entity_id,GLJournal.source_event=='OPENING_BALANCES')) or 0
        journal=_post_lines(db,entity_id=entity_id,event_kind='OPENING_BALANCES',event_key=f'opening:{entity_id}' if not earlier else f'opening:{entity_id}:{earlier+1}',source_id=entity_id,ticket_id=item.ticket_id,policy_version=1,entry_date=d['as_of'],lines=[(x['account_id'],x['side'],x['amount_paise'],None) for x in plan])
        add_audit(db,'finance_opening_balances','gl_journal',journal.id,f'Ticket #{item.ticket_id}: opening trial balance as of {d["as_of"]}',actor=actor)
        return {'type':'opening_balances','id':journal.id,'item_id':item.id,'journal_id':journal.id}
    if typ == 'finance_install_chart':
        result = install(db, d['entity_id'], d['standard'], item.ticket_id, actor)
        return {'type': 'chart_of_accounts', 'id': d['entity_id'], 'item_id': item.id, 'journal_id': None, **result}
    if typ == 'finance_open_account':
        rows = chart_rows(db, d['entity_id'])
        is_group = bool(d.get('is_group', False))
        acc_type = str(d.get('account_type') or '').strip().lower()
        parent = rows.get(d['parent_id']) if type(d.get('parent_id')) is int else None
        if parent is None and acc_type:
            default_group = group_by_code(rows, ZOHO_ACCOUNT_TYPES[acc_type][3])
            parent = default_group
        if acc_type:
            nature, gl_kind = ZOHO_ACCOUNT_TYPES[acc_type][0], ZOHO_ACCOUNT_TYPES[acc_type][1]
        else:
            nature = parent['nature']
            gl_kind = parent['child_kind'] if parent['is_group'] and parent['child_kind'] else parent['kind']
            acc_type = parent['account_type']
        if is_group:
            child_kind = gl_kind
            gl_kind = 'group'
        else:
            child_kind = ''
        name = re.sub(r'\s+', ' ', d['name']).strip()
        code = d['code'].strip().upper() if d.get('code') and str(d['code']).strip() else _code_for(db, d['entity_id'], name)
        account = GLAccount(entity_id=d['entity_id'], code=code, name=name,
                            kind=gl_kind, active=True, posting_allowed=not is_group)
        db.add(account)
        db.flush()
        party = db.scalar(select(Party).where(Party.deleted_at.is_(None), func.lower(Party.name) == name.casefold(),
                                              Party.kind == ('vendor' if gl_kind == 'creditor' else 'client'))) \
            if gl_kind in ('creditor', 'debtor') else None
        from .chart_codes import current_settings as _cfg, next_code
        display_code = (d.get('display_code') or '').strip() or None
        if display_code is None:
            cfg = _cfg(db, d['entity_id'])
            if cfg['auto_codes'] and not is_group:
                display_code = next_code(chart_rows(db, d['entity_id']), cfg['code_series'].get(acc_type))
        db.add(GLAccountProfile(account_id=account.id, parent_id=parent['id'] if parent else None, is_group=is_group,
                                nature=nature, account_type=acc_type, description=str(d.get('description') or '').strip()[:300],
                                is_active=True, child_kind=child_kind, aliases=list(d.get('aliases') or []),
                                party_id=party.id if party else None, display_code=display_code, ticket_id=item.ticket_id))
        db.flush()
        db.info.setdefault('finance_created', {})[item.id] = account.id
        where = f' under "{parent["name"]}"' if parent else ''
        add_audit(db, 'finance_open_account', 'gl_account', account.id,
                  f'Ticket #{item.ticket_id}: account "{name}" ({account.code}, {acc_type}) opened{where}', actor=actor)
        return {'type': 'gl_account', 'id': account.id, 'item_id': item.id, 'journal_id': None}
    if typ == 'finance_open_bank_account':
        rows = chart_rows(db, d['entity_id'])
        name = re.sub(r'\s+', ' ', d['name']).strip()
        mask = str(d['masked_identifier']).strip()
        code = d['code'].strip().upper() if d.get('code') and str(d['code']).strip() else _code_for(db, d['entity_id'], name)
        parent = rows.get(d['parent_id']) if type(d.get('parent_id')) is int else group_by_code(rows, 'BANK_ACCOUNTS')
        is_card = d.get('kind') == 'card'
        account = GLAccount(entity_id=d['entity_id'], code=code, name=name, kind='credit_card' if is_card else 'bank', active=True, posting_allowed=True)
        db.add(account)
        db.flush()
        bank = RegisteredBank(entity_id=d['entity_id'], display_name=name, masked_identifier=mask, gl_account_id=account.id, kind='card' if is_card else 'bank')
        db.add(bank)
        db.add(GLAccountProfile(account_id=account.id, parent_id=parent['id'] if parent else None, is_group=False,
                                nature='liability' if is_card else 'asset', account_type='credit_card' if is_card else 'bank', description=str(d.get('description') or '').strip()[:300],
                                is_active=True, child_kind='', aliases=[mask] if mask else [], ticket_id=item.ticket_id))
        db.flush()
        add_audit(db, 'finance_open_bank_account', 'registered_bank', bank.id,
                  f'Ticket #{item.ticket_id}: bank account "{name}" ({code}) opened', actor=actor)
        return {'type': 'registered_bank', 'id': bank.id, 'account_id': account.id, 'item_id': item.id, 'journal_id': None}
    if typ == 'finance_update_account':
        rows = chart_rows(db, d['entity_id'])
        cur = rows[d['account_id']]
        prev = db.scalar(select(GLAccountProfile).where(GLAccountProfile.account_id == cur['id']).order_by(GLAccountProfile.id.desc()))
        new_parent = d['parent_id'] if 'parent_id' in d else cur['parent']
        new_type = str(d['account_type']).strip().lower() if d.get('account_type') else cur['account_type']
        new_desc = str(d['description']).strip()[:300] if 'description' in d and d['description'] is not None else cur['description']
        new_active = bool(d['is_active']) if 'is_active' in d else cur['active']
        aliases = list(cur['aliases'])
        for gone in d.get('aliases_remove') or []:
            aliases = [x for x in aliases if name_key(x) != name_key(gone)]
        for new in d.get('aliases_add') or []:
            if name_key(new) not in {name_key(x) for x in aliases}:
                aliases.append(' '.join(new.split()))
        changes = {}
        if d.get('name') is not None:
            changes['name'] = ' '.join(d['name'].split())
        if d.get('display_code') is not None:
            changes['display_code'] = d['display_code'].strip() or None
        if d.get('masked_identifier') is not None:
            bank = db.scalar(select(RegisteredBank).where(RegisteredBank.gl_account_id == cur['id']))
            old_mask, mask = bank_mask(db, bank), _check_mask(d['masked_identifier'])
            changes['masked_identifier'] = mask
            aliases = [x for x in aliases if name_key(x) != name_key(old_mask)]
            if name_key(mask) not in {name_key(x) for x in aliases}:
                aliases.append(mask)
        new_group = d['is_group'] if type(d.get('is_group')) is bool else cur['is_group']
        if new_group != cur['is_group']:
            _check_group_change(db, d['entity_id'], rows, cur, new_group)
            if not new_group:
                changes['posting_allowed'] = True    # an account opened as a group (the account row says no postings)
        prof = next_profile(prev, account_id=cur['id'], ticket_id=item.ticket_id, parent_id=new_parent, is_group=new_group,
                            nature=cur['nature'], account_type=new_type, description=new_desc, is_active=new_active,
                            child_kind=cur['child_kind'], aliases=aliases, party_id=cur['party_id'], **changes)
        db.add(prof)
        db.flush()
        add_audit(db, 'finance_update_account', 'gl_account_profile', prof.id,
                  f'Ticket #{item.ticket_id}: updated account #{cur["id"]} ({cur["name"]})', actor=actor)
        return {'type': 'gl_account_profile', 'id': prof.id, 'account_id': cur['id'], 'item_id': item.id, 'journal_id': None}
    if typ == 'finance_text_entry':
        fixed = {k: _resolve(db, v) for k, v in (d.get('accounts') or {}).items()}
        worked = plan_entry(db, {**d, 'accounts': fixed}, item.ticket_id)
        plan, slots, rec = worked['plan'], worked['slots'], worked['recipe']
        if plan['missing'] or plan['suggestions']:
            raise ValueError('The entry is not complete; nothing was posted')
        party = typed_party(db, d['entity_id'], plan, slots, rec, item.ticket_id, worked['chart_rows'])
        _check_typed_links(d['entity_id'], plan, rec, party, worked['ledger_accounts'])
        if party is not None and party.id is None:
            db.add(party)
            db.flush()
            add_audit(db, 'finance_typed_contact_added', 'party', party.id,
                      f'Contact named on approved accounting ticket #{item.ticket_id}.', actor=actor)
        total = sum(l['amount'] for l in plan['lines'] if l['side'] == 'debit')
        from .period_rules import check_document_date
        check_document_date(db, d['entity_id'], 'accounts', slots.get('date') or local_today().isoformat())
        entry = FinanceTextEntry(entity_id=d['entity_id'], recipe_id=rec.id, slots=slots, accounts=fixed,
                                 narration=plan['narration'][:300] or rec.definition['title'], total_paise=total,
                                 project_id=d.get('project_id'), party_id=party.id if party else None,
                                 entry_date=slots.get('date') or local_today().isoformat(),
                                 reference=str(slots.get('reference') or '')[:60], idempotency_key=d['idempotency_key'],
                                 journal_id=None, ticket_id=item.ticket_id)
        db.add(entry)
        db.flush()
        journal = _post_lines(db, entity_id=d['entity_id'], event_kind='TEXT_ENTRY_POSTED', event_key=f'text-entry:{entry.id}',
                              source_id=entry.id, ticket_id=item.ticket_id, policy_version=rec.version,
                              supplier_id=party.id if party and party.kind == 'vendor' else None,
                              party_id=party.id if party else None,
                              entry_date=entry.entry_date,
                              lines=[(l['account'], l['side'], l['amount'], d.get('project_id')) for l in plan['lines']])
        entry.journal_id = journal.id
        db.flush()
        add_audit(db, 'finance_text_entry', 'finance_text_entry', entry.id,
                  f'Ticket #{item.ticket_id}: "{entry.narration[:120]}" posted as journal #{journal.id} through recipe {rec.key} v{rec.version}', actor=actor)
        return {'type': 'finance_text_entry', 'id': entry.id, 'item_id': item.id, 'journal_id': journal.id}
    if typ == 'finance_reverse_text_entry':
        from .accounting_kernel import _reverse_posted
        entry = db.get(FinanceTextEntry, d['entry_id'])
        reversal = _reverse_posted(db, entry.journal_id, d['reason'].strip(), item.ticket_id)
        add_audit(db, 'finance_reverse_text_entry', 'finance_text_entry', entry.id,
                  f'Ticket #{item.ticket_id}: entry reversed by journal #{reversal.id}: {d["reason"][:200]}', actor=actor)
        return {'type': 'reversing_journal', 'id': reversal.id, 'item_id': item.id, 'journal_id': reversal.id}
    raise ValueError('Unsupported entry')


def install(db: Session, entity_id: int, key: str, ticket_id: int, actor: str) -> dict:
    """Adds what the standard has and the company lacks. Never changes an existing
    account; places the setup accounts (bank, payables, expense ...) in their groups."""
    std, digest = standard_file(key)
    from .paid_through import CASH_CODE
    rows = chart_rows(db, entity_id)
    by_code = {r['code']: r for r in rows.values()}
    counts = {'groups_added': 0, 'accounts_added': 0, 'accounts_kept': 0, 'placed': 0, 'recipes': 0}
    ids = {}
    for a in std['accounts']:
        have = by_code.get(a['code'])
        if have is not None:
            ids[a['code']] = have['id']
            if a['code'] == CASH_CODE and have['kind'] == 'cash' and have['parent'] is None:
                db.add(next_profile(latest_profile(db, have['id']), account_id=have['id'], ticket_id=ticket_id,
                                    parent_id=ids[a['parent']], is_group=False, nature=_nature(std, a['code']), child_kind='',
                                    aliases=list(a.get('aliases') or []), standard_key=std['key']))
                counts['placed'] += 1
            prof = latest_profile(db, have['id'])
            if a.get('system') and prof is not None and not prof.system_key:
                # An account the company already had becomes the system account for its purpose (a new profile row).
                db.add(next_profile(prof, account_id=have['id'], ticket_id=ticket_id, system_key=a['system']))
                counts['placed'] += 1
            counts['accounts_kept'] += 1
            continue
        parent_id = ids.get(a.get('parent'))
        account = GLAccount(entity_id=entity_id, code=a['code'], name=a['name'], kind='group' if a.get('group') else a['kind'],
                            active=True, posting_allowed=not a.get('group'))
        db.add(account)
        db.flush()
        ids[a['code']] = account.id
        db.add(GLAccountProfile(account_id=account.id, parent_id=parent_id, is_group=bool(a.get('group')),
                                nature=_nature(std, a['code']), child_kind=a.get('child_kind', '') if a.get('group') else '',
                                account_type=a.get('type', ''), system_key=a.get('system', ''),
                                aliases=list(a.get('aliases') or []), standard_key=std['key'], ticket_id=ticket_id))
        counts['groups_added' if a.get('group') else 'accounts_added'] += 1
    db.flush()
    placed = {r['id'] for r in rows.values() if r['parent'] is not None or r['is_group']}
    for r in rows.values():
        group = std['existing'].get(r['kind'])
        if group and r['id'] not in placed and r['code'] not in {a['code'] for a in std['accounts']}:
            db.add(next_profile(latest_profile(db, r['id']), account_id=r['id'], ticket_id=ticket_id, parent_id=ids[group],
                                is_group=False, nature=_nature(std, group), child_kind='', aliases=[], standard_key=std['key']))
            counts['placed'] += 1
    for r in std['recipes']:
        current = recipe(db, entity_id, r['key'])
        if current is not None and current.definition == r:
            continue
        db.add(GLPostingRecipe(entity_id=entity_id, key=r['key'], version=(current.version + 1) if current else 1,
                               definition=r, standard_key=std['key'], ticket_id=ticket_id))
        counts['recipes'] += 1
    db.add(FinanceStandardInstall(entity_id=entity_id, standard_key=std['key'], version=std['version'],
                                  definition_sha256=digest, ticket_id=ticket_id))
    db.flush()
    add_audit(db, 'finance_install_chart', 'accounting_entity', entity_id,
              f"Ticket #{ticket_id}: standard {std['key']} v{std['version']} (sha256 {digest[:12]}): "
              f"{counts['groups_added']} groups and {counts['accounts_added']} accounts added, {counts['accounts_kept']} kept, "
              f"{counts['placed']} setup accounts placed, {counts['recipes']} recipes", actor=actor)
    return counts


def _nature(std: dict, code: str) -> str:
    by = {a['code']: a for a in std['accounts']}
    a = by[code]
    while a.get('parent'):
        a = by[a['parent']]
    return a['nature']


# ------------------------------------------------------------------ reading back

def _settings_for_report(db: Session, entity_id: int) -> dict:
    from .chart_codes import current_settings
    return current_settings(db, entity_id)


def _defaults_for_report(db: Session, entity_id: int) -> list[dict]:
    from .chart_rules import DEFAULT_GL_KINDS, default_account
    rows = chart_rows(db, entity_id)
    out = []
    for purpose in DEFAULT_GL_KINDS:
        aid = default_account(db, entity_id, purpose)
        fits = aid in rows and rows[aid]['kind'] == DEFAULT_GL_KINDS[purpose]
        aid = aid if fits else None              # an account of another kind could never be saved here, so it is not offered as the answer
        out.append({'purpose': purpose, 'label': ACCOUNT_PURPOSES[purpose][0], 'account_id': aid, 'account_name': rows[aid]['name'] if aid in rows else '',
                    'choices': [r['id'] for r in rows.values() if not r['is_group'] and r['active'] and r['kind'] == DEFAULT_GL_KINDS[purpose]],
                    'applies_to': 'entries made from now on'})
    return out


def chart_report(db: Session, entity_id: int) -> dict:
    """Every account in its group with posted totals rolled up, plus income, expenses
    and profit. Derived from posted GL lines only: the ledger is the one source of truth."""
    _entity(db, entity_id)
    rows = chart_rows(db, entity_id)
    own = {}
    for account_id, side, amount in db.execute(
            select(GLLine.account_id, GLLine.side, func.coalesce(func.sum(GLLine.amount_paise), 0))
            .join(GLJournal, GLJournal.id == GLLine.journal_id)
            .where(GLJournal.entity_id == entity_id, GLJournal.status == 'posted')
            .group_by(GLLine.account_id, GLLine.side)).all():
        d, c = own.get(account_id, (0, 0))
        own[account_id] = (d + int(amount), c) if side == 'debit' else (d, c + int(amount))
    rolled = dict(own)
    for account_id, (d, c) in own.items():
        seen, parent = set(), rows.get(account_id, {}).get('parent')
        while parent is not None and parent not in seen:
            seen.add(parent)
            pd, pc = rolled.get(parent, (0, 0))
            rolled[parent] = (pd + d, pc + c)
            parent = rows.get(parent, {}).get('parent')
    out = []
    banks = {b.gl_account_id: b for b in db.scalars(select(RegisteredBank).where(RegisteredBank.entity_id == entity_id))}
    for r in rows.values():
        d, c = rolled.get(r['id'], (0, 0))
        net = d - c
        at = r.get('account_type') or ''
        bank = banks.get(r['id'])
        out.append({**{k: r[k] for k in ('id', 'code', 'name', 'kind', 'parent', 'is_group', 'nature', 'postable', 'active', 'account_type', 'description', 'system_key', 'locked', 'display_code')},
                    'is_bank': bank is not None, 'masked_identifier': bank_mask(db, bank) if bank is not None else '',
                    'has_sub_accounts': any(x['parent'] == r['id'] for x in rows.values()),
                    'account_type_label': ZOHO_ACCOUNT_TYPES[at][2] if at in ZOHO_ACCOUNT_TYPES else at.replace('_', ' ').title(),
                    'debit_paise': d, 'credit_paise': c, 'balance_paise': abs(net), 'side': 'Dr' if net > 0 else 'Cr' if net < 0 else ''})
    by_nature = {}
    for account_id, (d, c) in own.items():
        n = rows.get(account_id, {}).get('nature', 'asset')
        by_nature[n] = by_nature.get(n, 0) + d - c
    income, expense = -by_nature.get('income', 0), by_nature.get('expense', 0)
    total_d = sum(d for d, _ in own.values())
    total_c = sum(c for _, c in own.values())
    have = installed(db, entity_id)
    return {'entity_id': entity_id, 'currency': 'INR', 'standard': {'key': have.standard_key, 'version': have.version} if have else None,
            'account_types': account_type_choices(),
            'accounts': sorted(out, key=lambda x: (x['code'])), 'total_debit_paise': total_d, 'total_credit_paise': total_c,
            'balanced': total_d == total_c, 'income_paise': income, 'expense_paise': expense, 'profit_paise': income - expense,
            'assets_paise': by_nature.get('asset', 0), 'liabilities_paise': -by_nature.get('liability', 0), 'equity_paise': -by_nature.get('equity', 0),
            'settings': _settings_for_report(db, entity_id), 'defaults': _defaults_for_report(db, entity_id),
            'basis': 'Posted GL journals (reversals included, so a reversed entry nets to zero). Not statutory accounts; '
                     'opening balances, depreciation, closing stock and year-end adjustments are not covered.'}


def account_type_choices() -> list[dict]:
    """The account types a person may pick, in the one order, for every form that makes or changes an account."""
    return [{'key': k, 'nature': v[0], 'label': v[2]} for k, v in ZOHO_ACCOUNT_TYPES.items()]


def text_entries(db: Session, entity_id: int, allowed_projects=None, limit: int = 200) -> list[dict]:
    entry = FinanceTextEntry
    rows = db.execute(select(entry.id, entry.entry_date, entry.narration, entry.total_paise,
                             entry.project_id, entry.journal_id, entry.ticket_id)
                      .where(entry.entity_id == entity_id).order_by(entry.id.desc()).limit(limit)).all()
    # Keep the entity-wide limit before applying project visibility.
    visible = [row for row in rows if allowed_projects is None or row.project_id is None
               or row.project_id in allowed_projects]
    journal_ids = {row.journal_id for row in visible if row.journal_id is not None}
    reversed_ids = set()
    lines_by_journal = {}
    if journal_ids:
        reversed_ids = set(db.scalars(select(FinanceReversal.original_journal_id)
                                      .where(FinanceReversal.original_journal_id.in_(journal_ids))))
        lines_by_journal = _journal_lines(db, journal_ids)
    return [{'id': row.id, 'date': row.entry_date, 'narration': row.narration,
             'total_paise': row.total_paise, 'project_id': row.project_id,
             'journal_id': row.journal_id, 'ticket_id': row.ticket_id,
             'reversed': row.journal_id in reversed_ids, 'lines': lines_by_journal.get(row.journal_id, [])}
            for row in visible]


def journal_lines(db: Session, journal_id) -> list[dict]:
    if journal_id is None:
        return []
    return _journal_lines(db, {journal_id}).get(journal_id, [])


def _journal_lines(db: Session, journal_ids: set[int]) -> dict[int, list[dict]]:
    rows = db.execute(select(GLLine.journal_id, GLLine.side, GLLine.amount_paise, GLAccount.id, GLAccount.name)
                      .join(GLAccount, GLAccount.id == GLLine.account_id)
                      .where(GLLine.journal_id.in_(journal_ids)).order_by(GLLine.id))
    grouped = {}
    for journal_id, side, amount, account_id, account_name in rows:
        grouped.setdefault(journal_id, []).append({
            'side': 'Dr' if side == 'debit' else 'Cr', 'account': account_name,
            'account_id': account_id, 'amount_paise': amount})
    return grouped


def ideas(db: Session, entity_id: int) -> list[dict]:
    """Ways the chart could be better. Suggestions for a person; nothing changes by itself."""
    rows = chart_rows(db, entity_id)
    accounts = [{'id': r['id'], 'name': r['name'], 'is_group': r['is_group'] or not r['postable'], 'code': r['code']} for r in rows.values()]
    usage = dict(db.execute(select(GLLine.account_id, func.count()).join(GLJournal, GLJournal.id == GLLine.journal_id)
                            .where(GLJournal.entity_id == entity_id).group_by(GLLine.account_id)).all())
    edited = {}
    item = ApprovalTicketItem
    history = db.execute(select(item.after_data, item.field_evidence).where(item.item_type == 'finance_text_entry'))
    for after_data, field_evidence in history:
        after_data = after_data or {}
        if after_data.get('entity_id') != entity_id:
            continue
        for name in after_data.get('slots') or {}:
            fixed, total = edited.get(name, (0, 0))
            marker = ((field_evidence or {}).get('slots.' + name) or {}).get('marker')
            edited[name] = (fixed + (marker in ('edited', 'answered')), total + 1)
    return T.improvement_ideas(accounts, usage, edited)
