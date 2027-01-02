"""Checking in from a phone: where the office is, who works today and from when, the check-in, the Admin's decision, today's
board, the reminders, and deleting old places and selfies. Owner decisions of 4 Dec 2026:

- Everyone checks in on their own phone, and the Admin approves each one. Until then it waits; nothing approves itself.
- Inside 100 m of the one office the place is enough. Anywhere else a selfie is needed too.
- The day starts at 10:00 and a check-in after 10:30 is late, unless the person has their own working days (People, Job).
- Exact places and selfies are deleted 50 days after the check-in.
Attendance is off until the Admin saves where the office is. The place is read only at the tap, never in between.
"""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import json
import math

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import people_core
from .attendance_models import CheckIn, CheckInDecision, CheckInEvidence
from .db import Config, User, add_audit, now
from .roles import ADMIN_ONLY, PEOPLE_INSIGHT_ROLES, STAFF_WRITE_ROLES
from .time_rules import studio_today, studio_zone, week_off

OFFICE_KEY = 'attendance_office'
DEFAULTS = {'radius_m': 100, 'start': '10:00', 'late_after': 30}
KEEP_DAYS = 50
OLDEST_HOURS = 48              # a check-in saved with no signal may arrive this late
SENT_LATER_MINUTES = 10        # after this the approver is told the time comes from the phone
WORST_ACCURACY_M = 200         # a vaguer place than this cannot show that someone is in the office
PHOTO_BYTES = 400_000
REMIND_WITHIN = 3 * 60         # minutes: a server that was off does not send the morning reminder in the evening
APPROVAL_HOURS = (11, 17)


class NotReady(ValueError):
    pass


class SelfieNeeded(ValueError):
    pass


class AlreadyIn(ValueError):
    pass


def _aware(value):
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def _local(value):
    return _aware(value).astimezone(studio_zone())


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:5])


def _clock(minutes: int) -> str:
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


# ---------------------------------------------------------------- the office

def office(db: Session) -> dict | None:
    """Where the office is and when the day starts, or None while attendance is off."""
    row = db.get(Config, OFFICE_KEY)
    if row is None or not row.value:
        return None
    return {**DEFAULTS, **json.loads(row.value)}


def set_office(db: Session, actor: User, v: dict) -> dict | None:
    """Save the office and the firm's start time. on=False switches attendance off. The caller commits."""
    row = db.get(Config, OFFICE_KEY)
    if not v.get('on', True):
        if row is not None:
            row.value = ''
        add_audit(db, 'attendance_office', 'setting', 0, 'Phone check-in switched off', actor=actor.username)
        return None
    old = office(db) or {}
    lat, lon = v.get('latitude'), v.get('longitude')
    if lat is None or lon is None:
        lat, lon = old.get('latitude'), old.get('longitude')
    if lat is None or lon is None:
        raise ValueError('Say where the office is first: stand in it and use this phone or laptop, or paste it from a map')
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError('That place is not on the map')
    if not 50 <= v['radius_m'] <= 500:
        raise ValueError('The office area is from 50 to 500 metres')
    if not 0 <= v['late_after'] <= 240:
        raise ValueError('Late starts from 0 to 240 minutes after the start')
    start = people_core.clock_time(v['start'], 'The start time')
    if _minutes(start) + v['late_after'] >= 24 * 60:
        raise ValueError('The late time must be on the same day')
    value = {'latitude': lat, 'longitude': lon, 'radius_m': v['radius_m'], 'start': start, 'late_after': v['late_after']}
    if row is None:
        row = Config(key=OFFICE_KEY)
        db.add(row)
    row.value = json.dumps(value)
    add_audit(db, 'attendance_office', 'setting', 0, f'Office area {v["radius_m"]} m, start {start}, late after {v["late_after"]} minutes', actor=actor.username)
    db.flush()
    return value


def distance_m(lat1, lon1, lat2, lon2) -> int:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return round(2 * 6371000 * math.asin(min(1, math.sqrt(h))))


# ---------------------------------------------------------------- who works when

