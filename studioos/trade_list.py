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


def not_listed(db, name) -> str:
    """The refusal names what can be chosen, so nobody has to guess the firm's list."""
    names = firm_trades(db)
    shown = ', '.join(names[:20]) + (f' and {len(names) - 20} more' if len(names) > 20 else '')
    return f'{" ".join(str(name or "").split())[:40]} is not on the firm\'s trade list. Choose one of: {shown}. The owner adds trades in Settings > All settings.'


def check(db, name, before='') -> str:
    """A trade being written: a new or changed value comes from the firm's list, in the list's spelling.

    What a record already had stays, and so does anything while the firm has no list.
    """
    value = str(name or '')
    if not value.strip() or value == (before or '') or not firm_trades(db):
        return value
    found = listed(db, value)
    if found is None:
        raise ValueError(not_listed(db, value))
    return found
