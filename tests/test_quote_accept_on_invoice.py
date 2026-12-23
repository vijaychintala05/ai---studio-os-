"""A quote can be turned into an invoice straight away: approving the invoice also records the client's acceptance.

Before, one sale needed four approvals (quote, accept quote, invoice, payment). The owner asked for one fewer: an
invoice raised from a quote that is not yet accepted now carries the acceptance, which is saved with the invoice on
its date. A quote can still be accepted on its own, for a job billed later or in stages, and then the invoice adds
no second acceptance. Every check the acceptance had (newest version only, no earlier date) still applies.
Fictional data only."""
from studioos.db import SalesQuote, SalesQuoteAcceptance, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _approve(admin, ticket_id):
    return write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'ok'})


def _quote(admin, number='FICT-QT-ACC', quote_date='2026-11-10'):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    base = {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
            'quote_number': number, 'quote_date': quote_date, 'valid_until': '2026-12-10',
            'lines': [{'description': 'Fictional design fee', 'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': 0}]}
    r = write(admin, 'post', '/api/sales/quotes', base)
    assert r.status_code == 200, r.text
    assert _approve(admin, r.json()['ticket_id']).status_code == 200

    def quote_id(version=1):
        with SessionLocal() as db:
            return db.query(SalesQuote.id).filter_by(quote_number=number, version=version).scalar()

    def invoice(qid, number='FICT-INV-ACC', date='2026-11-15'):
        return {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_id': qid,
                'invoice_number': number, 'invoice_date': date, 'due_date': '2026-12-15',
                'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
                'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
                'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
                'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional design fee',
                           'quantity': 1, 'rate_paise': 50_000, 'tax_rate_bps': 0}]}
    return base, quote_id, invoice


def _acceptances(quote_id):
    with SessionLocal() as db:
        return db.query(SalesQuoteAcceptance).filter_by(quote_id=quote_id).all()


def test_approving_an_invoice_from_an_open_quote_also_accepts_the_quote(admin):
    _base, quote_id, invoice = _quote(admin)
    qid = quote_id()
    draft = write(admin, 'post', '/api/sales/invoices', invoice(qid))
    assert draft.status_code == 200, draft.text
    flags = admin.get(f"/api/tickets/{draft.json()['ticket_id']}").json()['items'][0]['flags']
    assert 'Approving this invoice also marks quote FICT-QT-ACC accepted on the invoice date.' in flags
    assert _approve(admin, draft.json()['ticket_id']).status_code == 200
    accepted = _acceptances(qid)
    assert len(accepted) == 1
    assert accepted[0].accepted_date == '2026-11-15' and accepted[0].ticket_id == draft.json()['ticket_id']
    row = next(q for q in admin.get('/api/sales/quotes').json()['quotes'] if q['id'] == qid)
    assert row['accepted'] and row['invoice_number'] == 'FICT-INV-ACC'


def test_a_quote_accepted_on_its_own_gets_no_second_acceptance_from_its_invoice(admin):
    _base, quote_id, invoice = _quote(admin)
    qid = quote_id()
    accept = write(admin, 'post', f'/api/sales/quotes/{qid}/accept', {'accepted_date': '2026-11-12'})
    assert accept.status_code == 200, accept.text
    assert _approve(admin, accept.json()['ticket_id']).status_code == 200
    draft = write(admin, 'post', '/api/sales/invoices', invoice(qid))
    assert draft.status_code == 200, draft.text
    assert not any('accepted' in f for f in admin.get(f"/api/tickets/{draft.json()['ticket_id']}").json()['items'][0]['flags'])
    assert _approve(admin, draft.json()['ticket_id']).status_code == 200
    assert [a.accepted_date for a in _acceptances(qid)] == ['2026-11-12']


def test_quote_accepted_while_the_invoice_waits_is_not_accepted_twice(admin):
    _base, quote_id, invoice = _quote(admin)
    qid = quote_id()
    draft = write(admin, 'post', '/api/sales/invoices', invoice(qid))
    assert draft.status_code == 200, draft.text
    accept = write(admin, 'post', f'/api/sales/quotes/{qid}/accept', {'accepted_date': '2026-11-12'})
    assert _approve(admin, accept.json()['ticket_id']).status_code == 200
    assert _approve(admin, draft.json()['ticket_id']).status_code == 200
    assert [a.accepted_date for a in _acceptances(qid)] == ['2026-11-12']


def test_an_older_version_or_an_earlier_date_is_still_refused(admin):
    base, quote_id, invoice = _quote(admin)
    newer = write(admin, 'post', '/api/sales/quotes', {**base, 'note': 'Revision 2'})
    assert _approve(admin, newer.json()['ticket_id']).status_code == 200
    old = write(admin, 'post', '/api/sales/invoices', invoice(quote_id(1)))
    assert old.status_code == 422 and 'newer version' in old.text
    early = write(admin, 'post', '/api/sales/invoices', invoice(quote_id(2), date='2026-11-01'))
    assert early.status_code == 422 and 'earlier than the quote date' in early.text
    assert _acceptances(quote_id(1)) == [] and _acceptances(quote_id(2)) == []


def test_an_open_quote_offers_turn_into_invoice_and_says_what_approval_does():
    import pathlib
    sales = (pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'sales.js').read_text(encoding='utf-8')
    row = sales[sales.index('// An open quote can go straight to an invoice'):][:1000]
    assert 'data-sales-action="convert"' in row and 'Mark accepted' in row
    assert 'Approving this invoice also marks quote ${esc(quote.quote_number)} accepted on the invoice date.' in sales