def hours_for(db: Session, user: User, day: dt.date, place: dict, job: dict | None = None) -> dict | None:
    """{'start', 'late_by'} when this person is expected that day; None on a day off, a holiday or leave."""
    from .people_leave import first_half_off
    from .people_rules import current_job, holidays_for
    from .time_rules import leave_dates
    iso = day.isoformat()
    job = job or current_job(db, user, iso)
    start, late_after = place['start'], place['late_after']
    if job['work_week']:
        week = people_core.work_week(job['work_week'])
        if day.weekday() not in week['days']:
            return None
        start, late_after = week['days'][day.weekday()][0], week['late_after']
    elif day.weekday() in week_off(db):
        return None
    if any(not h.half_day for h in holidays_for(db, iso, iso, job['work_state'])) or iso in leave_dates(db, user.id):
        return None
    if first_half_off(db, user.id, day):
        return None
    return {'start': start, 'late_by': _clock(min(24 * 60 - 1, _minutes(start) + late_after))}


def people(db: Session) -> list[User]:
    """Everyone who checks in: active staff who have not left. A viewer login is not staff."""
    from .people_rules import profiles
    left = {uid for uid, p in profiles(db).items() if p['status'] == 'exited'}
    return [u for u in db.scalars(select(User).where(User.active.is_(True), User.role.in_(STAFF_WRITE_ROLES))
                                  .order_by(User.display_name, User.username)) if u.id not in left]


# ---------------------------------------------------------------- checking in

def day_rows(db: Session, first: str, last: str, user_id: int | None = None) -> dict:
    """{(person, day): (latest check-in, its decision or None)}"""
    q = select(CheckIn, CheckInDecision).outerjoin(CheckInDecision, CheckInDecision.checkin_id == CheckIn.id).where(
        CheckIn.work_date >= first, CheckIn.work_date <= last).order_by(CheckIn.attempt)
    if user_id is not None:
        q = q.where(CheckIn.user_id == user_id)
    return {(c.user_id, c.work_date): (c, d) for c, d in db.execute(q)}


def state_of(decision: CheckInDecision | None) -> str:
    return 'waiting' if decision is None else 'approved' if decision.approved else 'refused'


def _photo(raw: str | None) -> tuple[bytes | None, str]:
    from .intake_core import IntakeError, check_file
    from .snag_photos import IMAGE_TYPES
    if not raw:
        return None, ''
    try:
        data = base64.b64decode(raw, validate=True)
        info = check_file(data, 'selfie.jpg')
    except (binascii.Error, ValueError, IntakeError):
        raise ValueError('The selfie could not be read. Take it again') from None
    if info['media_type'] not in IMAGE_TYPES:
        raise ValueError('The selfie must be a photo')
    if len(data) > PHOTO_BYTES:
        raise ValueError('The selfie is too large. Take it again in StudioOS')
    return data, info['media_type']


def check_in(db: Session, user: User, *, request_key: str, tapped_at: dt.datetime, latitude: float, longitude: float,
             accuracy_m: float, photo: str | None = None) -> CheckIn:
    """Save one check-in. The server decides whether it is in the office and whether it is late. The caller commits."""
    done = db.scalar(select(CheckIn).where(CheckIn.request_key == request_key))
    if done is not None:
        if done.user_id != user.id:
            raise ValueError('Reload the page and try again')
        return done
    place = office(db)
    if place is None:
        raise NotReady('Check-in is not set up yet. Ask the owner to save the office under People, Attendance')
    when = now()
    tapped = min(_aware(tapped_at), when)
    if when - tapped > dt.timedelta(hours=OLDEST_HOURS):
        raise ValueError(f'This check-in is more than {OLDEST_HOURS} hours old. Ask for an attendance fix under Leave instead')
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180) or accuracy_m < 0:
        raise ValueError('The phone did not give a usable place. Try again')
    local = tapped.astimezone(studio_zone())
    day = local.date()
    before, decision = day_rows(db, day.isoformat(), day.isoformat(), user.id).get((user.id, day.isoformat()), (None, None))
    if before is not None and state_of(decision) != 'refused':
        raise AlreadyIn(f'You already checked in at {_local(before.tapped_at):%H:%M}')
    away = distance_m(latitude, longitude, place['latitude'], place['longitude'])
    inside = away <= place['radius_m'] and accuracy_m <= WORST_ACCURACY_M
    data, media_type = _photo(photo)
    if not inside and data is None:
        raise SelfieNeeded('You are not at the office, so a selfie is needed to check in')
    hours = hours_for(db, user, day, place)
    row = CheckIn(user_id=user.id, work_date=day.isoformat(), attempt=before.attempt + 1 if before else 1, request_key=request_key,
                  tapped_at=tapped, received_at=when, in_office=inside, day_off=hours is None,
                  late=hours is not None and f'{local:%H:%M}' > hours['late_by'])
    db.add(row)
    db.flush()
    db.add(CheckInEvidence(checkin_id=row.id, latitude=latitude, longitude=longitude, accuracy_m=round(min(accuracy_m, 10**6)),
                           distance_m=away, photo=None if inside else data, media_type='' if inside else media_type))
    db.flush()
    return row


