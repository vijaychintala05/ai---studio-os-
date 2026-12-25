"""Route a real receipt clarification through the same classifier as the browser."""
from sqlalchemy import select
from studioos.db import SessionLocal, SalesReceipt, SalesInvoice, GLAccount, RegisteredBank
from studioos.sales_receipts import invoice_outstanding
from .conftest import write
from .test_m3_ui_reports import post_example_invoice


def test_invoice_number_answer_routes_to_receipt_not_new_question(admin):
    entity = post_example_invoice(admin)
    with SessionLocal() as db:
        invoice_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.entity_id == entity))
        bank = db.scalar(select(GLAccount).join(RegisteredBank, RegisteredBank.gl_account_id == GLAccount.id).where(GLAccount.entity_id == entity))
        bid, name = bank.id, bank.name
    first = write(admin, 'post', '/api/chat', {'message': f'Record a client payment of 100 into {name} ref UTR778899'}).json()
    assert 'Which invoice' in first['reply']
    # A bare number on a fresh conversation remains ambiguous; only pending chat is routed directly.
    followup = {'message': 'FICT-EXPORT-1'}
    assert write(admin, 'post', '/api/views/classify', followup).json()['kind'] == 'unsure'
    followup['session_id'] = first['session_id']
    assert write(admin, 'post', '/api/views/classify', followup).json()['kind'] == 'entry'
    reply = write(admin, 'post', '/api/chat', followup).json()
    assert 'Receipt drafted for review' in reply['reply'], reply
    with SessionLocal() as db:
        assert not db.scalars(select(SalesReceipt)).all()
        assert invoice_outstanding(db, invoice_id) == 11800
    approved = write(admin, 'post', f'/api/tickets/{reply["ticket_id"]}/approve-and-save')
    assert approved.is_success, approved.text
    with SessionLocal() as db:
        rec = db.scalars(select(SalesReceipt)).one()
        assert (rec.invoice_id, rec.deposit_account_id, rec.amount_paise, rec.reference) == (invoice_id, bid, 10000, 'UTR778899')
        assert invoice_outstanding(db, invoice_id) == 1800
