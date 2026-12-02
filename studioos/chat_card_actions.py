"""One-time, user-bound authorizations for drafting changes from chat cards."""
from datetime import date, timedelta
from hashlib import sha256
import secrets

from sqlalchemy import select, update

from . import chat_cards, chat_query
from .access import visible_project_ids
from .chat_card_words import label
from .db import ApprovalTicket, ChatCardToken, Task, User, add_audit, now
from .work_rules_core import CLOSED_TASK_STATUSES

ACTION_TITLES = {'complete': 'Mark done', 'due_date': 'Change due date', 'reassign': 'Reassign', 'comment': 'Add comment'}
ACTION_ROLES = {
    'complete': ('admin', 'manager', 'architect', 'site_engineer'),
    'due_date': ('admin', 'manager', 'architect'),
    'reassign': ('admin', 'manager', 'architect'),
    'comment': ('admin', 'manager', 'architect', 'site_engineer'),
}
INPUT_TITLES = {'due_date': 'New due date', 'reassign': 'Team member name or username', 'comment': 'Comment'}
TOKEN_TTL = timedelta(minutes=10)


def _digest(token):
    return sha256(token.encode('ascii')).hexdigest()


def issue_task_actions(db, user, message_id, cards, language):
    if user.role not in ACTION_ROLES['complete']:
        return
    for card in cards:
        nodes = card['component']['children']
        task_link = next((node for node in nodes if node.get('view') == 'tasks' and 'recordId' in node), None)
        if task_link is None:
            continue
        task = db.get(Task, task_link['recordId'])
        if task is None or task.deleted_at:
            continue
        for action, title in ACTION_TITLES.items():
            if user.role not in ACTION_ROLES[action] or (action != 'comment' and task.status in CLOSED_TASK_STATUSES):
                continue
            token = secrets.token_urlsafe(32)
            db.add(ChatCardToken(token_hash=_digest(token), user_id=user.id, message_id=message_id,
                                 task_id=task.id, action=action, expires_at=now() + TOKEN_TTL))
            key = f"v{len(card['dataModel'])}"
            card['dataModel'][key] = label(language, title)
            button = {'type': 'Button', 'text': '/' + key, 'token': token, 'action': action, 'cardId': message_id}
            if action in INPUT_TITLES:
                field = f"v{len(card['dataModel'])}"
                card['dataModel'][field] = label(language, INPUT_TITLES[action])
                button['field'] = '/' + field
            nodes.append(button)
        chat_cards.validate_card(card)

def issue_approval(db, user, message_id, ticket_id):
    from .main import ticket_view

    ticket = db.get(ApprovalTicket, ticket_id)
    if ticket is None or (user.role not in ('admin', 'manager') and ticket.submitter_id != user.id):
        return None
    preview = ticket_view(db, user, ticket)
    if not preview.get('can_approve'):
        return None
    token = secrets.token_urlsafe(32)
    fingerprints = {str(item['id']): item['review_fingerprint'] for item in preview['items']}
    db.add(ChatCardToken(token_hash=_digest(token), user_id=user.id, message_id=message_id,
                         ticket_id=ticket_id, action='approve', review_fingerprints=fingerprints,
                         expires_at=now() + TOKEN_TTL))
    return {'preview': preview, 'token': token, 'card_id': message_id}


def consume(db, user, token, message_id, action):
    """Claim once in the same transaction as the resulting draft."""
    if not chat_query.enabled() or (action != 'approve' and user.role not in ACTION_ROLES.get(action, ())):
        return None
    timestamp = now()
    return db.scalar(update(ChatCardToken).where(
        ChatCardToken.token_hash == _digest(token),
        ChatCardToken.user_id == user.id,
        ChatCardToken.message_id == message_id,
        ChatCardToken.action == action,
        ChatCardToken.used_at.is_(None),
        ChatCardToken.expires_at > timestamp,
    ).values(used_at=timestamp).returning(ChatCardToken))


def task_draft(db, user, task_id, action, value):
    task = db.get(Task, task_id)
    projects = chat_query.active_projects(db, visible_project_ids(db, user))
    if (not task or task.deleted_at or task.project_id not in projects
            or (action != 'comment' and task.status in CLOSED_TASK_STATUSES)):
        raise ValueError('This task is no longer available to change.')
    data = {'id': task.id, 'project': task.project_id, 'title': task.title}
    if action == 'complete':
        data.update(status='done', progress=100)
    elif action == 'due_date':
        try:
            data['due_date'] = date.fromisoformat(value).isoformat()
        except ValueError:
            raise ValueError('Enter a valid due date.') from None
    elif action == 'reassign':
        matches = [member for member in db.scalars(select(User).where(User.active.is_(True), User.role != 'viewer'))
                   if value.casefold() in (member.username.casefold(), (member.display_name or '').casefold())]
        if len(matches) != 1:
            raise ValueError('Enter the name or username of one active team member.')
        member = matches[0]
        permitted = visible_project_ids(db, member)
        if permitted is not None and task.project_id not in permitted:
            raise ValueError('Choose a team member who can see this project.')
        data['assignee'] = member.display_name or member.username
    elif action == 'comment':
        data = {'id': task.id, 'project': task.project_id, 'note': value}
    add_audit(db, 'chat_card_action', 'task', task.id, f'Chat card action: {action}', user.username)
    return data
