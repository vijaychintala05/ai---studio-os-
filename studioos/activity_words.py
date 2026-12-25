"""The activity log in words a person can read. The log itself never changes; only what is shown of it does."""
import re

from sqlalchemy import select

from .db import ApprovalTicketItem, User


def sender_names(db, rows) -> dict[str, str]:
    """Sign-in name to the person's own name, for everyone in these log lines."""
    return {username: name for username, name in db.execute(
        select(User.username, User.display_name).where(User.username.in_({x.actor for x in rows} or {''}))) if name}


def _plain_audit(x,said=None):
    """'Ticket #14, item #14: update_task' read as 'Saved: Task update' (and the owner's self-approval note in plain words)
    for Home's recent activity; the log itself is unchanged."""
    from .chat_ux import ITEM_TITLES
    if x.action=='owner_self_approval':
        m=re.fullmatch(r'Owner approved their own money entry \(ticket #\d+, ([a-z ]+)\)',x.description or '')
        kind=m.group(1).replace(' ','_') if m else ''
        return f'Owner approved their own entry: {ITEM_TITLES[kind]}' if kind in ITEM_TITLES else None
    m=re.fullmatch(r'Approved ticket #(\d+); ([a-z_]+); journal via deterministic engine',x.description or '')
    if m:
        name=ITEM_TITLES.get(m.group(2)) or m.group(2).removeprefix('finance_').replace('_',' ').capitalize()
        return f'Saved to the books: {name} (request #{m.group(1)})'
    m=re.fullmatch(r'[Tt]icket #\d+: standard \w+ v\d+ \(sha256 [0-9a-f]+\): (.+)',x.description or '')
    if m:return f'Chart of accounts installed: {m.group(1)}'
    m=re.match(r'Created ([a-z_]+) proposal\b',x.description or '')
    if m:
        name=ITEM_TITLES.get(m.group(1)) or m.group(1).removeprefix('finance_').replace('_',' ').capitalize()
        return f'Asked for approval: {name}'
    m=re.fullmatch(r'Approved expense from ticket #(\d+) posted to journal #\d+\.?',x.description or '')
    if m:return f'Saved to the books: Expense (request #{m.group(1)})'
    m=re.match(r'Ticket #(\d+), item #(\d+): ([a-z_]+)',x.description or '')
    if m:
        name=ITEM_TITLES.get(m.group(3)) or m.group(3).removeprefix('finance_').replace('_',' ').capitalize()
        what=(said or {}).get(int(m.group(2)))
        return f"Saved: {name}{f', {what}' if what else ''}"
    # Anything else the log wrote for itself: without the code words and the data in brackets.
    text=x.description or ''
    plain=re.sub(r'\s*[\[{][^\[\]{}]*[\]}]','',text)
    plain=re.sub(r'\b[a-z]+(?:_[a-z]+)+\b',lambda w:ITEM_TITLES.get(w.group(0)) or w.group(0).replace('_',' '),plain).strip()
    return plain if plain and plain!=text else None

def _said_of_items(db,rows):
    """The name of what each saved request item was about (a task's title, an invoice number), read in one go."""
    ids={int(m.group(1)) for x in rows if (m:=re.match(r'Ticket #\d+, item #(\d+):',x.description or ''))}
    out={}
    for ident,data in db.execute(select(ApprovalTicketItem.id,ApprovalTicketItem.after_data).where(ApprovalTicketItem.id.in_(ids or {-1}))):
        values={**(data or {}),**((data or {}).get('values') or {} if isinstance((data or {}).get('values'),dict) else {})}
        for key in ('title','name','invoice_number','po_number','quote_number','note_number','display_name'):
            if isinstance(values.get(key),str) and values[key].strip():out[ident]=values[key].strip()[:80];break
    return out


TASK_WORDS = {'title': 'Name', 'assignee': 'Given to', 'due_date': 'Due', 'status': 'Status', 'progress': 'Progress',
              'priority': 'Priority', 'project': 'Project'}
TASK_ACTIONS = {'create_task': 'Made this task', 'task_comment': 'Wrote a comment', 'delete_task': 'Removed this task'}


def _task_value(key, value) -> str:
    from .task_panel import TASK_STATUSES
    from .validators import day_or_none
    if value in (None, ''):
        return 'empty'
    if key == 'status':
        return {**dict(TASK_STATUSES), 'closed': 'Done', 'cancelled': 'Cancelled'}.get(str(value), str(value).replace('_', ' ').capitalize())
    if key == 'progress':
        return f'{value}%'
    day = day_or_none(value) if key == 'due_date' else None
    return f'{day.day} {day:%b %Y}' if day else str(value)[:80]


def _task_change(item) -> str | None:
    """'Status: Not started to Done' for a saved change to a task, from the request that was approved."""
    if item.item_type in TASK_ACTIONS:
        return TASK_ACTIONS[item.item_type]
    if item.item_type != 'update_task':
        return None
    before, after = item.before_data or {}, item.after_data or {}
    changed = [f'{word}: {_task_value(key, before.get(key))} to {_task_value(key, after[key])}' for key, word in TASK_WORDS.items()
               if key in after and key in before and str(after[key] or '') != str(before[key] or '')
               and not (key == 'progress' and after.get('status') != before.get('status'))]
    return '; '.join(changed) or 'Changed the details'


def task_history(db, rows) -> list[dict]:
    """The log lines of one task, newest first: who did what and when."""
    ids = {x.id: int(m.group(1)) for x in rows if (m := re.match(r'Ticket #\d+, item #(\d+):', x.description or ''))}
    items = {i.id: i for i in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.id.in_(set(ids.values()) or {-1})))}
    names, out = sender_names(db, rows), []
    for x in rows:
        item = items.get(ids.get(x.id))
        out.append({'id': x.id, 'action': x.action, 'actor': names.get(x.actor) or x.actor,
                    'description': (_task_change(item) if item else None) or _plain_audit(x) or x.description,
                    'created_at': x.created_at.isoformat() if x.created_at else ''})
    return out
