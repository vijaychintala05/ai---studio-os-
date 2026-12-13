"""A client credit note not tied to an invoice still lowers what the client owes, so the client statement must show it
(fictional data only). The ledger credits the client's receivable account the moment the note posts; a statement that
leaves it out tells the client they owe more than the books say."""
from __future__ import annotations

from .test_books_ageing_due_date import _day, _invoice
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def _credit_note(admin, entity, cid, pid, number, taxable, tax, invoice_id=None, note_date='2026-03-20'):
    data = {'entity_id': entity, 'client_id': cid, 'project_id': pid, 'note_number': number,
            'note_date': note_date, 'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
            'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id,
            'tax_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
            'taxable_paise': taxable, 'tax_paise': tax, 'reason': 'Fictional goodwill credit'}
    if invoice_id is not None:   # against an invoice the GST comes off the accounts the invoice charged
        data['invoice_id'] = invoice_id
        del data['tax_account_id']
    return save(admin, propose(admin, 'sales_credit_note', data))


def test_the_client_statement_shows_credit_notes_not_tied_to_an_invoice(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    owed = _invoice(admin, entity, cid, pid, 'CN-STMT-INV', invoice_days_ago=0, due_in=30)
    _credit_note(admin, entity, cid, pid, 'CN-STMT-FREE', 100_000, 18_000)

    statement = admin.get(f'/api/sales/clients/{cid}/statement?entity_id={entity}').json()
    assert statement['receivable_paise'] == owed
    assert statement['unapplied_credit_paise'] == 118_000
    assert [n['note_number'] for n in statement['credit_notes']] == ['CN-STMT-FREE']
    assert statement['credit_notes'][0]['total_paise'] == 118_000
    assert statement['balance_due_paise'] == owed - 118_000

    party = admin.get(f'/api/books/parties/{cid}').json()['client_statement']
    assert party['unapplied_credit_paise'] == 118_000 and party['balance_due_paise'] == owed - 118_000


def test_a_credit_note_tied_to_an_invoice_is_not_counted_twice(admin):
    from sqlalchemy import select

    from studioos.db import SalesInvoice, SessionLocal

    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    owed = _invoice(admin, entity, cid, pid, 'CN-STMT-INV2', invoice_days_ago=0, due_in=30)
    with SessionLocal() as db:
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'CN-STMT-INV2'))
    _credit_note(admin, entity, cid, pid, 'CN-STMT-LINKED', 100_000, 18_000, invoice_id=inv_id,
                 note_date=_day(0))                                  # on or after the invoice it reduces

    statement = admin.get(f'/api/sales/clients/{cid}/statement?entity_id={entity}').json()
    assert statement['receivable_paise'] == owed - 118_000            # already off the invoice
    assert statement['credit_notes'] == [] and statement['unapplied_credit_paise'] == 0
    assert statement['balance_due_paise'] == owed - 118_000


def test_the_statement_pdf_lists_the_credit_note_and_the_balance_after_it(admin, monkeypatch):
    from reportlab import rl_config

    from .test_pdf_templates import text_of

    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)

    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'CN-STMT-PDF', invoice_days_ago=0, due_in=30)
    _credit_note(admin, entity, cid, pid, 'CN-STMT-PDF-1', 100_000, 18_000)
    pdf = admin.get(f'/api/sales/clients/{cid}/statement.pdf?entity_id={entity}')
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
    body = text_of(pdf.content)
    assert 'CN-STMT-PDF-1' in body and 'Balance after credit notes' in body
