"""A chat purchase from a vendor who is not saved drafts the vendor first."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import Party, SessionLocal
from .test_v098_universal_accounting import finance_setup
from .test_v0914_chart_of_accounts import approve, chat


def test_purchase_from_a_new_vendor_drafts_the_vendor_first(admin):
    finance_setup(admin)
    reply = chat(admin, 'Record purchase order from Fictional Granite Works for 25000')
    assert 'not in your vendors' in reply['reply']
    assert [i['item_type'] for i in reply['preview']['items']] == ['create_vendor']
    r = approve(admin, reply)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.scalar(select(Party.kind).where(Party.name == 'Fictional Granite Works')) == 'vendor'
    again = chat(admin, 'Record purchase order from Fictional Granite Works for 25000')
    assert 'not in your vendors' not in again['reply']
