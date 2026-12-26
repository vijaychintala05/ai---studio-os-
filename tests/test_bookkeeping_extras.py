"""The remaining bookkeeping features: client statement PDF, find by amount or number, month-end checklist, recurring and
bank lines in chat, copy as new, per-document style, files on the details sheet. Fictional data only."""
import pytest
from reportlab import rl_config

from studioos.db import SessionLocal
from studioos.pdf_branding import DOC_KEYS, load_brand
from studioos.pdf_templates import DOCUMENT_TYPES, Look, sample_pdf
from tests.conftest import write
from tests.test_chat_actions import books, links_of, say  # noqa: F401  (the books fixture)
from tests.test_pdf_templates import approve, text_of
from tests.test_v018_time_app import staff


@pytest.fixture(autouse=True)
def _readable_pdfs(monkeypatch):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)


def test_document_keys_match_the_layouts():
    assert set(DOC_KEYS) == {k for k, _, _ in DOCUMENT_TYPES}


# ---- client statement ---------------------------------------------------------------------------------------------

def test_client_statement_pdf_and_chat_link(admin, books):
    client_id = admin.get(f"/api/sales/invoices?entity_id={books['entity']}").json()['invoices'][0]['client_id']
    pdf = admin.get(f"/api/sales/clients/{client_id}/statement.pdf?entity_id={books['entity']}")
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF')
    # Old Contacts links should reach the canonical client exporter after its own access check.
    legacy = admin.get(f'/api/books/parties/{client_id}/statement.pdf', follow_redirects=False)
    assert legacy.status_code == 307
    assert legacy.headers['location'] == f'/api/sales/clients/{client_id}/statement.pdf'
    body = text_of(pdf.content)
    assert 'Client statement' in body and 'INV-CHAT-1' in body and 'Open receivable'.upper() in body.upper()
    assert '1,180.00' in body and 'FICT-CHAT-B1' not in body
    assert admin.get('/api/sales/clients/99999/statement.pdf').status_code == 404
    reply = say(admin, 'open statement for Fictional Residency Client')
    assert links_of(reply) == [{'label': 'Open statement for Fictional Residency Client', 'href': f'/api/sales/clients/{client_id}/statement.pdf', 'kind': 'pdf'}]
    vendor = say(admin, 'open statement for Fictional Tile House')
    assert '/api/books/parties/' in links_of(vendor)[0]['href']
    vendor_pdf = admin.get(links_of(vendor)[0]['href'])
    assert vendor_pdf.status_code == 200 and vendor_pdf.content.startswith(b'%PDF')
    vendor_body = text_of(vendor_pdf.content)
    assert 'Supplier statement' in vendor_body and 'FICT-CHAT-B1' in vendor_body
    assert '700.00' in vendor_body and 'INV-CHAT-1' not in vendor_body
    site, _ = staff(admin, 'ext.stmt.site', 'site_engineer')
    try:
        assert site.get(f'/api/sales/clients/{client_id}/statement.pdf').status_code == 403
        assert site.get(f'/api/books/parties/{client_id}/statement.pdf', follow_redirects=False).status_code == 403
        assert links_of(say(site, 'open statement for Fictional Residency Client')) == []
    finally:
        site.close()


# ---- find by amount or number -------------------------------------------------------------------------------------

def test_search_and_chat_find_by_exact_amount_and_by_number(admin, books):
    hits = admin.get('/api/search?q=1,180').json()['groups']['invoices and bills']
    assert [h['title'] for h in hits] == ['Invoice INV-CHAT-1']
    by_number = admin.get('/api/search?q=chat-b1').json()['groups']['invoices and bills']
    assert by_number[0]['type'] == 'bill' and by_number[0]['title'] == 'Bill FICT-CHAT-B1'
    payment = admin.get('/api/search?q=300').json()['groups']['invoices and bills']
    assert any('FICT-CHAT-PAY1' in h['detail'] for h in payment)
    assert 'invoices and bills' not in admin.get('/api/search?q=99999999').json()['groups']
    reply = say(admin, 'find 1180')
    assert 'INV-CHAT-1' in reply['reply'] and links_of(reply)[0]['href'] == f"/api/sales/invoices/{books['invoice']}/pdf"
    assert 'Nothing matches' in say(admin, 'find 424242')['reply']
    assert 'Found' not in say(admin, 'find invoice INV-CHAT-1')['reply']        # a number is not an amount
    site, _ = staff(admin, 'ext.find.site', 'site_engineer')
    try:
        assert 'invoices and bills' not in site.get('/api/search?q=1180').json()['groups']
        assert 'does not include' in say(site, 'find 1180')['reply']
    finally:
        site.close()


