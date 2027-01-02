"""What people say about one custom record: short comments, with @name to tell a colleague.

A comment is a person's own words at the screen, like a task comment: saved at once, audited, never edited or removed.
The AI cannot write one. Only someone who may open the record may read or add one, and a mention reaches only a person
who may open it too. The alert names the record, never the words of the comment.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import notifications, secret_box, universal_engine, web_push
from .db import Config, FlexibleRecord, PrivateRecordNote, RecordComment, RecordFollow, RecordLock, RecordType, UniversalRecordRevision, User, add_audit, now, record_is_locked
from .deps import get_db
from .security import current_user

router = APIRouter(prefix='/api/universal')
_MENTION = re.compile(r'(?<![\w.])@([A-Za-z0-9._-]{2,60})')


class FollowIn(BaseModel):
    model_config = {'extra': 'forbid'}
    following: bool


def tell_followers(db, rec, *, actor_id: int | None, what: str, skip=()):
    """One alert for each follower who may still open the record. The caller commits."""
    rt = db.get(RecordType, rec.record_type)
    ids = db.scalars(select(RecordFollow.user_id).where(RecordFollow.record_id == rec.id)).all()
    if rt is None or not ids:
        return
    people = db.scalars(select(User).where(User.id.in_(ids), User.active.is_(True))).all()
    to = [p.id for p in people if p.id != actor_id and p.id not in skip and universal_engine.can_read_record(db, p, rt, rec)]
    if to:
        notifications.send(db, to, kind='record_followed', urgency='normal', title='A record you follow changed',
                           body=f'{what} {rt.title} #{rec.id}.', link=_link(rec), created_by_id=actor_id)


class LockIn(BaseModel):
    model_config = {'extra': 'forbid'}
    locked: bool


class CommentIn(BaseModel):
    model_config = {'extra': 'forbid'}
    body: str = Field(min_length=1, max_length=2000)


def _record(db, user, type_key, record_id):
    rec = db.get(FlexibleRecord, record_id)
    rt = db.get(RecordType, type_key)
    if not rec or rec.deleted_at or rt is None or rec.record_type != type_key:
        raise HTTPException(404, 'Record not found')
    universal_engine.require_record_access(db, user, rt, rec)
    return rt, rec


def _out(row):
    return {'id': row.id, 'by': row.author_name, 'body': row.body, 'at': row.created_at.isoformat()}


def mentioned_people(db, rt, rec, text: str, author_id: int) -> list[User]:
    """Active people named with @username who may open this record."""
    names = {m.rstrip('.-_').lower() for m in _MENTION.findall(text)}
    if not names:
        return []
    people = db.scalars(select(User).where(func.lower(User.username).in_(names), User.active.is_(True))).all()
    return [p for p in people if p.id != author_id and universal_engine.can_read_record(db, p, rt, rec)]


def _people_to_tell(db, rt, rec, user) -> list[dict]:
    """Who can be named with @ here: active people who may open this record."""
    people = db.scalars(select(User).where(User.active.is_(True), User.id != user.id).order_by(User.display_name).limit(300)).all()
    return [{'username': p.username, 'name': p.display_name or p.username} for p in people
            if universal_engine.can_read_record(db, p, rt, rec)]


def _link(rec) -> str:
    return f'/#/record/{rec.id}'


@router.get('/records/{type_key}/{record_id}/comments')
def list_comments(type_key: str, record_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rt, rec = _record(db, user, type_key, record_id)
    rows = db.scalars(select(RecordComment).where(RecordComment.record_id == record_id)
                      .order_by(RecordComment.id.desc()).limit(100)).all()
    return {'comments': [_out(r) for r in reversed(rows)], 'can_add': user.role != 'viewer',
            'following': db.get(RecordFollow, (user.id, record_id)) is not None,
            'people': [] if user.role == 'viewer' else _people_to_tell(db, rt, rec, user),
            **universal_engine.change_state(db, user, record_id)}


@router.put('/records/{type_key}/{record_id}/lock')
def lock(type_key: str, record_id: int, v: LockIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rt, rec = _record(db, user, type_key, record_id)
    if user.role != 'admin':
        raise HTTPException(403, 'Only the Admin can lock or unlock a record')
    db.info['write_source'] = f'api:PUT /api/universal/records/{type_key}/{record_id}/lock'
    if record_is_locked(db, rec.id) != v.locked:
        db.add(RecordLock(record_id=rec.id, locked=v.locked, user_id=user.id, by_name=user.display_name or user.username))
        add_audit(db, 'record_lock' if v.locked else 'record_unlock', 'flexible_record', rec.id,
                  f'{"Locked" if v.locked else "Unlocked"} {rt.title} #{rec.id}', actor=user.username)
        db.commit()
    return {'locked': v.locked}


@router.put('/records/{type_key}/{record_id}/follow')
def follow(type_key: str, record_id: int, v: FollowIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _record(db, user, type_key, record_id)
    db.info['write_source'] = f'api:PUT /api/universal/records/{type_key}/{record_id}/follow'
    row = db.get(RecordFollow, (user.id, record_id))
    if v.following and row is None:
        db.add(RecordFollow(user_id=user.id, record_id=record_id))
    elif not v.following and row is not None:
        db.delete(row)
    db.commit()
    return {'following': v.following}


@router.post('/records/{type_key}/{record_id}/comments')
def add_comment(type_key: str, record_id: int, v: CommentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rt, rec = _record(db, user, type_key, record_id)
    if user.role == 'viewer':
        raise HTTPException(403, 'A viewer cannot add comments')
    body = v.body.strip()
    if not body:
        raise HTTPException(422, 'Write something first')
    db.info['write_source'] = f'api:POST /api/universal/records/{type_key}/{record_id}/comments'
    author = user.display_name or user.username
    people = mentioned_people(db, rt, rec, body, user.id)
    row = RecordComment(record_id=rec.id, author_id=user.id, author_name=author, body=body,
                        mentions=[p.id for p in people])
    db.add(row)
    db.flush()
    add_audit(db, 'record_comment', 'flexible_record', rec.id, f'Comment on {rt.title} #{rec.id}', actor=user.username)
    if people:
        notifications.send(db, [p.id for p in people], kind='record_mention', urgency='needs_action',
                           title='You were mentioned in a comment', body=f'{author} mentioned you on {rt.title} #{rec.id}.',
                           link=_link(rec), created_by_id=user.id)
    tell_followers(db, rec, actor_id=user.id, what=f'{author} commented on', skip={x.id for x in people})
    db.commit()
    if people:
        web_push.deliver_due(db)
    found = {p.username.lower() for p in people} | {user.username.lower()}
    missed = sorted({m.rstrip('.-_') for m in _MENTION.findall(body) if m.rstrip('.-_').lower() not in found})
    return {'comment': _out(row), 'told': [p.display_name or p.username for p in people], 'not_told': missed}


def stage_durations(history, field: str, today) -> dict:
    """history: {record_id: [(when, value)]} oldest first. Days spent at each value; the current one counts up to today."""
    totals: dict[str, list[float]] = {}
    for steps in history.values():
        spent: dict[str, float] = {}
        for i, (when, value) in enumerate(steps):
            end = steps[i + 1][0] if i + 1 < len(steps) else today
            if value:
                spent[value] = spent.get(value, 0) + max((end - when).total_seconds(), 0) / 86400
        for value, days in spent.items():
            totals.setdefault(value, []).append(days)
    return {value: {'records': len(d), 'average_days': round(sum(d) / len(d), 1), 'longest_days': round(max(d), 1)}
            for value, d in totals.items()}


@router.get('/stage-times/{type_key}')
def stage_times(type_key: str, field: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rt = db.get(RecordType, type_key)
    spec = next((f for f in ((rt.design or {}).get('runtime_fields') or []) if f['name'] == field), None) if rt else None
    if spec is None or spec['type'] != 'enum' or not universal_engine.can_read_field(user, spec):
        raise HTTPException(404, 'Choose a field with a list of choices')
    records = db.scalars(select(FlexibleRecord).where(FlexibleRecord.record_type == type_key, FlexibleRecord.deleted_at.is_(None))
                         .order_by(FlexibleRecord.id.desc()).limit(2000)).all()
    seen = [r.id for r in records if universal_engine.can_read_record(db, user, rt, r)]
    history: dict[int, list] = {}
    rows = db.scalars(select(UniversalRecordRevision).where(UniversalRecordRevision.record_id.in_(seen or [-1]))
                      .order_by(UniversalRecordRevision.record_id, UniversalRecordRevision.version))
    for row in rows:
        history.setdefault(row.record_id, []).append((row.created_at, (row.after_data or {}).get(field)))
    today = now()
    if history and next(iter(history.values()))[0][0].tzinfo is None:
        today = today.replace(tzinfo=None)   # SQLite hands times back without a zone; they are UTC
    return {'field': field, 'records': len(history), 'stages': stage_durations(history, field, today)}


class NoteIn(BaseModel):
    model_config = {'extra': 'forbid'}
    body: str = Field(default='', max_length=2000)


def _read_note(stored: str) -> str:
    return secret_box.open_sealed(stored[4:]) if stored.startswith('enc:') else stored.removeprefix('txt:')


def _store_note(plain: str) -> str:
    sealed = secret_box.seal(plain)
    return 'enc:' + sealed if sealed else 'txt:' + plain


@router.get('/records/{type_key}/{record_id}/my-note')
def my_note(type_key: str, record_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The caller's own note only. There is deliberately no way to ask for another person's."""
    _record(db, user, type_key, record_id)
    row = db.get(PrivateRecordNote, (user.id, record_id))
    return {'body': _read_note(row.body) if row else ''}