def decide(db: Session, actor: User, ids: list[int], approve: bool, reason: str = '') -> int:
    """Approve or refuse check-ins that are still waiting; ones already decided are left alone. The caller commits."""
    from . import notifications
    reason = reason.strip()
    if not approve and len(reason) < 3:
        raise ValueError('Say why, so the person knows what to do')
    count = 0
    for row in db.scalars(select(CheckIn).where(CheckIn.id.in_(ids)).order_by(CheckIn.id).with_for_update()):
        if db.get(CheckInDecision, row.id) is not None:
            continue
        db.add(CheckInDecision(checkin_id=row.id, approved=approve, reason='' if approve else reason, decided_by=actor.id))
        add_audit(db, 'checkin_approved' if approve else 'checkin_refused', 'people_checkin', row.id, f'{row.work_date}' + ('' if approve else f': {reason}'), actor=actor.username)
        if not approve:
            notifications.send(db, [row.user_id], kind=f'checkin_no:{row.id}', urgency='needs_action', title='Your check-in was not accepted',
                               body=f'{row.work_date}: {reason}', link='/#/attendance', created_by_id=actor.id)
        count += 1
    db.flush()
    return count


# ---------------------------------------------------------------- what the screens show

def one(row: CheckIn, decision: CheckInDecision | None) -> dict:
    return {'id': row.id, 'day': row.work_date, 'at': f'{_local(row.tapped_at):%H:%M}', 'in_office': row.in_office, 'late': row.late,
            'day_off': row.day_off, 'state': state_of(decision), 'reason': decision.reason if decision else '',
            'sent_later': _aware(row.received_at) - _aware(row.tapped_at) > dt.timedelta(minutes=SENT_LATER_MINUTES)}


def mine(db: Session, user: User) -> dict:
    today, place = studio_today(), office(db)
    found = day_rows(db, today.isoformat(), today.isoformat(), user.id).get((user.id, today.isoformat()))
    out = {'on': place is not None, 'today': today.isoformat(), 'me': one(*found) if found else None, 'keep_days': KEEP_DAYS,
           'hours': hours_for(db, user, today, place) if place else None,
           'can_decide': user.role in ADMIN_ONLY, 'sees_board': user.role in PEOPLE_INSIGHT_ROLES, 'reminded': user.role not in ADMIN_ONLY,
           # The phone compares its place with this, to know whether to open the camera. The server checks again.
           'office': {k: place[k] for k in ('latitude', 'longitude', 'radius_m')} if place else None}
    if user.role in ADMIN_ONLY:
        out['setup'] = {k: (place or DEFAULTS)[k] for k in DEFAULTS}
    return out


def board(db: Session, day: dt.date) -> list[dict]:
    """Who is in on a day. Leave and days off are told apart only as "not expected"."""
    from .people_rules import jobs_in_force
    from .time_rules import leave_dates
    place, iso = office(db), day.isoformat()
    if place is None:
        return []
    rows, jobs = day_rows(db, iso, iso), jobs_in_force(db, iso)
    out = []
    for u in people(db):
        found, hours = rows.get((u.id, iso)), hours_for(db, u, day, place, jobs[u.id])
        row = {'user_id': u.id, 'name': u.display_name or u.username, 'start': hours['start'] if hours else None, 'checkin': one(*found) if found else None}
        if found and row['checkin']['state'] != 'refused':
            row['state'] = 'in'
        elif hours is None:
            row['state'] = 'leave' if iso in leave_dates(db, u.id) else 'off'
        else:
            row['state'] = 'missing'
        out.append(row)
    return out


