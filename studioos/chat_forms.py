"""Chat-driven Books forms for Purchase Orders (finance_po) and Supplier Bill Payments
(finance_direct_bill_payment, finance_payment).

Nothing is written to a business table here: every chat turn only drafts or edits a pending
approval ticket item. Posting still requires human approval and passes full accounting validation.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from sqlalchemy import select

CHAT_PO_PAYMENT_TYPES = frozenset({'finance_po', 'finance_direct_bill_payment', 'finance_payment'})
HIDDEN = frozenset({'entity_id', 'bank_id', 'request_key', 'idempotency_key'})

WORDS = {
    'supplier_id': ['vendor', 'supplier', 'paid to'],
    'project_id': ['project'],
    'po_number': ['purchase order number', 'purchase order #', 'po number', 'po no', 'po #'],
    'amount_paise': ['order amount', 'amount', 'budget', 'cost', 'price', 'total'],
    'bill_id': ['bill', 'invoice'],
    'payment_date': ['payment date', 'paid on', 'date'],
    'paid_through_id': ['paid through', 'paid from', 'paid by', 'pay from'],
    'payment_reference': ['payment reference', 'reference', 'utr', 'cheque number', 'cheque no'],
}
_MONTHS = {m: i for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
_DAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
_NEW_THING = re.compile(
    r'^\s*(?:please\s+)?(?:create|new|record|log|raise|book|'
    r'start\s+(?:a\s+|an\s+|new\s+)?(?:project|task|expense|payment|purchase\s+order|po)|'
    r'add\s+(?:a\s+|an\s+)?(?:new\s+)?(?:project|task|expense|payment|client|vendor|person))\b',
    re.I,
)
_LEAD = re.compile(
    r'^\s*(?:please\s+)?(?:also\s+|and\s+)?(?:set\s+|change\s+|update\s+|make\s+|put\s+|edit\s+|correct\s+|use\s+|add\s+|with\s+)?'
    r'(?:the\s+|its\s+|his\s+|her\s+)?',
    re.I,
)
_SEP = re.compile(r'^\s*(?:is|to|as|=|:|should be|will be|-)\s*', re.I)


def parse_date(text, today=None):
    t = ' '.join(str(text or '').lower().replace(',', ' ').split()).rstrip('.')
    if today is None:
        from .chart_of_accounts import local_today
        today = local_today()
    if t in ('today', 'now'):
        return today.isoformat()
    if t == 'tomorrow':
        return (today + timedelta(days=1)).isoformat()
    if t == 'yesterday':
        return (today - timedelta(days=1)).isoformat()
    try:
        m = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', t)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        m = re.fullmatch(r'(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})', t)
        if m:
            year = int(m[3]) + (2000 if int(m[3]) < 100 else 0)
            return date(year, int(m[2]), int(m[1])).isoformat()
        for pattern, order in (
            (r'(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]{3,9})(?:\s+(\d{4}))?', 'dm'),
            (r'([a-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?', 'md'),
        ):
            m = re.fullmatch(pattern, t)
            if m:
                day, month = (m[1], m[2]) if order == 'dm' else (m[2], m[1])
                month_num = _MONTHS.get(month[:3])
                if month_num:
                    year = int(m[3]) if m[3] else today.year
                    found = date(year, month_num, int(day))
                    if not m[3] and (today - found).days > 183:
                        found = date(year + 1, month_num, int(day))
                    return found.isoformat()
        m = re.fullmatch(r'(?:next\s+|on\s+)?([a-z]+)', t)
        if m and m[1] in _DAYS:
            ahead = (_DAYS.index(m[1]) - today.weekday()) % 7 or 7
            return (today + timedelta(days=ahead)).isoformat()
    except ValueError:
        return None
    return None


_SAID_DAY = re.compile(r'\b(today|aaj|tomorrow|yesterday)\b|\b(?:by|on|before|due|this)\s+(' + '|'.join(_DAYS) + r')\b', re.I)


def said_day(message, *, planned, today=None):
    """The one day a message names, as a date. None when it names none, several, or one that could mean two things.

    `planned` is for tasks, where a weekday is the coming one. Money and site notes look back, so only today and yesterday count.
    """
    words = {(m[1] or m[2]).lower().replace('aaj', 'today') for m in _SAID_DAY.finditer(str(message or ''))}
    if len(words) != 1:
        return None
    word = words.pop()
    if word == 'yesterday' if planned else word not in ('today', 'yesterday'):
        return None
    if today is None:
        from .chart_of_accounts import local_today
        today = local_today()
    if word in _DAYS and _DAYS.index(word) == today.weekday():
        return None                                     # said on a Friday, "by Friday" may be today or next week
    return parse_date(word, today)


KAL = re.compile(r'\bkal\b', re.I)


def kal_day(message, *, planned, today=None):
    """'kal' is yesterday or tomorrow. Money and site notes look back and tasks look ahead; the person is still asked."""
    text = str(message or '')
    if not KAL.search(text) or _SAID_DAY.search(text) or re.search(r'\b\d{4}-\d{2}-\d{2}\b', text):
        return None
    from .ai_reader import FUTURE, PAST
    if not planned and FUTURE.search(text) and not PAST.search(text):
        return None                                     # money or site news about tomorrow: nothing has happened yet
    if today is None:
        from .chart_of_accounts import local_today
        today = local_today()
    return (today + timedelta(days=1 if planned else -1)).isoformat()


_OTHER_DATE = re.compile(r'\d{1,2}(?:st|nd|rd|th)?\s+(?:' + '|'.join(_MONTHS) + r')|(?:' + '|'.join(_MONTHS) + r')[a-z]*\s+\d|\d[/-]\d', re.I)


def right_weekday(message, value, today=None):
    """The date a model gave, unless the person named one weekday and the date falls on another: then the day they named."""
    said = {m[2].lower() for m in _SAID_DAY.finditer(str(message or '')) if m[2]}
    from .validators import day_or_none
    given = day_or_none(value) if isinstance(value, str) else None
    if len(said) != 1 or len(_SAID_DAY.findall(message)) != 1 or _OTHER_DATE.search(message) or not given or given.weekday() == _DAYS.index(next(iter(said))):
        return value
    return said_day(message, planned=True, today=today) or value


def day_asks(items):
    """One tap for a day that came from 'kal', on whichever draft it is."""
    from .chart_of_accounts import local_today
    today, asks = local_today(), []
    for item in items:
        if item.get('status') != 'pending' or item.get('revision'):
            continue
        for field in item.get('fields') or []:
            if field['key'] not in ('date', 'slots.date', 'due_date') or field.get('marker') != 'guessed' or field.get('source') != 'kal':
                continue
            other = ('Tomorrow', today + timedelta(days=1)) if field['key'] == 'due_date' else ('Yesterday', today - timedelta(days=1))
            asks.append({'id': f'kal-{item["id"]}', 'text': 'You said “kal”. Which day was it?' if other[0] == 'Yesterday' else 'You said “kal”. Which day is it for?',
                         'field': field['key'], 'item_id': item['id'], 'free_text': False, 'tap': True,
                         'choices': [{'label': f'{name}, {day.day} {day:%b}', 'value': day.isoformat()} for name, day in (other, ('Today', today))]})
    return asks


def _day_for_one_of_several(row, message):
    """One entry of several from the same message. The one day the message names holds for each of them, except that a task
    with no day is left without one: it is not clear that the day was meant for it."""
    kind = row.get('intent')
    if kind not in ('create_task', 'record_cost', 'site_update') or _OTHER_DATE.search(str(message or '')):
        return row
    planned = kind == 'create_task'
    key = 'due_date' if planned else 'date'
    data = dict(row.get('data') or {})
    kal = kal_day(message, planned=planned)
    if kal:
        data[key] = kal
        if planned and data.get('start_date'):
            data['start_date'] = None
        return {**row, 'data': data, 'unsure_day': key}
    if planned and data.get(key) and not re.search(r'\bin\s+\w+\s+(?:days?|weeks?|months?)\b|\bnext\b', message, re.I):
        data[key] = right_weekday(message, data[key])
    elif not planned:
        data[key] = said_day(message, planned=False) or data.get(key)
    return {**row, 'data': data}


def keep_what_was_said(intent, extracted, message):
    """Fill in a day or a site note the person clearly gave but the AI left out, and drop its question about that day."""
    definitions = extracted.get('items') or []
    if len(definitions) > 1:
        return {**extracted, 'items': [_day_for_one_of_several(row, message) for row in definitions]}
    if intent not in ('create_task', 'record_cost', 'site_update'):
        return extracted
    if definitions and definitions[0].get('intent', intent) != intent:
        return extracted
    data = dict((definitions[0].get('data') if definitions else None) or extracted.get('data') or {})
    if intent == 'site_update' and not str(data.get('note') or '').strip():
        # A live model often calls the note something else; unknown names are dropped later, and the words with them.
        data['note'] = next((str(data[k]).strip() for k in ('description', 'details', 'text', 'update') if data.get(k)), None)
    if intent == 'site_update' and data.get('note'):
        # A shortened note that lost a figure ("8 labour") is replaced by the person's own words.
        said = str(message or '').replace(str(data.get('project') or '\0'), '')
        if set(re.findall(r'\d+', said)) - set(re.findall(r'\d+', str(data['note']))):
            data['note'] = str(message).strip()
    key = 'due_date' if intent == 'create_task' else 'date'
    if not data.get(key):
        day = said_day(message, planned=intent == 'create_task')
        if day and (intent != 'create_task' or data.get('start_date') in (None, '', day)):
            data[key] = day
    elif intent == 'create_task':
        data[key] = right_weekday(message, data[key])
    kal = kal_day(message, planned=intent == 'create_task')
    if kal:
        data[key] = kal                                 # a model's own reading of "kal" is a coin toss: the card asks
        if intent == 'create_task' and data.get('start_date'):
            data['start_date'] = None
    questions = extracted.get('questions') or []
    if data.get(key):
        questions = [q for q in questions if not (isinstance(q, str) and re.search(r'\b(?:date|day)\b', q, re.I))]
    return {**extracted, 'data': data, 'questions': questions, **({'unsure_day': key} if kal else {}),
            **({'items': [{**definitions[0], 'data': data}]} if definitions else {})}


def _entity_for(db, after):
    from .db import AccountingEntity, GLAccount
    if type(after.get('entity_id')) is int:
        return after['entity_id']
    ident = after.get('paid_through_id')
    account = db.get(GLAccount, ident) if type(ident) is int else None
    if account is not None:
        return account.entity_id
    return db.scalar(select(AccountingEntity.id).order_by(AccountingEntity.id).limit(1))


def _vendors(db):
    from .db import Party
    return [
        {'value': p.id, 'label': p.name}
        for p in db.scalars(select(Party).where(Party.kind == 'vendor', Party.deleted_at.is_(None)).order_by(Party.name))
    ]


def next_po_number(db, entity_id: int) -> str:
    """Return the next free PO-0001 style purchase order number for this company."""
    from .db import FinancePurchaseOrder
    used = set(db.scalars(select(FinancePurchaseOrder.po_number).where(FinancePurchaseOrder.entity_id == entity_id)))
    n = len(used) + 1
    while f'PO-{n:04d}' in used:
        n += 1
    return f'PO-{n:04d}'


def open_bills(db, entity_id: int, direct: bool) -> list[dict]:
    """Return unpaid supplier bills (direct or PO-linked) with owed_paise > 0, newest first."""
    from .books_routes import bill_rows
    from .chart_of_accounts import local_today
    from .db import Party
    names = {p.id: p.name for p in db.scalars(select(Party).where(Party.kind == 'vendor'))}
    rows = [
        r for r in bill_rows(db, local_today(), entity_id=entity_id)
        if r['owed_paise'] > 0 and bool(r.get('direct_bill')) == bool(direct)
    ]
    rows.sort(key=lambda r: r['id'], reverse=True)
    return [{**r, 'supplier': names.get(r['supplier_id'], '')} for r in rows[:60]]


def specs_for(db, user, item_type: str, after: dict | None, project_rows=()) -> list[dict]:
    """Return the ordered form field specs for chat PO and supplier bill payment cards."""
    after = after or {}
    if item_type == 'finance_po':
        return [
            {'key': 'supplier_id', 'label': 'Vendor', 'type': 'select', 'required': True, 'choices': _vendors(db)},
            {'key': 'project_id', 'label': 'Project', 'type': 'select', 'required': True,
             'choices': [{'value': p['id'], 'label': p['name']} for p in project_rows]},
            {'key': 'po_number', 'label': 'Purchase Order#', 'type': 'text', 'required': True},
            {'key': 'amount_paise', 'label': 'Order amount', 'type': 'money', 'required': True},
        ]
    if item_type in ('finance_payment', 'finance_direct_bill_payment'):
        from .db import FinanceDirectBill, FinanceSupplierBill
        from .paid_through import list_accounts
        bill = None
        ident = after.get('bill_id')
        entity = None
        if type(ident) is int:
            bill = db.get(FinanceDirectBill if item_type == 'finance_direct_bill_payment' else FinanceSupplierBill, ident)
            entity = bill.entity_id if bill else None
        if entity is None:
            entity = _entity_for(db, after)
        bills = open_bills(db, entity, item_type == 'finance_direct_bill_payment') if entity else []
        if bill is not None and not any(b['id'] == bill.id for b in bills):
            bills.append({'id': bill.id, 'supplier': '', 'invoice_number': bill.invoice_number, 'owed_paise': 0, 'due_date': bill.due_date})
        choices = [
            {
                'value': b['id'],
                'label': f"{b['supplier']} · {b['invoice_number']} · owes ₹{b['owed_paise'] / 100:,.2f}"
                + (f" · due {b['due_date']}" if b.get('due_date') else ''),
            }
            for b in bills
        ]
        paying = [
            {'value': a['id'], 'label': a['name']}
            for a in (list_accounts(db, entity, user) if entity else [])
            if a.get('kind') in ('bank', 'cash')
        ]
        return [
            {'key': 'bill_id', 'label': 'Bill', 'type': 'select', 'required': True, 'choices': choices},
            {'key': 'amount_paise', 'label': 'Amount', 'type': 'money', 'required': True},
            {'key': 'payment_date', 'label': 'Payment Date', 'type': 'date', 'required': True},
            {'key': 'paid_through_id', 'label': 'Paid Through', 'type': 'select', 'required': True, 'choices': paying},
            {'key': 'payment_reference', 'label': 'Reference# (UTR or cheque no.)', 'type': 'text', 'required': True},
        ]
    return []


def _label_of(spec: dict, value):
    for c in spec.get('choices') or []:
        if str(c['value']) == str(value):
            return c['label']
    return None


def merge(db, user, item: dict, fields: list[dict], project_rows=()) -> list[dict]:
    """Merge chat PO/payment specs into the card's field list (required first, plumbing hidden)."""
    after = item.get('after') or {}
    specs = specs_for(db, user, item.get('item_type', ''), after, project_rows)
    if not specs:
        return [f for f in fields if f['key'] not in HIDDEN]
    existing = {f['key']: f for f in fields}
    out = []
    for spec in sorted(specs, key=lambda s: not s['required']):
        key = spec['key']
        value = after.get(key)
        base = existing.get(key)
        field = dict(base) if base else {'key': key, 'label': spec['label'], 'display': '—', 'raw': None, 'marker': 'missing', 'source': None}
        field.update({'label': spec['label'], 'type': spec['type'], 'required': spec['required']})
        if spec.get('choices') is not None:
            field['choices'] = spec['choices']
        if value in (None, '', []):
            field.update({'raw': None, 'display': '—', 'marker': 'missing'})
        else:
            field['raw'] = value
            shown = _label_of(spec, value)
            if shown:
                field['display'] = shown
        out.append(field)
    seen = {s['key'] for s in specs}
    out.extend(f for f in fields if f['key'] not in seen and f['key'] not in HIDDEN)
    return out


