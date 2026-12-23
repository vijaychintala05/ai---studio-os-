"""Explicit per-expense qualifiers must not leak to other drafts or ledger rows."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from studioos.chart_card import several_spends
from studioos.chart_of_accounts import local_today
from studioos.db import ApprovalTicketItem, FinanceTextEntry, SessionLocal
from .test_v0914_chart_of_accounts import approve, books, chat, lines_of


@pytest.mark.parametrize('message, expected', [
    ('spent 500 cash on cement and 700 by UPI on sand', ['spent 500 cash on cement', 'spent 700 upi on sand']),
    ('spent 500 by UPI on cement and 700 cash on sand', ['spent 500 upi on cement', 'spent 700 cash on sand']),
    ('spent 500 on cement yesterday and 700 on sand today', ['spent 500 on cement yesterday', 'spent 700 on sand today']),
    ('spent 500 on cement and 700 on sand by UPI yesterday', ['spent 500 upi on cement yesterday', 'spent 700 upi on sand yesterday']),
    ('kal cement 500, sand 700 cash diya', ['spent 500 cash on cement kal', 'spent 700 cash on sand kal']),
    ('spent 500 cash on cement and 700 on sand', None),
    ('spent 500 cash on cement and 700 on sand and 900 by UPI on tea', None),
    ('spent 500 on cement yesterday and 700 on sand', None),
    ('spent 500 cash by UPI on cement and 700 cash on sand', None),
])
def test_expense_clause_qualifiers(message, expected):
    assert several_spends(message) == expected


def test_distinct_modes_and_dates_post_only_after_approval(admin):
    project, entity = books(admin)
    today = local_today()
    yesterday = (today - timedelta(days=1)).isoformat()
    reply = chat(admin, 'spent 500 cash on cement yesterday and 700 by UPI on sand today for Fictional Project A')
    items = reply['preview']['items']
    assert [(i['after']['slots']['amount'], i['after']['slots']['settlement'], i['after']['slots']['date'])
            for i in items] == [(50000, 'cash', yesterday), (70000, 'bank', today.isoformat())]
    with SessionLocal() as db:
        assert list(db.scalars(select(FinanceTextEntry))) == []
    saved = approve(admin, reply, confirmed=['amount', 'duplicate'])
    assert saved.status_code == 200, saved.text
    with SessionLocal() as db:
        rows = list(db.scalars(select(FinanceTextEntry).order_by(FinanceTextEntry.total_paise)))
        assert [(r.total_paise, r.project_id, r.entity_id, r.entry_date) for r in rows] == [
            (50000, project, entity, yesterday), (70000, project, entity, today.isoformat())]
        assert ('Cash in Hand', 'credit', 50000) in lines_of(rows[0].journal_id)
        assert ('ICICI Current - Fictional', 'credit', 70000) in lines_of(rows[1].journal_id)


def test_unclear_how_each_expense_was_paid_does_not_make_a_draft(admin):
    books(admin)
    reply = chat(admin, 'spent 500 cash on cement and 700 on sand for Fictional Project A')
    assert 'I have not drafted these expenses' in reply['reply']
    with SessionLocal() as db:
        assert not list(db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.item_type == 'finance_text_entry')))
        assert not list(db.scalars(select(FinanceTextEntry)))
