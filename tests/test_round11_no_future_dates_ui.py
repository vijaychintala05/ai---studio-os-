"""The sales date pickers that the server keeps out of the future stop at today, so the date picker
never offers a day the save would then refuse (accepting a quote, a client payment, a retainer received,
applying a retainer). Fictional data only: this reads the page script."""
import re
from pathlib import Path

SALES_JS = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'sales.js').read_text()


def test_dates_that_cannot_be_in_the_future_stop_at_today():
    for label in ('Accepted on', 'Payment date', 'Apply on'):
        calls = re.findall(rf"salesInput\('date', '{label}',[^\n]*", SALES_JS)
        assert calls, label
        for call in calls:
            assert 'max="${esc(today' in call and ' required' in call, call


BOOKS_JS = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js').read_text()


def test_books_dates_that_cannot_be_in_the_future_stop_at_today():
    # Supplier payments, bills, transfers, journals and applied advances or credits are all refused when dated
    # after today (accounting_kernel._check_dated_posting).
    for name in ('payment_date', 'bill_date', 'transfer_date', 'entry_date', 'allocation_date'):
        tags = re.findall(rf'<input type="date" name="{name}"[^>]*>', BOOKS_JS)
        assert tags, name
        for tag in tags:
            assert 'max="${esc(' in tag and 'today' in tag.split('max=')[1], tag
