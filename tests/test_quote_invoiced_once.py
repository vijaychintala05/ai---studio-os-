"""A quote turns into one invoice: two drafts from the same quote can't both post. Fictional data only."""
from studioos.db import SessionLocal, SalesQuote
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _approve(admin, ticket_id):
    return write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'ok'})


def _accepted_quote(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    quote = {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
             'quote_number': 'FICT-QT-ONCE', 'quote_date': '2026-11-10', 'valid_until': '2026-12-10',
             'lines': [{'description': 'Fictional design fee', 'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': 0}]}
    r = write(admin, 'post', '/api/sales/quotes', quote)
    assert _approve(admin, r.json()['ticket_id']).status_code == 200
    with SessionLocal() as db:
        quote_id = db.query(SalesQuote.id).filter_by(quote_number='FICT-QT-ONCE').scalar()
    r = write(admin, 'post', f'/api/sales/quotes/{quote_id}/accept', {'accepted_date': '2026-11-12'})
    assert _approve(admin, r.json()['ticket_id']).status_code == 200

    def invoice(number):
        return {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_id': quote_id,
                'invoice_number': number, 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
                'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
                'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
                'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
                'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee',
                           'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': 0}]}
    return entity_id, invoice


def test_second_draft_from_the_same_quote_is_refused(admin):
    entity_id, invoice = _accepted_quote(admin)
    first = write(admin, 'post', '/api/sales/invoices', invoice('FICT-INV-1'))
    second = write(admin, 'post', '/api/sales/invoices', invoice('FICT-INV-2'))   # made before the first posts
    assert first.status_code == 200 and second.status_code == 200, (first.text, second.text)
    assert _approve(admin, first.json()['ticket_id']).status_code == 200
    late = _approve(admin, second.json()['ticket_id'])
    assert late.status_code == 422 and 'already turned into invoice FICT-INV-1' in late.text
    again = write(admin, 'post', '/api/sales/invoices', invoice('FICT-INV-3'))
    assert again.status_code == 422 and 'already turned into invoice FICT-INV-1' in again.text
    assert len(admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']) == 1


def test_quote_can_be_invoiced_again_after_its_invoice_is_reversed(admin):
    entity_id, invoice = _accepted_quote(admin)
    first = write(admin, 'post', '/api/sales/invoices', invoice('FICT-INV-1'))
    assert _approve(admin, first.json()['ticket_id']).status_code == 200
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    rev = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_reverse_invoice', 'evidence': 'Fictional reversal',
                                                             'data': {'invoice_id': inv_id, 'reason': 'Raised in error'}})
    assert rev.status_code == 200, rev.text
    assert _approve(admin, rev.json()['ticket_id']).status_code == 200
    redo = write(admin, 'post', '/api/sales/invoices', invoice('FICT-INV-2'))
    assert redo.status_code == 200, redo.text
    assert _approve(admin, redo.json()['ticket_id']).status_code == 200
