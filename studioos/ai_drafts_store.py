"""AI Chat V2 draft store (PR5): a draft's id, versions, plain-words changes, version-bound approval and receipt.

See CHAT_V2_PLAN.md section 3, item 4. In plain words:

* A draft is NOT a new kind of record. It is a thin wrapper around one approval-ticket item, which is where the proposed
  values really live. This file never writes a business table. Editing and approving go through the same ticket code the
  screens use (``main.edit_ticket_item``, ``main.approve_ticket_item``, ``main.commit_ticket``), so every role, project,
  period-lock and two-person check there still applies. The only thing written here is the draft's own bookkeeping
  (``ai_drafts`` and ``ai_draft_versions``), which holds no business state.
* Each edit makes a new numbered version (the values and the ticket's review fingerprint at that moment).
* An approval names the version the person looked at. If the draft has moved on since (a newer version, or the ticket item
  changed another way, for example on the Books screen), the approval is refused and the person is told to look again.
* Whether chat may approve at all is still the owner's decision (CHAT_V2_PLAN.md section 7, item 4): the route for it is
  off unless ``STUDIOOS_CHAT_APPROVE=true``. The function here only exists so the rule is built once, correctly.
"""
from __future__ import annotations

import os
import uuid
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .ai_turn_models import AiDraft, AiDraftVersion
from .db import ApprovalTicket, ApprovalTicketItem, TicketRecordLink, now

DRAFT_LIFETIME = timedelta(days=14)        # an unapproved draft stops being usable after this (it is marked, never deleted)
NOT_FOUND = 'Draft not found.'


class DraftError(Exception):
    """A problem the person can understand and fix. ``status`` is the HTTP code a route answers with."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def chat_approve_enabled() -> bool:
    """Approving from chat is the owner's pending decision, so it is off unless this switch is set."""
    return os.environ.get('STUDIOOS_CHAT_APPROVE', '').strip().lower() == 'true'


# ----------------------------------------------------------------------------- who may see a draft

def _item_and_ticket(db, draft):
    item = db.get(ApprovalTicketItem, draft.ticket_item_id) if draft.ticket_item_id else None
    ticket = db.get(ApprovalTicket, item.ticket_id) if item else None
    return item, ticket


def _may_see(db, user, draft, ticket) -> bool:
    """The person who made the draft, the owner (admin), and a manager who can see that ticket (the same rule as the
    ticket screen), because a manager is often the second person who approves it."""
    if user is None or not getattr(user, 'active', True):
        return False
    if user.role == 'admin' or draft.owner_id == user.id:
        return True
    if user.role == 'manager' and ticket is not None:
        from .tickets import visible_ticket_query
        return db.scalar(visible_ticket_query(user).where(ApprovalTicket.id == ticket.id)) is not None
    return False


def get_draft(db, user, draft_id: str, *, lock: bool = False) -> AiDraft:
    """The draft, or a 404 that looks the same whether it does not exist or belongs to someone else."""
    draft = db.get(AiDraft, str(draft_id), with_for_update=lock, populate_existing=lock) if draft_id else None
    if draft is None:
        raise DraftError(404, NOT_FOUND)
    _, ticket = _item_and_ticket(db, draft)
    if not _may_see(db, user, draft, ticket):
        raise DraftError(404, NOT_FOUND)
    return draft


def _expired(draft, at=None) -> bool:
    if draft.expires_at is None:
        return False
    limit = draft.expires_at if draft.expires_at.tzinfo else draft.expires_at.replace(tzinfo=now().tzinfo)
    return limit <= (at or now())


def effective_status(db, draft) -> str:
    """The draft's status, kept honest when the ticket was finished on another screen (a reader never writes)."""
    item, ticket = _item_and_ticket(db, draft)
    if draft.status in ('open', 'approved') and ticket is not None:
        if ticket.status == 'committed' and item.status == 'approved':
            return 'committed'
        if item.status == 'rejected':
            return 'rejected'
    if draft.status == 'open' and _expired(draft):
        return 'expired'
    return draft.status


# ----------------------------------------------------------------------------- reading

def _money_aware(field: str, value) -> str:
    from .chat_ux import format_value
    return format_value(field, value)       # '_paise' fields go through money_format.inr (whole paise to rupees)


