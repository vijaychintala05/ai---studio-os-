"""Send a message to everyone at once (Settings, Message everyone), and what each person sees of it. Sending, the read list,
reminding and recalling are the Admin's alone; everyone else sees only messages sent to them."""
from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import announcements as A
from .announcement_models import Announcement
from .db import Project, ProjectMember, SessionLocal, User
from .deps import get_db
from .roles import ADMIN_ONLY, ALL_ROLES
from .security import current_user, permit

router = APIRouter(prefix='/api/announcements', tags=['Announcements'])


class MessageIn(BaseModel):
    request_key: str = Field(min_length=12, max_length=100)
    title: str = Field(max_length=200)
    body: str = Field(max_length=2000)
    urgency: str = 'normal'
    audience: dict[str, Any]
    needs_ack: bool = False
    pin_until: dt.date | None = None
    send_at: dt.datetime | None = None


def _push():
    """Phones are alerted after the reply, so sending to many people does not keep the page waiting."""
    from . import web_push
    with SessionLocal() as db:
        web_push.deliver_due(db)


def _row(db, announcement_id):
    row = db.get(Announcement, announcement_id)
    if row is None:
        raise HTTPException(404, 'Message not found')
    return row


@router.get('/mine')
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {'messages': A.on_home(db, user)}


@router.post('/{announcement_id}/got-it')
def got_it(announcement_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not A.got_it(db, user, db.get(Announcement, announcement_id)):
        raise HTTPException(404, 'Message not found')
    db.commit()
    return {'got_it': True}


@router.get('')
def sent(user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    """What was sent and who has read it, and the lists the form picks from (with who has phone alerts on)."""
    from . import web_push
    teams = {}
    for project_id, user_id in db.execute(select(ProjectMember.project_id, ProjectMember.user_id)):
        teams.setdefault(project_id, []).append(user_id)
    people = db.scalars(select(User).where(User.active.is_(True)).order_by(User.display_name, User.username)).all()
    return {'messages': A.sent_list(db), 'roles': list(ALL_ROLES), 'normal_per_day': A.NORMAL_PER_DAY,
            'people': [{'id': u.id, 'name': u.display_name or u.username, 'role': u.role, 'phone': web_push.ready_for(db, u.id),
                        **web_push.health(db, u.id)} for u in people],
            'alerts_set_up': web_push.configured(),
            'projects': [{'id': p.id, 'name': p.name, 'user_ids': teams[p.id]} for p in db.scalars(
                select(Project).where(Project.deleted_at.is_(None), Project.id.in_(list(teams) or [-1])).order_by(Project.name))]}


@router.post('')
def send(v: MessageIn, background: BackgroundTasks, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    try:
        row = A.create(db, user, **v.model_dump())
    except A.TooMany as e:
        raise HTTPException(429, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    if row.sent_at is not None:
        background.add_task(_push)
    return {'id': row.id, 'state': 'sent' if row.sent_at else 'planned', 'people': len(A.audience_ids(db, row.audience, row.created_by_id))}


@router.post('/{announcement_id}/remind')
def remind(announcement_id: int, background: BackgroundTasks, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    try:
        count = A.remind(db, _row(db, announcement_id), user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    db.commit()
    background.add_task(_push)
    return {'people': count}


@router.post('/{announcement_id}/recall')
def recall(announcement_id: int, user: User = Depends(permit(*ADMIN_ONLY)), db: Session = Depends(get_db)):
    A.recall(db, _row(db, announcement_id), user)
    db.commit()
    return {'state': 'recalled'}
