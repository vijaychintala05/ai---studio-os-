"""A client payment in cash needs no reference; it can carry a note and photos or PDFs. Fictional data only."""
import base64

from sqlalchemy import inspect, text

from studioos.db import Base, GLAccount, SessionLocal
from studioos.migrations import apply_migrations
from tests.conftest import write
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_snag_photos import png
from tests.test_v72_task_panel_schema import isolated_engine

APPROVE = {'confirmed': [], 'note': 'ok'}


def _invoice(admin):
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    with SessionLocal() as db:
        cash = GLAccount(entity_id=entity, code='1015', name='Fictional Cash Box', kind='cash', active=True, posting_allowed=True)
        db.add(cash)
        db.commit()
        cash_id = cash.id
        bank_id = db.query(GLAccount).filter_by(entity_id=entity, kind='bank').first().id
    draft = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity, 'client_id': accounts['client_id'], 'project_id': project,
        'invoice_number': 'FICT-CASH-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10', 'supply_type': 'intra',
        'ar_account_id': accounts['ar_id'], 'cgst_account_id': accounts['cgst_id'], 'sgst_account_id': accounts['sgst_id'],
        'lines': [{'income_account_id': accounts['rev_id'], 'description': 'Fictional design', 'quantity': 1,
                   'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert write(admin, 'post', f"/api/tickets/{draft.json()['ticket_id']}/approve-and-save", APPROVE).status_code == 200
    invoice = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['id']
    return accounts['client_id'], invoice, cash_id, bank_id


def test_cash_needs_no_reference_and_note_and_photo_are_kept(admin):
    client, invoice, cash, bank = _invoice(admin)
    payment = {'invoice_id': invoice, 'amount_paise': 10_000, 'receipt_date': '2026-11-12'}
    refused = write(admin, 'post', '/api/sales/receipts', {**payment, 'deposit_account_id': bank})
    assert refused.status_code == 422 and 'reference is required' in refused.text

    photo = write(admin, 'post', '/api/expense-images', {'filename': 'fictional-slip.png',
                                                        'base64': base64.b64encode(png()).decode()}).json()
    draft = write(admin, 'post', '/api/sales/receipts', {**payment, 'deposit_account_id': cash,
                                                        'note': '  Handed over at site  ', 'receipt_ids': [photo['id']]})
    assert draft.status_code == 200, draft.text
    saved = write(admin, 'post', f"/api/tickets/{draft.json()['ticket_id']}/approve-and-save", APPROVE)
    assert saved.status_code == 200, saved.text
    [row] = admin.get(f'/api/sales/clients/{client}/statement').json()['payments']
    assert row['reference'] == 'Cash' and row['note'] == 'Handed over at site'
    assert [f['filename'] for f in row['attachments']] == ['fictional-slip.png']
    assert admin.get(f"/api/expense-images/{photo['id']}").status_code == 200


def test_upgrade_adds_the_receipt_note(tmp_path, monkeypatch):
    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    with isolated_engine(tmp_path, 'receipt_note') as engine:
        apply_migrations(engine)
        with engine.begin() as conn:
            conn.execute(text('ALTER TABLE sales_receipts DROP COLUMN note'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version>=116'))
        apply_migrations(engine)
        apply_migrations(engine)
        assert 'note' in {c['name'] for c in inspect(engine).get_columns('sales_receipts')}
        assert {c.name for c in Base.metadata.tables['sales_receipts'].columns} == {
            c['name'] for c in inspect(engine).get_columns('sales_receipts')}
