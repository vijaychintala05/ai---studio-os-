"""Connect and disconnect a person's own Todoist. See todoist_sync.py for the rules."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import secret_box, todoist_sync
from .db import User
from .deps import get_db
from .security import current_user

router = APIRouter(tags=['Todoist'])


class Token(BaseModel):
    token: str = Field(max_length=200)


@router.get('/api/todoist/connection')
def connection(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return todoist_sync.status_for(db, user)


@router.put('/api/todoist/connection')
def connect(body: Token, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        todoist_sync.connect(db, db.get(User, user.id), body.token)
    except (ValueError, secret_box.KeyProblem) as e:
        raise HTTPException(400, str(e)) from None
    db.commit()
    return todoist_sync.status_for(db, user)


@router.delete('/api/todoist/connection')
def disconnect(user: User = Depends(current_user), db: Session = Depends(get_db)):
    todoist_sync.disconnect(db, db.get(User, user.id))
    db.commit()
    return todoist_sync.status_for(db, user)