def diff_words(db, item_type: str, old: dict, new: dict) -> list[dict]:
    """What changed, one row per field: ``{field, label, before, after}``. Money is shown in rupees."""
    from .chat_ux import FIELD_LABELS, ordered_fields
    old, new = dict(old or {}), dict(new or {})
    rows = []
    for key in ordered_fields({**old, **new}):
        if key == 'data' or old.get(key) == new.get(key):
            continue
        rows.append({'field': key, 'label': FIELD_LABELS.get(key, key.replace('_', ' ').capitalize()),
                     'before': _money_aware(key, old.get(key)), 'after': _money_aware(key, new.get(key))})
    for line in _data_changes(db, item_type, old, new):
        rows.append(line)
    return rows


def _data_changes(db, item_type, old, new):
    od, nd = old.get('data') or {}, new.get('data') or {}
    if not (isinstance(od, dict) and isinstance(nd, dict)):
        return []
    return [{'field': 'data.' + k, 'label': k.replace('_', ' ').capitalize(),
             'before': '—' if od.get(k) in (None, '') else str(od.get(k)),
             'after': '—' if nd.get(k) in (None, '') else str(nd.get(k))}
            for k in dict.fromkeys([*od, *nd]) if od.get(k) != nd.get(k)]


def _version_row(db, draft, number):
    return db.scalar(select(AiDraftVersion).where(AiDraftVersion.draft_id == draft.id, AiDraftVersion.version == number))


def describe(db, user, draft) -> dict:
    """The draft as the person sees it: its current values in plain words, and whether they may still change or approve it."""
    from .chat_ux import ITEM_TITLES, FIELD_LABELS, ordered_fields
    item, ticket = _item_and_ticket(db, draft)
    after = dict(item.after_data or {}) if item else {}
    fields = [{'field': k, 'label': FIELD_LABELS.get(k, k.replace('_', ' ').capitalize()), 'value': _money_aware(k, after.get(k))}
              for k in ordered_fields(after) if k != 'data' and after.get(k) not in (None, '')]
    status = effective_status(db, draft)
    return {'draft_id': draft.id, 'version': draft.version, 'status': status, 'kind': draft.kind,
            'title': ITEM_TITLES.get(draft.kind, draft.kind.replace('_', ' ')),
            'fields': fields, 'flags': list(item.flags or []) if item else [],
            'approved_version': draft.approved_version,
            'expires_at': draft.expires_at.isoformat() if draft.expires_at else None,
            'ticket_id': ticket.id if ticket else None, 'ticket_item_id': draft.ticket_item_id,
            'can_edit': status == 'open' and (user.role == 'admin' or draft.owner_id == user.id)}


# ----------------------------------------------------------------------------- creating

def register_draft(db, user, ticket_item, turn_id: str | None = None, op_index: int = 0) -> AiDraft:
    """Wrap an existing ticket item as a draft with version 1. Asking again for the same (turn, operation), or for the same
    ticket item, returns the draft already made (a retry never makes a second one)."""
    from .tickets import review_fingerprint
    if turn_id is not None:
        again = db.scalar(select(AiDraft).where(AiDraft.turn_id == turn_id, AiDraft.op_index == op_index))
        if again is not None:
            return again
    again = db.scalar(select(AiDraft).where(AiDraft.ticket_item_id == ticket_item.id))
    if again is not None:
        return again
    ticket = db.get(ApprovalTicket, ticket_item.ticket_id)
    if ticket is None or not ticket.session_id:
        raise DraftError(409, 'This request has no conversation, so it cannot be kept as a draft.')
    if user is None or (user.role != 'admin' and ticket.submitter_id != user.id):
        raise DraftError(404, NOT_FOUND)
    after = dict(ticket_item.after_data or {})
    entity = after.get('entity_id')
    draft = AiDraft(id=str(uuid.uuid4()), turn_id=turn_id, op_index=op_index, owner_id=ticket.submitter_id,
                    session_id=ticket.session_id, ticket_item_id=ticket_item.id, kind=ticket_item.item_type,
                    entity_id=entity if type(entity) is int else None, version=1, status='open',
                    expires_at=now() + DRAFT_LIFETIME)
    db.add(draft)
    db.flush()
    db.add(AiDraftVersion(draft_id=draft.id, version=1, payload=after, fingerprint=review_fingerprint(ticket_item),
                          edited_by=user.id))
    db.flush()
    return draft


