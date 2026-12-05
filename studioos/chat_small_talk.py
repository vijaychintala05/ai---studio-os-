"""Plain replies to greetings, thanks and one-word acknowledgements.

Used only for a whole message that is nothing but a greeting, thanks or a short answer. Help and 'what can you do' are
not here: the role-aware capability list answers them. It never creates, changes
or approves anything. A message that carries any detail (a name, an amount, a date) is never matched here.
Fictional data only; no record is read.
"""
from __future__ import annotations

import re

GREETING = 'Hello. What would you like to record, or check, today?'
THANKS = "You're welcome. Anything else?"
ACKNOWLEDGE = "Alright. What's next?"
YES = 'Yes to what? To save a draft, tap Approve and save on its card. Nothing is saved until you do.'
APPROVE = 'To save this, tap Approve and save on its card. I can only point to it; nothing is saved until you tap.'
CANCEL = 'To drop this draft, tap Discard draft on its card. Nothing is saved.'
UNDO = 'To undo a saved change, use the Undo button on its card. That opens a change request for approval.'

_REPLIES = {
    'greeting': GREETING,
    'thanks': THANKS,
    'acknowledge': ACKNOWLEDGE,
    'yes': YES,
    'approve': APPROVE,
    'cancel': CANCEL,
    'undo': UNDO,
}

_PHRASES = {
    'hi': 'greeting', 'hello': 'greeting', 'hey': 'greeting', 'hi there': 'greeting', 'hello there': 'greeting',
    'namaste': 'greeting', 'good morning': 'greeting', 'good afternoon': 'greeting', 'good evening': 'greeting',
    'thanks': 'thanks', 'thank you': 'thanks', 'thanks a lot': 'thanks', 'thank you so much': 'thanks',
    'thx': 'thanks', 'dhanyavad': 'thanks',
    'ok': 'acknowledge', 'okay': 'acknowledge', 'alright': 'acknowledge', 'got it': 'acknowledge', 'sure': 'acknowledge',
    'yes': 'yes', 'yeah': 'yes', 'yep': 'yes', 'yes please': 'yes',
    'approve it': 'approve', 'approve that': 'approve', 'yes approve it': 'approve', 'yes approve': 'approve',
    'cancel that': 'cancel', 'cancel it': 'cancel', 'undo': 'undo', 'undo that': 'undo',
}


def _words(text: str) -> str:
    return ' '.join(re.findall(r'[a-z]+', (text or '').casefold()))


def reply_for(text: str) -> str | None:
    """The plain reply for a small-talk message, or None when the message is anything else."""
    key = _PHRASES.get(_words(text))
    return _REPLIES[key] if key else None
