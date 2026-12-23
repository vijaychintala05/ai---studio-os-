"""Actual touch UI: independent expense payment modes/days survive approval."""
from datetime import timedelta

import pytest
from playwright.sync_api import expect
from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import ApprovalTicketItem, FinanceTextEntry, SessionLocal
from .check_screens_smoke import Screen, browser
from .test_v0914_chart_of_accounts import books, lines_of
from .test_v098_universal_accounting import vendor


@pytest.mark.parametrize('width', [360, 390])
def test_distinct_payment_modes(admin, browser, width):
    books(admin)
    vendor(admin)
    message = 'spent 500 cash on cement yesterday and 700 by UPI on sand today for Fictional Project A'
    with browser.new_context(service_workers='block', viewport={'width': width, 'height': 844},
                             is_mobile=True, has_touch=True) as context:
        screen = Screen(context, admin, timeout=20000, wait_until='domcontentloaded')
        page = screen.page
        page.locator('#chatInput').fill(message)
        page.locator('#chatSend').click()
        expect(page.locator('.cx-card .cx-item')).to_have_count(2, timeout=20000)
        with SessionLocal() as db:
            slots = [r.after_data['slots'] for r in db.scalars(select(ApprovalTicketItem).where(
                ApprovalTicketItem.item_type == 'finance_text_entry').order_by(ApprovalTicketItem.id))]
            assert not list(db.scalars(select(FinanceTextEntry)))
        today = local_today()
        assert [(s['amount'], s['settlement'], s['date']) for s in slots] == [
            (50000, 'cash', (today - timedelta(days=1)).isoformat()), (70000, 'bank', today.isoformat())]
        card = page.locator('.cx-card')
        expect(card.locator('.cx-item').nth(0)).to_contain_text('Cash in Hand')
        expect(card.locator('.cx-item').nth(1)).to_contain_text('ICICI Current - Fictional')
        for box in card.get_by_role('checkbox').all():
            box.check()
        card.get_by_role('button', name='Approve and save').click()
        expect(page.get_by_text('Saved.', exact=False).last).to_be_visible(timeout=20000)
        with SessionLocal() as db:
            posted = list(db.scalars(select(FinanceTextEntry).order_by(FinanceTextEntry.total_paise)))
            assert len(posted) == 2
            assert [r.entry_date for r in posted] == [(today - timedelta(days=1)).isoformat(), today.isoformat()]
            assert ('Cash in Hand', 'credit', 50000) in lines_of(posted[0].journal_id)
            assert ('ICICI Current - Fictional', 'credit', 70000) in lines_of(posted[1].journal_id)
        assert not screen.errors, sorted(screen.errors)