# ----------------------------------------------------------------------------- editing

def _ticket_error(error: HTTPException) -> DraftError:
    detail = error.detail if isinstance(error.detail, str) else 'That could not be done.'
    return DraftError(error.status_code, detail)


def _must_be_open(db, draft):
    status = effective_status(db, draft)
    if status != 'open':
        words = {'approved': 'already approved', 'committed': 'already saved', 'rejected': 'rejected',
                 'expired': 'expired'}.get(status, status)
        raise DraftError(409, f'This draft is {words}, so it can no longer be changed. Ask for a new one.')


def edit_draft(db, user, draft_id: str, changes: dict, expected_version: int | None = None, note: str = '') -> dict:
    """Change some values of an open draft. Only the person who made it, or the owner (admin).

    Makes a new version and returns ``{version, changes: [{field, label, before, after}]}``. The values are changed through
    the ticket's own edit step, so the ticket checks (allowed fields, project access, validation) apply, and the item goes back
    to "waiting for approval" with an "edited" mark, exactly as an edit on the ticket screen does."""
    for attempt in range(3):
        try:
            return _edit_draft_once(db, user, draft_id, changes, expected_version, note)
        except IntegrityError as error:
            db.rollback()
            detail = str(error.orig).lower()
            version_collision = 'ux_ai_draft_version' in detail or (
                'unique constraint failed' in detail and 'ai_draft_versions.draft_id' in detail
                and 'ai_draft_versions.version' in detail
            )
            if not version_collision or attempt == 2:
                raise DraftError(409, 'The draft changed. Refresh it before editing again.') from error
    raise AssertionError('Draft edit retry loop exited unexpectedly.')


def _edit_draft_once(db, user, draft_id, changes, expected_version, note):
    """Each attempt repeats the access, version and fingerprint checks under the ticket lock."""
    from . import main as app_main
    app_main._lock_ticket_changes(db)
    draft = get_draft(db, user, draft_id, lock=True)
    if user.role != 'admin' and draft.owner_id != user.id:
        raise DraftError(403, 'Only the person who made this draft can change it.')
    _must_be_open(db, draft)
    if expected_version is not None and expected_version != draft.version:
        raise DraftError(409, f'This draft is now version {draft.version}, not {expected_version}. Look at the latest and try again.')
    if not isinstance(changes, dict) or not changes:
        raise DraftError(422, 'Say what to change.')
    item, _ = _item_and_ticket(db, draft)
    if item is None:
        raise DraftError(409, 'This draft is no longer linked to a request.')
    from .tickets import review_fingerprint
    item = db.get(ApprovalTicketItem, item.id, with_for_update=True, populate_existing=True)
    current = _version_row(db, draft, draft.version)
    if not item or not current or current.fingerprint != review_fingerprint(item):
        raise DraftError(409, 'The ticket changed elsewhere. Open the ticket to review the current values.')
    old = dict(item.after_data or {})
    new = {**old, **changes}
    if new == old:
        return {'draft_id': draft.id, 'version': draft.version, 'changes': []}
    try:
        app_main._apply_ticket_edit(item.id, app_main.TicketEditIn(after=new, note=(note or '')[:1000]), user, db)
        db.flush()
        fingerprint = review_fingerprint(item)
        if fingerprint != current.fingerprint:
            draft.version += 1
            draft.updated_at = now()
            db.add(AiDraftVersion(draft_id=draft.id, version=draft.version, payload=dict(item.after_data or {}),
                                  fingerprint=fingerprint, edited_by=user.id))
        db.commit()
    except HTTPException as error:
        db.rollback()
        raise _ticket_error(error) from None
    after = dict(item.after_data or {})
    return {'draft_id': draft.id, 'version': draft.version, 'changes': diff_words(db, draft.kind, old, after)}