# ---- month-end ----------------------------------------------------------------------------------------------------

def test_month_end_checklist_reads_only_and_follows_roles(admin, books):
    res = admin.get(f"/api/books/month-end?entity_id={books['entity']}&year_month=2026-11").json()
    by_key = {i['key']: i for i in res['items']}
    assert set(by_key) == {'open_requests', 'bank_lines', 'overdue_invoices', 'overdue_bills', 'recurring_due', 'books_balance', 'month_locked',
                           'spending_without_project', 'project_loose_cash'}   # Projects and Cash checks
    assert by_key['overdue_invoices']['status'] == 'attention' and '1 overdue' in by_key['overdue_invoices']['detail']
    assert by_key['books_balance']['status'] == 'ok' and by_key['month_locked']['status'] == 'info'
    assert res['attention'] == sum(1 for i in res['items'] if i['status'] == 'attention')
    assert admin.get(f"/api/books/month-end?entity_id={books['entity']}&year_month=2026-13").status_code == 422
    assert admin.get('/api/books/month-end?entity_id=999&year_month=2026-11').status_code == 404
    reply = say(admin, 'show me the month end checklist for 2026-11')
    assert 'Client invoices past their due date' in reply['reply'] and links_of(reply)[0]['view'] == 'monthend'
    site, _ = staff(admin, 'ext.month.site', 'site_engineer')
    try:
        assert site.get(f"/api/books/month-end?entity_id={books['entity']}&year_month=2026-11").status_code == 403
        assert 'does not include' in say(site, 'month end checklist')['reply']
    finally:
        site.close()


# ---- recurring entries and bank lines in chat --------------------------------------------------------------------------

def test_recurring_entries_in_chat_make_drafts_only(admin, books):
    assert 'No recurring entries' in say(admin, 'show recurring entries')['reply']
    with SessionLocal() as db:
        from studioos.db import FinanceDirectBill
        bill = db.get(FinanceDirectBill, books['bill'])
        vendor_id = bill.supplier_id
        from studioos.db import FinanceDirectBillLine
        line = db.query(FinanceDirectBillLine).filter_by(bill_id=bill.id).first()
        acc, proj = line.account_id, line.project_id
    tpl = write(admin, 'post', '/api/books/recurring', {
        'entity_id': books['entity'], 'entry_kind': 'direct_bill', 'title': 'Monthly Studio Rent', 'cadence': 'monthly',
        'next_run_date': '2026-12-01',
        'payload_json': {'entity_id': books['entity'], 'supplier_id': vendor_id, 'invoice_number': 'RENT-CHAT-01', 'bill_date': '2026-12-01',
                         'due_date': '2026-12-01', 'payment_terms_days': 0, 'amount_paise': 30_000,
                         'lines': [{'account_id': acc, 'project_id': proj, 'description': 'Studio rent', 'amount_paise': 30_000}]}})
    approve(admin, tpl.json()['ticket_id'])
    listed = say(admin, 'show recurring entries')['reply']
    assert 'Monthly Studio Rent' in listed and 'next due 2026-12-01' in listed
    reply = say(admin, 'generate recurring Monthly Studio Rent')
    assert reply.get('item_id') and reply.get('ticket_id') and 'Nothing has been posted' in reply['reply']
    assert 'Which recurring entry' in say(admin, 'generate recurring Nonexistent Thing')['reply']
    site, _ = staff(admin, 'ext.rec.site', 'site_engineer')
    try:
        assert 'does not include' in say(site, 'show recurring entries')['reply']
        assert not say(site, 'generate recurring Monthly Studio Rent').get('item_id')
    finally:
        site.close()


def test_bank_lines_in_chat(admin, books):
    assert 'Every bank statement line is matched' in say(admin, 'show unmatched bank lines')['reply']
    site, _ = staff(admin, 'ext.bank.site', 'site_engineer')
    try:
        assert 'does not include' in say(site, 'show unmatched bank lines')['reply']
    finally:
        site.close()