def missing_labels(item_type: str, data: dict | None) -> list[str]:
    data = data or {}
    if item_type == 'finance_po':
        pairs = (('supplier_id', 'Vendor'), ('project_id', 'Project'), ('po_number', 'Purchase Order#'), ('amount_paise', 'Order amount'))
        return [label for key, label in pairs if data.get(key) in (None, '', 0)]
    if item_type in ('finance_payment', 'finance_direct_bill_payment'):
        pairs = (('bill_id', 'Bill'), ('amount_paise', 'Amount'), ('payment_date', 'Payment Date'),
                 ('paid_through_id', 'Paid Through'), ('payment_reference', 'Reference#'))
        return [label for key, label in pairs if data.get(key) in (None, '', 0)]
    return []


def missing_flag(item_type: str, data: dict | None) -> list[str]:
    gaps = missing_labels(item_type, data)
    return ['MISSING required: ' + ', '.join(gaps) + ' (fill these in before approving)'] if gaps else []


def _aliases(spec: dict) -> list[str]:
    words = [spec['label'].lower().rstrip('#').strip(), *WORDS.get(spec['key'], [])]
    return [w for w in dict.fromkeys(words) if len(w) >= 2]


def _choice(spec: dict, text: str):
    t = text.strip().strip('.').casefold()
    choices = spec.get('choices') or []
    scored = []
    for c in choices:
        label, value = str(c['label']).casefold(), str(c['value']).casefold()
        names = {label, value, label.split(' · ', 1)[-1]}
        if t in names:
            scored.append((0, c))
        elif any(n.startswith(t) for n in names):
            scored.append((1, c))
        elif any(t in n for n in names):
            scored.append((2, c))
    if not scored:
        return None, 'Choose ' + spec['label'] + ' from: ' + ', '.join(str(c['label']) for c in choices[:8]) + ('…' if len(choices) > 8 else '') + '.'
    best = min(s for s, _ in scored)
    top = [c for s, c in scored if s == best]
    if len(top) > 1:
        return None, f"More than one {spec['label']} fits “{text.strip()}”: " + ', '.join(str(c['label']) for c in top[:6]) + '. Say which one.'
    return top[0]['value'], None


