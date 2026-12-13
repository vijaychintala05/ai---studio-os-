"""How old an unpaid balance is, counted from its due date (the way Zoho Books and most accountants age money).

One definition for supplier bills and client invoices, so the Books home, the supplier and client pages, the
ageing reports and their CSV/PDF exports all put the same rupee in the same column."""
from __future__ import annotations

from datetime import date, datetime

# Column key -> plain label. Keys are the API contract; 'current' keeps its old name and now means 1-30 days late.
# Something due today is not late yet, the same rule as the Overdue status on bills and invoices.
AGEING_BUCKETS = (
    ('not_due', 'Not due yet'),
    ('current', '1–30 days late'),
    ('days_31_60', '31–60 days late'),
    ('days_61_90', '61–90 days late'),
    ('over_90', 'Over 90 days late'),
)
AGEING_KEYS = tuple(key for key, _ in AGEING_BUCKETS)


def empty_ageing() -> dict[str, int]:
    return {key: 0 for key in AGEING_KEYS}


def due_day(due_date: str | None, fallback: str | date | datetime | None) -> date | None:
    """The due date when one was recorded, otherwise the document or posting date (due on receipt)."""
    for value in (due_date, fallback):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if value:
            try:
                return date.fromisoformat(str(value)[:10])
            except ValueError:
                continue
    return None


def days_overdue(today: date, due: date | None) -> int:
    """Days past the due date; negative while not due yet, 0 on the due day."""
    return (today - due).days if due else 0


def ageing_bucket(days_late: int) -> str:
    if days_late <= 0:
        return 'not_due'
    if days_late <= 30:
        return 'current'
    if days_late <= 60:
        return 'days_31_60'
    if days_late <= 90:
        return 'days_61_90'
    return 'over_90'