# ---- copy as new ---------------------------------------------------------------------------------------------------

def test_copy_as_new_gives_a_button_and_the_form_starting_point(admin, books):
    tpl = admin.get(f"/api/books/bills/{books['bill']}/copy-template").json()
    assert tpl['copied_from'] == 'FICT-CHAT-B1' and tpl['entity_id'] == books['entity'] and tpl['lines']
    assert set(tpl['lines'][0]) == {'account_id', 'project_id', 'description', 'amount_paise', 'tax_rate_bps',
                                    'quantity', 'unit_rate_paise', 'item_id'} and 'po_id' not in tpl
    bill = say(admin, 'copy bill FICT-CHAT-B1 as new')
    assert links_of(bill) == [{'label': 'Copy bill FICT-CHAT-B1 as new', 'kind': 'copy', 'what': 'bill', 'id': books['bill']}]
    inv = say(admin, 'duplicate invoice INV-CHAT-1')
    assert links_of(inv)[0] == {'label': 'Copy invoice INV-CHAT-1 as new', 'kind': 'copy', 'what': 'invoice', 'id': books['invoice']}
    assert 'nothing is saved until' in inv['reply'].lower()
    site, _ = staff(admin, 'ext.copy.site', 'site_engineer')
    try:
        assert site.get(f"/api/books/bills/{books['bill']}/copy-template").status_code == 403
        assert links_of(say(site, 'copy bill FICT-CHAT-B1 as new')) == []
    finally:
        site.close()


# ---- per-document style and files ---------------------------------------------------------------------------------------

def test_compact_style_is_chosen_per_document(admin, books):
    docs = admin.get('/api/settings/pdf-branding').json()['documents']
    assert {d['key'] for d in docs} == set(DOC_KEYS) and all(d['style'] == 'standard' for d in docs)
    standard = admin.get(f"/api/sales/invoices/{books['invoice']}/pdf").content
    assert write(admin, 'put', '/api/settings/pdf-branding', {'styles': {'sales_invoice': 'compact'}}).status_code == 200
    compact = admin.get(f"/api/sales/invoices/{books['invoice']}/pdf").content
    assert compact != standard and len(text_of(compact)) != len(text_of(standard))
    other = admin.get(f"/api/books/bills/{books['bill']}/pdf").content                  # other documents are not affected
    assert load_style('supplier_bill') == 'standard'
    assert next(d for d in admin.get('/api/settings/pdf-branding').json()['documents'] if d['key'] == 'sales_invoice')['style'] == 'compact'
    for bad in ({'sales_invoice': 'huge'}, {'not_a_document': 'compact'}):
        assert write(admin, 'put', '/api/settings/pdf-branding', {'styles': bad}).status_code == 422
    assert sample_pdf('sales_invoice', load_brand_dict()).startswith(b'%PDF') and other.startswith(b'%PDF')


def load_style(doc):
    with SessionLocal() as db:
        return (load_brand(db)['styles'] or {}).get(doc, 'standard')


def load_brand_dict():
    with SessionLocal() as db:
        return load_brand(db)


def test_compact_look_is_smaller():
    assert Look({'styles': {'quote': 'compact'}}, doc_type='quote').compact is True
    assert Look({'styles': {'quote': 'compact'}}, doc_type='sales_invoice').compact is False
    assert Look({}, doc_type='quote').compact is False


def test_details_sheet_data_lists_bill_files(admin, books):
    hist = admin.get(f"/api/books/bills/{books['bill']}/payment-history").json()
    assert hist['attachments'] == []
    assert 'attachments' not in admin.get(f"/api/sales/invoices/{books['invoice']}/payment-history").json()


# ---- the chat screen sends these phrases to chat ---------------------------------------------------------------------------

def test_new_phrases_go_to_chat_not_the_report_reader(admin):
    for text in ('find 1180', 'show recurring entries', 'generate recurring Monthly Studio Rent', 'show unmatched bank lines',
                 'month end checklist', 'copy bill B-12 as new', 'open statement for Fictional Residency Client'):
        r = write(admin, 'post', '/api/views/classify', {'message': text})
        assert r.status_code == 200 and r.json()['kind'] == 'entry', (text, r.json())