@router.put('/records/{type_key}/{record_id}/my-note')
def save_my_note(type_key: str, record_id: int, v: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    _record(db, user, type_key, record_id)
    db.info['write_source'] = f'api:PUT /api/universal/records/{type_key}/{record_id}/my-note'
    row = db.get(PrivateRecordNote, (user.id, record_id))
    body = v.body.strip()
    if not body:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(PrivateRecordNote(user_id=user.id, record_id=record_id, body=_store_note(body)))
    else:
        row.body, row.updated_at = _store_note(body), now()
    db.commit()          # no audit entry: the audit log is read by the Admin
    return {'body': body}


class EditRuleIn(BaseModel):
    model_config = {'extra': 'forbid'}
    own_only: bool


@router.get('/edit-rule')
def edit_rule(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {'own_only': universal_engine.own_edit_only(db), 'can_change': user.role == 'admin'}


@router.put('/edit-rule')
def set_edit_rule(v: EditRuleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role != 'admin':
        raise HTTPException(403, 'Only the Admin can change this')
    db.info['write_source'] = 'api:PUT /api/universal/edit-rule'
    row = db.get(Config, universal_engine.OWN_EDIT_SETTING)
    if row is None:
        row = Config(key=universal_engine.OWN_EDIT_SETTING)
        db.add(row)
    row.value = 'on' if v.own_only else 'off'
    add_audit(db, 'record_edit_rule', 'setting', 0,
              'Own records only turned ' + row.value, actor=user.username)
    db.commit()
    return {'own_only': v.own_only}
