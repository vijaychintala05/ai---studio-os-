"""Something due today is not late yet (fictional data only).

The bills list and the invoice list only call a balance Overdue once its due date has passed. The ageing
columns, the Books home tiles and the ageing reports must agree, so a balance due today sits under
"Not due yet", not under the first "days late" column. Zoho Books ages the same way: due today is Current."""
from __future__ import annotations

from studioos.ageing import AGEING_BUCKETS, ageing_bucket

from .test_books_ageing_due_date import EMPTY, _bill, _company, _invoice
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def test_due_today_is_not_late_and_one_day_past_is():
    assert ageing_bucket(-3) == 'not_due'
    assert ageing_bucket(0) == 'not_due'
    assert ageing_bucket(1) == 'current'
    assert ageing_bucket(30) == 'current' and ageing_bucket(31) == 'days_31_60'
    assert dict(AGEING_BUCKETS)['current'].startswith('1')


def test_a_bill_due_today_is_not_counted_as_late_anywhere(admin):
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    today = _bill(admin, entity, vid, pid, cement, 'AGE-DUE-TODAY', bill_days_ago=10, terms=10)
    late_1 = _bill(admin, entity, vid, pid, cement, 'AGE-LATE-1', bill_days_ago=11, terms=10, taxable=2_000_000)
    expected = {**EMPTY, 'not_due': today, 'current': late_1}

    assert _company(admin, entity)['ageing'] == expected
    assert admin.get(f'/api/books/reports/ap-ageing?entity_id={entity}').json()['ageing'] == expected
    statuses = {b['invoice_number']: b['status'] for b in admin.get('/api/books/bills-list').json()['bills']
                if b['invoice_number'] in ('AGE-DUE-TODAY', 'AGE-LATE-1')}
    assert statuses == {'AGE-DUE-TODAY': 'Open', 'AGE-LATE-1': 'Overdue'}


def test_an_invoice_due_today_is_not_counted_as_late(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    today = _invoice(admin, entity, cid, pid, 'AGE-INV-TODAY', invoice_days_ago=15, due_in=0)
    report = admin.get(f'/api/books/reports/ar-ageing?entity_id={entity}').json()
    assert report['ageing'] == {**EMPTY, 'not_due': today}


def test_invoice_pdf_badge_uses_the_firms_day_not_the_servers(monkeypatch):
    """Just after midnight in India the server's UTC date is still yesterday. An invoice due yesterday (India time)
    is late now, so its PDF badge must say OVERDUE."""
    from datetime import datetime

    from studioos import runtime_clock
    from studioos.pdf_templates import document_status

    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata')
    monkeypatch.setattr(runtime_clock, 'utc_now', lambda: datetime.fromisoformat('2026-11-30T19:00:00+00:00'))
    # 19:00 UTC on 30 Nov is 00:30 on 1 Dec in India.
    assert document_status(1000, 1000, '2026-11-30') == 'OVERDUE'
    assert document_status(1000, 1000, '2026-12-01') == 'UNPAID'
