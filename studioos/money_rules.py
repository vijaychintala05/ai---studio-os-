"""Books setup required by staff money-entry flows."""

from sqlalchemy import select

from .db import AccountingPolicy

SETUP_MESSAGE = 'Set up your company and its chart of accounts first in Money → Accounting ledger.'


def books_configured(db):
    return db.scalar(select(AccountingPolicy.id).limit(1)) is not None