def record_current_version(db, draft_id: str, user_id: int | None) -> AiDraft:
    """Make the draft's numbered versions match the ticket item as it is now. Safe to call again and from two requests at once.

    The ticket's edit step commits (and so frees the draft's lock) before the version is written, so this takes the draft's
    row lock again first. Then:
    * the newest stored version already shows the item's values: nothing to add (a double tap, or another request, got there);
    * the newest stored version's row is missing: it is written from the item as it is now (a repair);
    * otherwise the number goes up by one and that row is written.
    If the database still reports a clash on the version row (two writers raced), the work is re-read and tried again."""
    from .tickets import review_fingerprint
    last_error = None
    for _ in range(3):
        draft = db.get(AiDraft, draft_id, with_for_update=True, populate_existing=True)
        item = db.get(ApprovalTicketItem, draft.ticket_item_id, populate_existing=True)
        fingerprint = review_fingerprint(item)
        newest = db.scalar(select(AiDraftVersion).where(AiDraftVersion.draft_id == draft.id)
                           .order_by(AiDraftVersion.version.desc()).limit(1))
        try:
            if newest is None or newest.version < draft.version:
                # the row for the draft's own number is missing: write it from the item as it is now (a repair)
                db.add(AiDraftVersion(draft_id=draft.id, version=draft.version, payload=dict(item.after_data or {}),
                                      fingerprint=fingerprint, edited_by=user_id))
            elif newest.fingerprint != fingerprint:
                draft.version = newest.version + 1      # after the highest stored number, so the numbers never repeat
                db.add(AiDraftVersion(draft_id=draft.id, version=draft.version, payload=dict(item.after_data or {}),
                                      fingerprint=fingerprint, edited_by=user_id))
            elif newest.version != draft.version:
                draft.version = newest.version          # a row got ahead of the counter: the counter catches up
            else:
                db.rollback()           # nothing to add: free the lock
                return db.get(AiDraft, draft_id, populate_existing=True)
            draft.updated_at = now()
            db.commit()
            return draft
        except IntegrityError as error:
            db.rollback()
            last_error = error
    raise DraftError(409, 'This draft was being changed at the same moment. Open it again and check the latest details.') from last_error


# ----------------------------------------------------------------------------- approving

def approve_version(db, user, draft_id: str, version: int, note: str = '') -> dict:
    """Approve exactly the version the person reviewed.

    Refused (409) when ``version`` is not the current one, or when the ticket item has changed since that version was written
    (the review fingerprint no longer matches). Then the ticket's own approval step runs, with that fingerprint, so it applies
    its role, project, second-person, duplicate and monthly-limit checks. If the request has nothing else waiting, the
    ticket's own save step runs too and the posting result is kept for ``draft_receipt``."""
    from .tickets import review_fingerprint
    draft = get_draft(db, user, draft_id, lock=True)
    status = effective_status(db, draft)
    if status == 'committed' and type(version) is int and draft.approved_version == version:
        # Approving the same version a second time (a double tap, or a retry after a dropped answer): nothing runs again,
        # the person is shown what was saved.
        receipt = draft_receipt(db, user, draft.id)
        db.rollback()                   # free the lock
        return {'draft_id': draft.id, 'status': 'committed', 'approved_version': draft.approved_version, 'saved': True,
                'message': receipt['text'], 'already_done': True}
    if status != 'open':
        words = {'approved': 'already approved', 'committed': 'already saved', 'rejected': 'rejected',
                 'expired': 'expired'}.get(status, status)
        raise DraftError(409, f'This draft is {words}.')
    if type(version) is not int or version != draft.version:
        raise DraftError(409, f'You reviewed version {version}, but the draft is now version {draft.version}. '
                              'Open it again, check the latest details, then approve.')
    item, ticket = _item_and_ticket(db, draft)
    row = _version_row(db, draft, draft.version)
    if item is not None and (row is None or row.fingerprint != review_fingerprint(item)):
        # The ticket item moved past the last stored version (an edit whose version row was never written, or a change made
        # on another screen). Record it once, under this lock, as the newest version, and make the person look at it first.
        record_current_version(db, draft.id, user.id)
        raise DraftError(409, 'This draft was changed somewhere else after you looked at it. It is now saved as a new version: '
                              'open it again and check the latest details, then approve.')
    if item is None or row is None:
        raise DraftError(409, 'This draft was changed somewhere else after you looked at it. '
                              'Open it again and check the latest details before approving.')
    from . import main as app_main
    try:
        app_main.approve_ticket_item(item.id, app_main.TicketDecisionIn(note=(note or '')[:1000],
                                                                        review_fingerprint=row.fingerprint), user, db)
    except HTTPException as error:
        db.rollback()
        raise _ticket_error(error) from None
    draft = db.get(AiDraft, draft.id, populate_existing=True)
    draft.approved_version = draft.version
    draft.status = 'approved'
    draft.updated_at = now()
    db.commit()
    result = {'draft_id': draft.id, 'status': 'approved', 'approved_version': draft.approved_version, 'saved': False}
    siblings = db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == item.ticket_id)).all()
    if all(i.status in ('approved', 'rejected') for i in siblings):
        try:
            saved = app_main.commit_ticket(item.ticket_id, user, db)
        except HTTPException as error:
            db.rollback()
            result['message'] = ('Approved, but not saved yet: ' + (error.detail if isinstance(error.detail, str) else 'a check failed')
                                 + ' Nothing was posted.')
            return result
        draft = db.get(AiDraft, draft.id, populate_existing=True)
        draft.status = 'committed'
        draft.result = {'ticket_id': item.ticket_id,
                        'records': [r for r in saved.get('committed_records', []) if r.get('item_id') == item.id],
                        'committed_at': now().isoformat()}
        draft.updated_at = now()
        db.commit()
        result.update(status='committed', saved=True)
    else:
        result['message'] = 'Approved. It will be saved when the other items in the same request are decided.'
    return result


