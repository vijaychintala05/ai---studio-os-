"""Calendar link APIs: see, make or switch off your private calendar link, and the link itself (read by Google Calendar).

The link (/cal/<secret>.ics) is read by Google's servers, which cannot sign in, so it sits outside /api/ and is checked by its
secret instead. Everything else here needs a signed-in person and acts only on that person's own link.
"""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from . import calendar_feed, email_notices
from .db import User, now
from .deps import get_db
from .security import current_user

router = APIRouter(tags=['Calendar'])
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _base_url(request: Request) -> str:
    """The address people (and Google) use to reach StudioOS: STUDIOOS_APP_URL when set, otherwise this request's address."""
    return email_notices.app_url() or str(request.base_url).rstrip('/')


@router.get('/api/notifications/calendar')
def calendar_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return calendar_feed.status_for(db, user)


@router.post('/api/notifications/calendar/link')
def calendar_new_link(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Make a new link (any old link stops working). The link is shown once; it cannot be read back later."""
    out = calendar_feed.make_link(db, user, _base_url(request))
    db.commit()
    return out


@router.delete('/api/notifications/calendar')
def calendar_off(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = calendar_feed.switch_off(db, user)
    db.commit()
    return out


@router.get(calendar_feed.PATH + '{token}.ics', include_in_schema=False)
def calendar_ics(token: str, db: Session = Depends(get_db)):
    user = calendar_feed.user_for_token(db, token)
    if user is None:
        return PlainTextResponse('Not found', status_code=404, headers={'Cache-Control': 'no-store'})
    # the link back uses only the checked STUDIOOS_APP_URL, never this request's own address
    from .time_rules import studio_zone
    text = calendar_feed.feed_text(db, user, now().astimezone(studio_zone()).date(), base_url=email_notices.app_url())
    db.commit()   # remembers when the link was last read
    return Response(content=text, media_type='text/calendar; charset=utf-8',
                    headers={'Cache-Control': 'no-store', 'Content-Disposition': 'inline; filename="studioos-tasks.ics"'})
