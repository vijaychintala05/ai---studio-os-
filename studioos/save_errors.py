"""Plain answers for saves the database refuses, and hidden NUL characters removed before anything reads them.

Without this, a record number that is too big, or two people saving the same setting at the same moment, showed
"Internal server error". Nothing is saved in any of these cases.
"""
from __future__ import annotations

import re

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm.exc import StaleDataError

BAD_VALUE = 'A number or some text in this form cannot be saved: it is too large, or holds a character that is not allowed. Check it and try again.'
SAME_MOMENT = 'This was saved by someone else, or by a second click, at the same moment. Open it again to see what was saved.'
_JSON_NUL = re.compile(rb'(?<!\\)((?:\\\\)*)\\u0000')


def plain_answer(error: BaseException) -> tuple[int, str] | None:
    """(status, message) when the database refused the values; None for anything else, which stays a server error."""
    if isinstance(error, OverflowError) and 'SQLite' in str(error):
        return 422, BAD_VALUE
    if isinstance(error, DataError):
        return 422, BAD_VALUE
    if isinstance(error, StaleDataError):
        return 409, SAME_MOMENT
    if isinstance(error, IntegrityError):
        text = str(error.orig).casefold()
        if 'unique' in text:                  # "UNIQUE constraint failed" and "violates unique constraint"
            return 409, SAME_MOMENT
    return None


class RemoveHiddenNul:
    """Text pasted from some PDFs and older programs carries NUL characters. PostgreSQL cannot store them and nobody
    can see them, so they are dropped from JSON requests. The WhatsApp webhook is left alone: its body is signed."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        headers = dict(scope.get('headers') or ())
        if (scope['type'] != 'http' or scope['path'] == '/api/intake/whatsapp'
                or b'json' not in headers.get(b'content-type', b'').lower()):
            return await self.app(scope, receive, send)
        parts, waiting = [], []
        while True:
            message = await receive()
            if message['type'] != 'http.request':
                waiting.append(message)
                break
            parts.append(message.get('body', b''))
            if not message.get('more_body'):
                break
        body = b''.join(parts)
        if b'\\u0000' in body:
            body = _JSON_NUL.sub(rb'\1', body)
        waiting.insert(0, {'type': 'http.request', 'body': body, 'more_body': bool(waiting)})

        async def replay():
            return waiting.pop(0) if waiting else await receive()

        await self.app(scope, replay, send)
