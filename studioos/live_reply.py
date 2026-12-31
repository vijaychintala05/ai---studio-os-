"""Shows an answer on the person's screen while Sensy is still writing it.

One ``LiveReply`` belongs to one stored turn (turn_worker). It writes ``text_delta`` events (new words) and ``status``
events (what Sensy is doing, in plain words). They are a preview only: the checked, saved answer arrives as
``text_final`` and replaces them, and their words are cleared from the event log when the turn ends (ai_turns.finish).

It writes in its own database session, so it never touches the unsaved work of the turn. If a preview cannot be
written the answer simply arrives in one piece, as it did before.
"""
from __future__ import annotations

import logging
import os
import re
import time

from sqlalchemy import select

from . import ai_turns
from .ai_turn_models import AiTurn
from .db import SessionLocal

log = logging.getLogger('studioos.turns')
EVERY_SECONDS = 0.15          # new words are sent in small groups, not one row for each
_OPEN_PLACEHOLDER = re.compile(r'\[[A-Z_0-9]{0,24}$')      # a hidden value that is only half written: "[AMOU"

STEPS = {
    'describe_data': 'Looking through your records…', 'query': 'Checking your records…', 'show': 'Preparing a table…',
    'books_report': 'Reading the Books…', 'books_ageing': 'Checking what is due…', 'client_balance': 'Checking the balance…',
    'explain_delay': 'Checking what is holding it up…', 'find_sop': 'Reading the procedures…',
    'approved_leave': 'Checking leave…', 'project_work_register': 'Reading the project register…',
    'read_screen': 'Opening the screen…', 'find_words': 'Searching your records…', 'read_files': 'Reading your files…',
    'open_form': 'Preparing a draft…', 'draft_action': 'Preparing a draft…',
}


def enabled() -> bool:
    return os.environ.get('STUDIOOS_CHAT_STREAM', 'on').strip().lower() not in ('off', 'false', '0')


def step_text(tool: str) -> str:
    return STEPS.get(tool) or ('Preparing a draft…' if tool.startswith('propose_') else 'Checking your records…')


class LiveReply:
    def __init__(self, turn_id: str, owner: str, scope: str, clock=time.monotonic):
        self.turn_id, self.owner, self.scope, self._clock = turn_id, owner, scope, clock
        self.unmask = lambda text: text
        self.quiet = False            # True while a reply may still be sent back, so a question is not shown and withdrawn
        self.on = True
        self._round = 0
        self._waiting = ''
        self._sent_at = 0.0

    def begin(self) -> None:
        """A new request to the AI starts: what it writes replaces what was shown before."""
        self._check()
        self._round += 1
        self._waiting = ''
        self._sent_at = 0.0

    def text(self, piece: str) -> None:
        if self.quiet or not self.on:
            return
        self._waiting += piece
        if self._clock() - self._sent_at >= EVERY_SECONDS:
            self._send()

    def end(self) -> None:
        if self._waiting and not self.quiet:
            self._send(last=True)

    def step(self, tool: str) -> None:
        self._write('status', {'state': 'running', 'step': step_text(tool)}, '')

    def _send(self, last: bool = False) -> None:
        held = None if last else _OPEN_PLACEHOLDER.search(self._waiting)
        ready = self._waiting[:held.start()] if held else self._waiting
        if not ready:
            return
        self._waiting = self._waiting[len(ready):]
        self._sent_at = self._clock()
        self._write('text_delta', {'round': self._round, 'text': self.unmask(ready)}, self.scope)

    def _check(self) -> None:
        """Stop asking the AI for more once the person pressed Stop or the turn is no longer this worker's."""
        from .turn_worker import TurnStopped
        with SessionLocal() as db:
            row = db.execute(select(AiTurn.status, AiTurn.lease_owner, AiTurn.cancel_requested)
                             .where(AiTurn.id == self.turn_id)).first()
        if row is None or row.status != 'running' or row.lease_owner != self.owner or row.cancel_requested:
            raise TurnStopped('The turn was stopped')

    def _write(self, kind: str, payload: dict, scope: str) -> None:
        if not self.on:
            return
        self._check()
        try:
            with SessionLocal() as db:
                ai_turns.emit(db, self.turn_id, kind, payload, scope)
                db.commit()
        except Exception:
            self.on = False           # the answer still arrives, in one piece
            log.exception('Could not show the reply while it is written')
