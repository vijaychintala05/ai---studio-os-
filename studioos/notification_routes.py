"""v0.31 notification core APIs (R1): your in-app notices, mark one read, and your quiet hours.

Each person sees only their own notices. Sending is not exposed yet; the announcement dialogue (R2b) and the
daily reminders (R6) will call notifications.send() themselves, with the owner or admin rules applied there.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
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


@router.post('/read-all')
def read_all(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everything waiting under this person's own bell is read."""
    out = notifications.mark_all_read(db, user)
    db.commit()
    return out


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


# ---- Phone alerts (web push). The phone sends only its push address; no message text ever goes through the push service.

class Subscription(BaseModel):
    endpoint: str = Field(min_length=10, max_length=600)


@router.get('/push/status')
def push_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import web_push
    return {'configured': web_push.configured(), 'public_key': web_push.public_key(),
            'subscribed': web_push.has_subscription(db, user.id)}


@router.post('/push/subscribe')
def push_subscribe(v: Subscription, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import web_push
    if not web_push.configured():
        raise HTTPException(409, 'Phone alerts are not set up on this server yet. Whoever installed it adds the alert key (Phone alerts, in the installation guide).')
    try:
        out = web_push.subscribe(db, user.id, v.endpoint)
    except ValueError as ex:
        raise HTTPException(400, str(ex)) from None
    db.commit()
    return out


@router.post('/push/unsubscribe')
def push_unsubscribe(v: Subscription, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import web_push
    out = web_push.unsubscribe(db, user.id, v.endpoint)
    db.commit()
    return out


@router.post('/push/test')
def push_test(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Send yourself a test alert so you can see it reaches the phone."""
    from . import web_push
    if not web_push.ready_for(db, user.id):
        raise HTTPException(409, 'Turn on phone alerts on this phone first.')
    notifications.send(db, [user.id], kind='test', urgency='urgent', title='Test alert from StudioOS',
                       body='Phone alerts are working.', link='', created_by_id=user.id)
    db.commit()
    return {'sent': web_push.deliver_due(db)}


# ---- Email notices. Each person chooses which of their own notices also come by email. The mail server is set up by the owner
# in the server's settings (STUDIOOS_SMTP_*); nothing about it is typed into the app.

class EmailChoice(BaseModel):
    mode: str = Field(min_length=2, max_length=20)


@router.get('/email')
def email_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import email_notices
    return email_notices.status_for(db, user)


@router.put('/email')
def email_choose(v: EmailChoice, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import email_notices
    try:
        out = email_notices.set_mode(db, user, v.mode)
    except ValueError as ex:
        raise HTTPException(400, str(ex)) from None
    db.commit()
    return out


@router.post('/email/test')
def email_test(user: User = Depends(current_user)):
    """Send yourself a test email at the address on your StudioOS account."""
    from . import email_notices
    try:
        email_notices.send_test(user)
    except LookupError as ex:
        raise HTTPException(409, str(ex)) from None
    except ValueError as ex:
        raise HTTPException(400, str(ex)) from None
    except Exception:
        raise HTTPException(502, 'The mail server did not accept the email. Ask the owner to check the mail settings.') from None
    return {'sent': True}
