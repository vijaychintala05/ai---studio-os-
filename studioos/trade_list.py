"""The firm's one trade list (Settings > All settings > Trade list). Every project picks its trades from it.

An empty list means the firm has not made one: any name may be typed, as before. Trades a project already had stay as they are.
"""
from __future__ import annotations

from . import settings_catalog


def firm_trades(db) -> list[str]:
    return [name for name in str(settings_catalog.value('trade_list', db) or '').split('\n') if name]


def listed(db, name) -> str | None:
    """The list's own spelling of this trade, or None when it is not on the list."""
    key = ' '.join(str(name or '').split()).casefold()
    return next((n for n in firm_trades(db) if n.casefold() == key), None)
