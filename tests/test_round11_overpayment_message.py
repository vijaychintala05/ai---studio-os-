"""A client payment larger than the invoice says how much is extra and where to record it (fictional data only).
Zoho keeps the extra as client credit; StudioOS keeps it as a client retainer, so the message points there."""
from __future__ import annotations

from studioos.db import GLAccount, SessionLocal

from .conftest import write
from .test_books_ageing_due_date import _day, _invoice
from .test_zoho_bookkeeping import _client, _setup_with_chart


def test_overpayment_message_names_the_extra_and_the_retainer(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'OVER-1', invoice_days_ago=0, due_in=30)   # ₹11,800
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['id']
    with SessionLocal() as db:
        bank = db.query(GLAccount).filter_by(entity_id=entity, kind='bank').first().id
    r = write(admin, 'post', '/api/sales/receipts', {'invoice_id': inv_id, 'deposit_account_id': bank,
                                                    'amount_paise': 1_200_000, 'receipt_date': _day(0), 'reference': 'FICT-OVER'})
    assert r.status_code == 422, r.text
    assert '₹200.00 more than the ₹11,800.00 still owed' in r.text and 'Record client retainer' in r.text, r.text
