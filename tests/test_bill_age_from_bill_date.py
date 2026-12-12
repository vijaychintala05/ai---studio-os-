"""A bill's age counts from the bill's own date, like Zoho Books (fictional data only).

Before this, a bill's age counted from the day it was approved. A bill dated 10 April but keyed in and approved
weeks later read as a few days old on the supplier page and in chat answers, while its due date already said it was
late."""
from __future__ import annotations

from datetime import date, datetime, timezone

from studioos.books_routes import _bill_age, bill_rows
from studioos.db import SessionLocal
from tests.test_integrity_direct_bills import _bill
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def test_a_late_keyed_bill_is_as_old_as_its_date(admin):
    entity, pid, vid = _setup_with_chart(admin)
    _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'))           # dated 2026-04-10, approved today
    with SessionLocal() as db:
        rows = [r for r in bill_rows(db, date(2026, 5, 10), entity_id=entity) if r['invoice_number'] == 'INT-001']
    assert rows and rows[0]['age_days'] == 30
    assert rows[0]['days_overdue'] == 0                                       # due 2026-05-10: due that day


def test_the_age_falls_back_to_the_posting_day_and_never_goes_below_zero():
    posted = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    assert _bill_age(date(2026, 4, 11), None, posted) == 10
    assert _bill_age(date(2026, 4, 11), 'not a day', posted) == 10
    assert _bill_age(date(2026, 4, 11), '2026-05-01', posted) == 0
    assert _bill_age(date(2026, 4, 11), None, None) == 0
