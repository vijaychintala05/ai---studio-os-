"""Dependencies shared by main.py and the router modules split out of it.

Kept in its own module so a router can use them without importing main.py (which includes the router).
"""
from __future__ import annotations

from fastapi import Request
from sqlalchemy import event

from .db import SessionLocal


def keep_what_was_read(db):
    """Keep every record this session reads until it closes. SQLAlchemy forgets a record as soon as nothing points at it, so a
    list of a hundred requests asked the database for the same person, project and company a hundred times over."""
    kept = db.info.setdefault('kept', [])
    event.listen(db, 'loaded_as_persistent', lambda _session, record: kept.append(record))


def get_db(request: Request):
    with SessionLocal() as db:
        db.info['write_source']=f'api:{request.method} {request.url.path}'
        if request.method == 'GET':        # a read answers from one moment; a save keeps reading afresh
            keep_what_was_read(db)
        yield db
