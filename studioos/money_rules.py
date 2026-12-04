"""Books setup required by staff money-entry flows."""

from sqlalchemy import select

from .db import AccountingPolicy



def books_configured(db):
    return db.scalar(select(AccountingPolicy.id).limit(1)) is not None
