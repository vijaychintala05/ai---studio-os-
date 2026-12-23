"""Checking in and approving check-ins. A person sees only their own; managers see who is in; the Admin decides, sees the selfies
and sets the office. A selfie is shown only to the Admin and the person in it."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import attendance as A
from .attendance_models import CheckIn, CheckInEvidence
from .db import User
from .deps import get_db
from .roles import ADMIN_ONLY, PEOPLE_INSIGHT_ROLES, STAFF_WRITE_ROLES
from .security import permit
from .time_rules import studio_today

router = APIRouter(prefix='/api/attendance', tags=['Attendance'])


class CheckInBody(BaseModel):
    request_key: str = Field(min_length=12, max_length=100)
    tapped_at: dt.datetime
    latitude: float = Field(allow_inf_nan=False)
    longitude: float = Field(allow_inf_nan=False)
    accuracy_m: float = Field(allow_inf_nan=False)
    photo: str | None = Field(default=None, max_length=600_000)


class DecideBody(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)
    approve: bool
    reason: str = Field(default='', max_length=300)


class OfficeBody(BaseModel):
    on: bool = True
    latitude: float | None = Field(default=None, allow_inf_nan=False)
    longitude: float | None = Field(default=None, allow_inf_nan=False)
    radius_m: int = A.DEFAULTS['radius_m']
    start: str = A.DEFAULTS['start']
    late_after: int = A.DEFAULTS['late_after']


@router.get('/today')
def today(user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    return A.mine(db, user)


@router.post('/check-in')
def check_in(v: CheckInBody, user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    try:
        A.check_in(db, user, **v.model_dump())
        db.commit()
    except (A.NotReady, A.AlreadyIn) as e:
        raise HTTPException(409, str(e)) from None
    except A.SelfieNeeded as e:
        raise HTTPException(422, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except IntegrityError:           # two taps at the same moment: the first one counts
        db.rollback()
        raise HTTPException(409, 'You already checked in') from None
    return A.mine(db, user)


@router.get('/board')
def board(day: dt.date | None = None, user: User = Depends(permit(*PEOPLE_INSIGHT_ROLES)), db: Session = Depends(get_db)):
    """Who is in on a day. The Admin also gets the check-ins waiting for a decision, from any day."""
    day = day or studio_today()
    return {'day': day.isoformat(), 'people': A.board(db, day), 'waiting': A.waiting(db) if user.role in ADMIN_ONLY else []}


@router.post('/decide')
def decide(v: DecideBody, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    try:
        count = A.decide(db, user, v.ids, v.approve, v.reason)
        db.commit()
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return {'decided': count}


@router.put('/office')
def set_office(v: OfficeBody, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    try:
        A.set_office(db, user, v.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return A.mine(db, user)


@router.get('/checkins/{checkin_id}/photo')
def photo(checkin_id: int, user: User = Depends(permit(*STAFF_WRITE_ROLES)), db: Session = Depends(get_db)):
    row, kept = db.get(CheckIn, checkin_id), db.get(CheckInEvidence, checkin_id)
    if row is None or kept is None or kept.photo is None or (row.user_id != user.id and user.role not in ADMIN_ONLY):
        raise HTTPException(404, 'Photo not found')
    return Response(kept.photo, media_type=kept.media_type, headers={
        'X-Content-Type-Options': 'nosniff', 'Content-Security-Policy': "default-src 'none'; sandbox", 'Cache-Control': 'private, no-store'})
