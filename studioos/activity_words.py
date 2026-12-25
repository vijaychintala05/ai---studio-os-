"""The activity log in words a person can read. The log itself never changes; only what is shown of it does."""
import re

from sqlalchemy import select

from .db import ApprovalTicketItem, User


def sender_names(db, rows) -> dict[str, str]:
    """Sign-in name to the person's own name, for everyone in these log lines."""
    return {username: name for username, name in db.execute(
        select(User.username, User.display_name).where(User.username.in_({x.actor for x in rows} or {''}))) if name}


def _plain_audit(x,said=None,names=None):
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
    if x.action in PLAIN_ACTIONS:
        return PLAIN_ACTIONS[x.action]
    text = x.description or ''
    plain = _cleaned(text, names or {})
    return plain if plain and plain != text else None


PLAIN_ACTIONS = {
    'universal_metadata_record': 'Saved: Record', 'universal_metadata_relation': 'Saved: Link between record types',
    'universal_metadata_type': 'Saved: Record type', 'universal_metadata_workflow': 'Saved: Workflow',
    'reject_ticket_item': 'Rejected a request', 'return_ticket_item': 'Returned a request for correction',
    'approve_ticket_item': 'Approved a request', 'edit_ticket_item': 'Corrected a request before approving it',
    'intake_received': 'File received', 'project_chat': 'Wrote in a project chat', 'site_photo': 'Added a site photo',
}


def _cleaned(text: str, names: dict) -> str:
    """A line the log wrote for itself, without request and journal numbers, code words or data in brackets, and with
    people, dates and amounts as the screens show them."""
    from .chat_ux import ITEM_TITLES
    from .money_format import inr
    from .validators import day_or_none

    def day(m):
        found = day_or_none(m.group(0))
        return f'{found.day} {found:%b %Y}' if found else m.group(0)

    def people(m):
        said = [names.get(n, n) for n in re.findall(r"'([^']+)'", m.group(2))]
        return f"{m.group(1)} {', '.join(said) or 'nobody'}"

    out = re.sub(r'\b(added|removed) \[([^\]]*)\]', people, text)
    out = re.sub(r'^(Ticket|Change request) #\d+(, item #\d+)?:?\s*', '', out)
    out = re.sub(r'\s*\((?:sha256|journal) [^)]*\)', '', out)
    out = re.sub(r'\s*[\[{][^\[\]{}]*[\]}]', '', out)
    out = re.sub(r'\s+through ticket #\d+', '', out)
    out = re.sub(r'\b\d{4}-\d{2}-\d{2}\b', day, out)
    out = re.sub(r'₹([\d,]+)\.(\d{2})\b', lambda m: inr(int(m.group(1).replace(',', '')) * 100 + int(m.group(2))), out)
    out = re.sub(r'\b[a-z]+(?:_[a-z]+)+\b', lambda w: ITEM_TITLES.get(w.group(0)) or w.group(0).replace('_', ' '), out)
    for username, name in names.items():
        out = re.sub(rf'(?<![\w@.]){re.escape(username)}(?![\w@.-]*\w)', lambda m, name=name: name, out)
    out = out.strip()
    return out[:1].upper() + out[1:]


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


def everybody(db) -> dict[str, str]:
    """Sign-in name to own name, where the two differ, for names written inside a log line."""
    return {u: n for u, n in db.execute(select(User.username, User.display_name)) if n and n != u}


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
    if type(after.get('add_time_minutes')) is int:
        from .approval_facts import time_words
        changed.append(f'Added {time_words(after["add_time_minutes"])} of time')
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
