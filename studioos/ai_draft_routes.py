"""AI Chat V2 draft routes: look at a draft, change it, approve a named version, read what was saved.

Everything answers 404 until ``STUDIOOS_CHAT_V2=true``. Approving from chat also needs ``STUDIOOS_CHAT_APPROVE=true``
(the owner has not yet decided whether chat may approve; see CHAT_V2_PLAN.md section 7). Another person's draft looks
like it does not exist. See ``ai_drafts_store`` for the rules."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy.orm import Session

from . import ai_drafts_store as store, ai_turns
from .db import User
from .deps import get_db as _db
from .security import current_user

router = APIRouter(tags=['AI chat drafts'])


def _on() -> None:
    if not ai_turns.enabled():
        raise HTTPException(404, 'Not found.')


def _wrap(call):
    try:
        return call()
    except store.DraftError as error:
        raise HTTPException(error.status, error.message) from None


class EditIn(BaseModel):
    changes: dict = Field(..., min_length=1)
    expected_version: StrictInt | None = None
    note: str = Field(default='', max_length=1000)


class ApproveIn(BaseModel):
    version: int
    note: str = Field(default='', max_length=1000)


@router.get('/api/ai/drafts/{draft_id}')
def read_draft(draft_id: str, user: User = Depends(current_user), db: Session = Depends(_db)):
    _on()
    return _wrap(lambda: store.describe(db, user, store.get_draft(db, user, draft_id)))


@router.post('/api/ai/drafts/{draft_id}/edit')
def edit_draft(draft_id: str, v: EditIn, user: User = Depends(current_user), db: Session = Depends(_db)):
    _on()
    if v.expected_version is None or v.expected_version < 1:
        raise HTTPException(422, 'Reload the draft and send its current version before editing.')
    return _wrap(lambda: store.edit_draft(db, user, draft_id, v.changes, v.expected_version, v.note))


@router.post('/api/ai/drafts/{draft_id}/approve')
def approve_draft(draft_id: str, v: ApproveIn, user: User = Depends(current_user), db: Session = Depends(_db)):
    _on()
    if not store.chat_approve_enabled():
        raise HTTPException(404, 'Not found.')
    return _wrap(lambda: store.approve_version(db, user, draft_id, v.version, v.note))


@router.get('/api/ai/drafts/{draft_id}/receipt')
def read_receipt(draft_id: str, user: User = Depends(current_user), db: Session = Depends(_db)):
    _on()
    return _wrap(lambda: store.draft_receipt(db, user, draft_id))