def _value(spec: dict, text: str, today=None):
    kind = spec['type']
    text = text.strip().strip(',;').strip()
    if kind == 'date':
        got = parse_date(text, today)
        return (got, None) if got else (None, f"I couldn’t read “{text}” as a date. Say it like 5 December 2026 or 2026-12-05.")
    if kind == 'money':
        from .providers import detect_money, parse_money
        paise = detect_money(text) or parse_money(text)
        return (paise, None) if paise else (None, 'Say the amount in rupees, like 12,500 or 2 lakh.')
    if kind in ('select', 'person', 'project'):
        return _choice(spec, text)
    return (text[:400], None) if text else (None, None)


def patch_from_text(db, user, item, message: str, project_rows=(), today=None):
    """Apply natural-language field updates to a pending PO or bill payment draft."""
    if item.item_type not in CHAT_PO_PAYMENT_TYPES or _NEW_THING.match(message):
        return None
    after = dict(item.after_data or {})
    specs = specs_for(db, user, item.item_type, after, project_rows)
    if not specs:
        return None
    pairs = sorted(((a, s) for s in specs for a in _aliases(s)), key=lambda p: -len(p[0]))
    pattern = re.compile(r'(?<![\w])(' + '|'.join(re.escape(a) for a, _ in pairs) + r')(?![\w])', re.I)
    hits = list(pattern.finditer(message))
    if not hits:
        return None
    lead = _LEAD.match(message).end()
    first_ok = message[lead:hits[0].start()].strip() == ''
    explicit = any(_SEP.match(message[h.end():]) for h in hits)
    if not (first_ok or explicit):
        return None
    by_alias = {a.casefold(): s for a, s in pairs}
    changes, errors, labels = {}, [], {}
    for i, h in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(message)
        chunk = _SEP.sub('', message[h.end():end], count=1).strip()
        chunk = re.sub(r'\s+(?:and|,|;)\s*$', '', chunk).strip(' ,;.')
        spec = by_alias[h.group(1).casefold()]
        if not chunk:
            continue
        value, error = _value(spec, chunk, today)
        if error:
            errors.append(error)
            continue
        if value is None:
            continue
        key = spec['key']
        old = after.get(key)
        after[key] = value
        changes[key] = (old, value)
        labels[key] = spec['label']
    if not changes and not errors:
        return None
    return {'changes': changes, 'after': after, 'errors': errors, 'labels': labels}