# ----------------------------------------------------------------------------- the receipt

def draft_receipt(db, user, draft_id: str) -> dict:
    """What was saved, in plain words. Built from the stored result, or from the ticket's own record links when the ticket
    was saved on another screen. Nothing is written."""
    from .chat_ux import ITEM_TITLES
    from .money_format import inr
    draft = get_draft(db, user, draft_id)
    item, ticket = _item_and_ticket(db, draft)
    status = effective_status(db, draft)
    title = ITEM_TITLES.get(draft.kind, draft.kind.replace('_', ' ')).lower()
    if status != 'committed':
        say = {'open': 'Nothing has been saved. This draft is still waiting for approval.',
               'approved': 'Approved, but nothing has been saved yet.',
               'rejected': 'This draft was rejected. Nothing was saved.',
               'expired': 'This draft expired. Nothing was saved.'}.get(status, 'Nothing has been saved.')
        return {'draft_id': draft.id, 'status': status, 'saved': False, 'text': say, 'records': []}
    records = list((draft.result or {}).get('records') or [])
    if not records and item is not None:
        records = [{'type': link.entity_type, 'id': link.entity_id, 'item_id': item.id}
                   for link in db.scalars(select(TicketRecordLink).where(TicketRecordLink.item_id == item.id))]
    amount = (item.after_data or {}).get('amount_paise') if item else None
    text = f'Saved: {title}'
    if type(amount) is int:
        text += f' for {inr(amount)}'
    if records:
        text += ' (' + ', '.join(f"{str(r.get('type', 'record')).replace('_', ' ')} #{r.get('id')}" for r in records) + ')'
    text += f". Version {draft.approved_version or draft.version} was the one approved."
    return {'draft_id': draft.id, 'status': 'committed', 'saved': True, 'text': text, 'records': records,
            'ticket_id': ticket.id if ticket else None}


# ----------------------------------------------------------------------------- expiry

def expire_old_drafts(db, at=None) -> int:
    """Mark open drafts past their expiry as 'expired'. Never deletes. Returns how many were marked."""
    moment = at or now()
    # Row by row through the ORM (not one bulk UPDATE), so it also works for a session that carries the AI write guard.
    rows = db.scalars(select(AiDraft).where(AiDraft.status == 'open', AiDraft.expires_at.is_not(None),
                                            AiDraft.expires_at <= moment)).all()
    for draft in rows:
        draft.status = 'expired'
        draft.updated_at = moment
    db.commit()
    return len(rows)
