"""A chat purchase that names a vendor who is not in contacts: draft the vendor first.

The purchase itself is not drafted yet, because it must point at a saved vendor. A person approves the vendor draft."""
from __future__ import annotations

import re

from sqlalchemy import select

from .db import Party

_PURCHASE = re.compile(
    r'^\s*(?:please\s+)?(?:(?:record|log|add|raise|new|create|start|make)\s+(?:an?\s+)?(?:new\s+)?)?'
    r'(?:PO|purchase order|supplier bill|vendor bill)\b', re.I)
# "from Fictional Tile House for ..." : capitalised words only, so "from cash" or "from site" is never taken as a name.
_FROM = re.compile(r"\b[Ff]rom\s+((?:[A-Z][\w&'-]*)(?:\s+(?:[A-Z][\w&'-]*|&|and))*)")


def unknown_vendor(db, message: str) -> str | None:
    """The new vendor's name when a purchase request names one that is not saved, else None."""
    if not _PURCHASE.match(message or ''):
        return None
    found = _FROM.search(message)
    if not found:
        return None
    name = found.group(1).strip()
    known = [(other or '').strip().casefold() for other in db.scalars(
        select(Party.name).where(Party.kind == 'vendor', Party.deleted_at.is_(None)))]
    wanted = name.casefold()
    if len(name) < 2 or any(other and (wanted == other or wanted.startswith(other + ' ')) for other in known):
        return None
    return name
