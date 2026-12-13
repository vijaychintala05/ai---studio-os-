"""Round 12: an invoice made from a quote can't be dated before the client accepted the quote (fictional data).

Before, the invoice form let any date through, so a slip of the date picker billed a quote days before the client
had said yes, and the sales register, GST return and ageing all counted it from that earlier day.
"""
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

OK = {'confirmed': [], 'note': 'ok'}


def _approve(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", OK).status_code == 200


def test_invoice_from_quote_is_dated_on_or_after_acceptance(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    line = {'description': 'Design consultancy', 'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}
    _approve(admin, write(admin, 'post', '/api/sales/quotes', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_number': 'QT-ACC-1',
        'quote_date': '2026-11-05', 'valid_until': '2026-12-05', 'lines': [line], 'note': ''}))
    quote_id = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'][0]['id']
    _approve(admin, write(admin, 'post', f'/api/sales/quotes/{quote_id}/accept', {'accepted_date': '2026-11-12', 'note': ''}))
    invoice = {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_id': quote_id,
               'invoice_number': 'INV-ACC-1', 'due_date': '2026-12-15', 'supply_type': 'intra',
               'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
               'lines': [{**line, 'income_account_id': sa['rev_id']}]}
    early = write(admin, 'post', '/api/sales/invoices', {**invoice, 'invoice_date': '2026-11-11'})
    assert early.status_code == 422, early.text
    assert early.json()['detail'] == ('The invoice date cannot be earlier than the day quote QT-ACC-1 was accepted '
                                      '(2026-11-12).')
    _approve(admin, write(admin, 'post', '/api/sales/invoices', {**invoice, 'invoice_date': '2026-11-12'}))
