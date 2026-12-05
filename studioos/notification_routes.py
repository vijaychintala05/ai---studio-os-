"""v0.31 notification core APIs (R1): your in-app notices, mark one read, and your quiet hours.

Each person sees only their own notices. Sending is not exposed yet; the announcement dialogue (R2b) and the
daily reminders (R6) will call notifications.send() themselves, with the owner or admin rules applied there.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import notifications
from .db import User
from .deps import get_db
from .security import current_user

router = APIRouter(prefix='/api/notifications', tags=['Notifications'])


@router.get('/mine')
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return notifications.inbox(db, user)


@router.post('/{event_id}/read')
def read(event_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = notifications.mark_read(db, user, event_id)
    db.commit()
    return out


class QuietHours(BaseModel):
    quiet_start: int = Field(ge=0, le=23)
    quiet_end: int = Field(ge=0, le=23)


@router.get('/quiet-hours')
def get_quiet(user: User = Depends(current_user), db: Session = Depends(get_db)):
    start, end = notifications.quiet_hours_for(db, user.id)
    return {'quiet_start': start, 'quiet_end': end}


@router.put('/quiet-hours')
def put_quiet(v: QuietHours, user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = notifications.set_quiet_hours(db, user, v.quiet_start, v.quiet_end)
    db.commit()
    return out