def waiting(db: Session) -> list[dict]:
    """Check-ins with no decision yet, oldest first, with what the approver needs to judge them."""
    names = {u.id: u.display_name or u.username for u in db.scalars(select(User))}
    q = (select(CheckIn, CheckInEvidence.distance_m, CheckInEvidence.accuracy_m, CheckInEvidence.photo.is_not(None))
         .outerjoin(CheckInEvidence, CheckInEvidence.checkin_id == CheckIn.id)
         .outerjoin(CheckInDecision, CheckInDecision.checkin_id == CheckIn.id)
         .where(CheckInDecision.checkin_id.is_(None)).order_by(CheckIn.work_date, CheckIn.id))
    return [{**one(row, None), 'name': names.get(row.user_id, ''), 'distance_m': away, 'accuracy_m': accuracy, 'photo': bool(photo)}
            for row, away, accuracy, photo in db.execute(q)]


# ---------------------------------------------------------------- the scheduler

def send_reminders(db: Session, local_now: dt.datetime) -> int:
    """Each pass: "time to check in", one list of who is late or missing, and check-ins waiting for the Admin."""
    from .business_notices import _once, _people
    place = office(db)
    if place is None:
        return 0
    from .people_rules import jobs_in_force, working_days
    today, minute, sent = local_now.date(), local_now.hour * 60 + local_now.minute, 0
    iso = today.isoformat()
    rows, jobs, by_late = day_rows(db, iso, iso), jobs_in_force(db, iso), {}
    for u in people(db):
        if u.role in ADMIN_ONLY:
            continue                                   # the owner approves; nobody chases the owner
        hours = hours_for(db, u, today, place, jobs[u.id])
        if hours is None:
            continue
        found = rows.get((u.id, iso))
        here = found is not None and state_of(found[1]) != 'refused'
        if not here and found is None and 0 <= minute - _minutes(hours['start']) < REMIND_WITHIN:
            sent += _once(db, u, f'att_in:{iso}', 'needs_action', 'Time to check in', 'Open StudioOS and tap Check in.', '/#/attendance')
        by_late.setdefault(hours['late_by'], []).append((u.display_name or u.username, 'late' if here and found[0].late else 'in' if here else 'missing'))
    for late_by, states in by_late.items():
        if not 0 < minute - _minutes(late_by) < REMIND_WITHIN:
            continue
        parts = [f'{label}: {", ".join(names)}' for label, names in (
            ('Not checked in', [n for n, s in states if s == 'missing']), ('Late', [n for n, s in states if s == 'late'])) if names]
        if parts:
            for boss in _people(db, PEOPLE_INSIGHT_ROLES):
                sent += _once(db, boss, f'att_late:{iso}:{late_by}', 'needs_action', 'Some people are late or not in', '. '.join(parts)[:4000], '/#/attendance')
    if working_days(db, today, today):
        count = 0
        for hour in APPROVAL_HOURS:
            if hour * 60 <= minute < hour * 60 + REMIND_WITHIN:
                count = count or len(waiting(db))
                if count:
                    for boss in _people(db, ADMIN_ONLY):
                        sent += _once(db, boss, f'att_wait:{iso}:{hour}', 'needs_action', 'Check-ins are waiting for you',
                                      f'{count} check-in{"s" if count != 1 else ""} to approve.', '/#/attendance')
    return sent


def forget_old_places(db: Session, when: dt.datetime | None = None) -> int:
    """Delete exact places and selfies 50 days after the check-in. The check-in and its decision stay."""
    old = select(CheckIn.id).where(CheckIn.received_at < (when or now()) - dt.timedelta(days=KEEP_DAYS))
    return db.execute(delete(CheckInEvidence).where(CheckInEvidence.checkin_id.in_(old)).execution_options(synchronize_session=False)).rowcount or 0
