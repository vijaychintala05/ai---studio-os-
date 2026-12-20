"""Per-job PDF layouts, the Settings look (logo + brand colour) and the payment-history toggle.

Fictional names and amounts only. PDF text is read straight from the file, so these tests switch off ReportLab's
compression for the length of each test.
"""
import base64
from datetime import timedelta
import io

import pytest
from PIL import Image
from reportlab import rl_config

from studioos.books_routes import _today
from studioos.db import GLAccount, SessionLocal
from studioos.pdf_branding import DEFAULT_BRAND, clean_logo
from studioos.pdf_templates import DOCUMENT_TYPES, document_status, sample_pdf
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m2_pay_bills import _create_approved_bill
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_v018_time_app import staff


@pytest.fixture(autouse=True)
def _readable_pdfs(monkeypatch):
    monkeypatch.setattr(rl_config, 'pageCompression', 0)
    monkeypatch.setattr(rl_config, 'useA85', 0)


def text_of(pdf: bytes) -> str:
    import re
    pdf = re.sub(rb'/ID\s*\[[^\]]*\]|/CreationDate \([^)]*\)|/ModDate \([^)]*\)', b'', pdf)    # random id and timestamps differ every run
    return pdf.replace(b'\\(', b'(').replace(b'\\)', b')').decode('latin-1')


def png_b64(size=(300, 100), colour=(200, 30, 60), fmt='PNG') -> str:
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, fmt)
    return base64.b64encode(buf.getvalue()).decode()


def approve(admin, ticket_id):
    r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert r.status_code == 200, r.text


# ---- layouts -----------------------------------------------------------------------------------------------

def test_every_job_has_its_own_layout():
    seen = {}
    for key, _label, _about in DOCUMENT_TYPES:
        for design in ('a', 'b'):
            pdf = sample_pdf(key, DEFAULT_BRAND, design=design)
            assert pdf.startswith(b'%PDF')
            seen[key, design] = text_of(pdf)
    a = lambda k: seen[k, 'a']
    assert 'Tax invoice' in a('sales_invoice') and 'Balance due' in a('sales_invoice') and 'How to pay'.upper() in a('sales_invoice').upper()
    assert 'Supplier bill' in a('supplier_bill') and 'Net payable to supplier' in a('supplier_bill') and 'Matching check'.upper() in a('supplier_bill').upper()
    assert 'PURCHASE ORDER' in a('purchase_order') and 'Authorised signatory' in a('purchase_order')
    assert 'Payment voucher' in a('payment_voucher') and 'Balance on bill' in a('payment_voucher')
    assert 'Remittance advice' in a('remittance_advice') and 'Please tell us if this does not match' in a('remittance_advice')
    assert 'Supplier statement' in a('vendor_statement') and 'AGEING' in a('vendor_statement').upper()
    assert 'PAYMENT RECEIPT' in a('payment_receipt') and 'Thank you for your payment' in a('payment_receipt')
    assert 'Credit note' in a('credit_note') and 'Total credited' in a('credit_note') and 'Balance due after this credit' in a('credit_note')
    assert 'Service quotation' in a('quote') and 'Client acceptance'.upper() in a('quote').upper()
    assert 'Client statement' in a('client_statement') and 'PAST DUE' in a('client_statement')
    # Design B is a genuinely different layout for every document that has one
    for key, _l, _a in DOCUMENT_TYPES:
        if key in ('payment_voucher', 'remittance_advice'):
            assert seen[key, 'a'] == seen[key, 'b']
        else:
            assert seen[key, 'a'] != seen[key, 'b'], key
    assert 'Payment received' in seen['payment_receipt', 'b'] and 'Supplier reconciliation' in seen['vendor_statement', 'b']
    assert 'Statement of account' in seen['client_statement', 'b'] and 'Scope of work'.upper() in seen['quote', 'b'].upper()


def test_money_uses_indian_grouping_with_two_decimals():
    from studioos.pdf_templates import num, rs
    assert num(1_50_00_000_00) == '1,50,00,000.00' and num(12345678) == '1,23,456.78' and num(5) == '0.05'
    assert num(-500000) == '-5,000.00' and rs(1500000_00) == 'Rs. 15,00,000.00'
    assert 'Rs. 31,100.00' in text_of(sample_pdf('sales_invoice', DEFAULT_BRAND))


def test_design_choice_and_bank_details_are_used():
    brand = {**DEFAULT_BRAND, 'designs': {'sales_invoice': 'b'}, 'bank_details': 'Pay to Fictional Bank 0000'}
    chosen = text_of(sample_pdf('sales_invoice', brand))
    assert 'TAX INVOICE' in chosen.upper() and 'Fictional Bank 0000' in chosen
    assert chosen == text_of(sample_pdf('sales_invoice', {**brand, 'designs': {}}, design='b'))      # preview override matches
    assert chosen != text_of(sample_pdf('sales_invoice', {**brand, 'designs': {}}))


def test_long_documents_flow_onto_more_pages_with_page_numbers():
    from studioos.pdf_templates import render_invoice, Look
    from studioos.pdf_templates import sample_data
    d = sample_data('sales_invoice')
    d['lines'] = [dict(d['lines'][0], description=f'Item {i}') for i in range(70)]
    for design in ('a', 'b'):
        body = text_of(render_invoice(d, Look(DEFAULT_BRAND, 'X', '', 'sales_invoice', design=design)))
        assert body.count('/Type /Page\n') >= 2 or body.count('/Type /Page ') >= 2
        assert 'Page 1 of' in body and 'Page 2 of' in body


def test_brand_colour_company_block_and_footer_reach_the_pdf():
    brand = {**DEFAULT_BRAND, 'colour': '#C81E3C', 'display_name': 'Fictional Studio LLP', 'address': '1 Sample Road',
             'footer': 'Thank you for your business', 'logo_png_base64': clean_logo(png_b64())}
    pdf = sample_pdf('sales_invoice', brand)
    body = text_of(pdf)
    assert 'Fictional Studio LLP' in body and '1 Sample Road' in body and 'Thank you for your business' in body
    assert '.784314 .117647 .235294 rg' in body       # #C81E3C as a PDF colour
    assert '/Subtype /Image' in body                   # the logo
    assert '/Subtype /Image' not in text_of(sample_pdf('sales_invoice', DEFAULT_BRAND))


def test_payment_history_block_lists_part_payments_only_when_asked():
    for design in ('a', 'b'):
        plain = text_of(sample_pdf('sales_invoice', DEFAULT_BRAND, design=design))
        with_pay = text_of(sample_pdf('sales_invoice', DEFAULT_BRAND, with_payments=True, design=design))
        assert 'Payments recorded'.upper() not in plain.upper().replace('PAYMENTS RECORDED  ', '') or 'REC-051' not in plain
        assert 'REC-051' not in plain and 'REC-051' in with_pay


def test_pale_brand_colours_keep_readable_headings():
    from studioos.pdf_templates import Look
    pale, dark = Look({'colour': '#F4D03F'}), Look({'colour': '#0F766E'})
    assert pale.text.red < pale.colour.red and pale.text.green < 0.6        # darkened for text on white
    assert dark.text.red == dark.colour.red                                 # dark colours are used as they are
    assert pale.on_colour.red < 0.2 and dark.on_colour.red == 1             # table header text flips to dark / white


def test_status_words():
    from datetime import date
    today = date(2026, 6, 1)
    assert document_status(1000, 0, '2026-01-01', today=today) == 'PAID'
    assert document_status(1000, 400, '2026-07-01', today=today) == 'PART PAID'
    assert document_status(1000, 1000, '2026-07-01', today=today) == 'UNPAID'
    assert document_status(1000, 400, '2026-05-01', today=today) == 'OVERDUE'
    assert document_status(1000, 0, '2026-05-01', reversed_=True, today=today) == 'VOID'


def test_logo_is_checked_and_redrawn():
    out = clean_logo(png_b64((1200, 600), fmt='PNG'))
    with Image.open(io.BytesIO(base64.b64decode(out))) as img:
        assert img.format == 'PNG' and max(img.size) <= 400
    assert clean_logo(png_b64(fmt='JPEG'))                       # JPG is accepted and stored as PNG
    assert clean_logo('') == ''
    for bad in (base64.b64encode(b'<svg onload=alert(1)>').decode(), 'not base64 !!', base64.b64encode(b'x' * 400_000).decode()):
        with pytest.raises(ValueError):
            clean_logo(bad)


# ---- Settings routes ---------------------------------------------------------------------------------------

def test_settings_save_read_preview_and_permissions(admin):
    first = admin.get('/api/settings/pdf-branding').json()
    assert first['colour'] == '#1E293B' and first['has_logo'] is False and len(first['documents']) == 10

    saved = write(admin, 'put', '/api/settings/pdf-branding', {
        'display_name': 'Fictional Studio LLP', 'colour': '#0f766e', 'footer': 'Fictional footer',
        'logo_png_base64': 'data:image/png;base64,' + png_b64(), 'show_payments_default': True})
    assert saved.status_code == 200, saved.text
    got = admin.get('/api/settings/pdf-branding').json()
    assert got['colour'] == '#0F766E' and got['has_logo'] and got['show_payments_default'] is True
    assert got['display_name'] == 'Fictional Studio LLP'

    sample = admin.get('/api/settings/pdf-branding/preview.pdf?doc=supplier_bill&payments=true')
    assert sample.status_code == 200 and sample.content.startswith(b'%PDF')
    assert 'Fictional Studio LLP' in text_of(sample.content)
    assert admin.get('/api/settings/pdf-branding/preview.pdf?doc=nope').status_code == 404

    # one field at a time: the others stay
    write(admin, 'put', '/api/settings/pdf-branding', {'footer': 'Second footer'})
    again = admin.get('/api/settings/pdf-branding').json()
    assert again['footer'] == 'Second footer' and again['colour'] == '#0F766E' and again['has_logo']
    # removing the logo
    write(admin, 'put', '/api/settings/pdf-branding', {'logo_png_base64': ''})
    assert admin.get('/api/settings/pdf-branding').json()['has_logo'] is False


def test_settings_reject_bad_input_and_outsiders(admin):
    for body in ({'colour': 'red'}, {'colour': '#12'}, {'logo_png_base64': 'AAAA'}, {'unknown_field': 1}):
        assert write(admin, 'put', '/api/settings/pdf-branding', body).status_code == 422, body
    site, _ = staff(admin, 'site.pdfbrand', 'site_engineer')
    try:
        assert site.get('/api/settings/pdf-branding').status_code == 403
        assert write(site, 'put', '/api/settings/pdf-branding', {'colour': '#112233'}).status_code == 403
        assert site.get('/api/settings/pdf-branding/preview.pdf').status_code == 403
    finally:
        site.close()


def test_saving_the_look_is_audited(admin):
    write(admin, 'put', '/api/settings/pdf-branding', {'colour': '#112233'})
    from sqlalchemy import select
    from studioos.db import Audit
    with SessionLocal() as db:
        rows = db.scalars(select(Audit).where(Audit.entity_type == 'setting')).all()
        assert any('how PDFs look' in r.description and r.actor == 'admin' for r in rows)


# ---- supplier bill: partial payments -----------------------------------------------------------------------

def _bill_with_two_part_payments(admin):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    today = _today().isoformat()
    _create_approved_bill(admin, entity_id, vendor_id, acc1, proj_id, 'FICT-HIST-1', today, today, 0, 100_000)
    due = admin.get('/api/books/bills-due').json()
    bill = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]
    paying_id = due['paying_accounts'][str(entity_id)][0]['id']
    for ref, amount in (('FICT-PART-A', 30_000), ('FICT-PART-B', 20_000)):
        r = write(admin, 'post', '/api/books/pay-selected', {
            'entity_id': entity_id, 'paid_through_id': paying_id, 'payment_date': today, 'payment_reference': ref,
            'items': [{'kind': 'direct_bill', 'bill_id': bill['bill_id'], 'amount_paise': amount}]})
        assert r.status_code == 200, r.text
        approve(admin, r.json()['ticket_id'])
    return bill['bill_id'], vendor_id


def test_bill_payment_history_counts_part_payments_and_toggles_in_the_pdf(admin):
    bill_id, vendor_id = _bill_with_two_part_payments(admin)
    hist = admin.get(f'/api/books/bills/{bill_id}/payment-history').json()
    assert hist['payment_count'] == 2 and hist['part_payment_count'] == 2
    assert hist['settled_paise'] == 50_000 and hist['owed_paise'] == 50_000 and hist['total_paise'] == 100_000
    assert [r['reference'] for r in hist['rows']] == ['FICT-PART-A', 'FICT-PART-B']
    # what the details sheet needs to record another payment and to tell the vendor
    assert hist['accounts'] and all({'id', 'name'} <= set(a) for a in hist['accounts']) and hist['today']
    assert 'FICT-HIST-1' in hist['share']['message'] and 'balance is Rs. 500.00' in hist['share']['message']
    assert hist['share']['subject'].endswith('FICT-HIST-1')

    off = text_of(admin.get(f'/api/books/bills/{bill_id}/pdf').content)
    assert 'FICT-PART-A' not in off and 'PART PAID' in off and 'BALANCE PAYABLE' in off
    on = text_of(admin.get(f'/api/books/bills/{bill_id}/pdf?payments=true').content)
    assert 'FICT-PART-A' in on and 'FICT-PART-B' in on and 'PAYMENTS RECORDED' in on.upper()
    assert 'FICT-PART-A' not in text_of(admin.get(f'/api/books/bills/{bill_id}/pdf?payments=false').content)

    # the Settings default applies when the link says nothing
    write(admin, 'put', '/api/settings/pdf-branding', {'show_payments_default': True})
    assert 'FICT-PART-A' in text_of(admin.get(f'/api/books/bills/{bill_id}/pdf').content)
    assert admin.get(f'/api/books/bills/{bill_id}/payment-history').json()['show_by_default'] is True

    # the voucher says where the bill stands after that payment
    pays = admin.get(f'/api/books/parties/{vendor_id}').json()['payments']
    one = next(p for p in pays if p['reference'] == 'FICT-PART-B')
    voucher = text_of(admin.get(f"/api/books/payments/{one['id']}/pdf").content)
    assert 'Payment voucher' in voucher and 'Balance on bill' in voucher and 'Journal entry'.upper() in voucher.upper()
    letter = admin.get(f"/api/books/payments/{one['id']}/remittance.pdf")
    assert letter.status_code == 200 and letter.content.startswith(b'%PDF')
    letter = text_of(letter.content)
    assert 'Remittance advice' in letter and 'FICT-PART-B' in letter and 'Journal' not in letter and 'Approval ticket' not in letter
    assert admin.get('/api/books/payments/99999/remittance.pdf').status_code == 404


def test_a_reversed_payment_stays_visible_but_is_not_counted(admin):
    bill_id, vendor_id = _bill_with_two_part_payments(admin)
    pays = admin.get(f'/api/books/parties/{vendor_id}').json()['payments']
    row = next(p for p in pays if p['reference'] == 'FICT-PART-B')
    draft = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_direct_bill_payment', 'evidence': 'Fictional mistake',
        'data': {'payment_id': row['id'], 'reason': 'Fictional mistake'}})
    assert draft.status_code == 200, draft.text
    approve(admin, draft.json()['ticket_id'])
    hist = admin.get(f'/api/books/bills/{bill_id}/payment-history').json()
    assert hist['payment_count'] == 1 and hist['reversed_count'] == 1 and hist['owed_paise'] == 70_000
    assert any(r['reversed'] for r in hist['rows'])
    body = text_of(admin.get(f'/api/books/bills/{bill_id}/pdf?payments=true').content)
    assert '(Reversed)' in body


def test_bill_history_respects_project_access(admin):
    bill_id, _ = _bill_with_two_part_payments(admin)
    site, _ = staff(admin, 'site.pdfhist', 'site_engineer')
    try:
        assert site.get(f'/api/books/bills/{bill_id}/payment-history').status_code == 403
        assert site.get(f'/api/books/bills/{bill_id}/pdf?payments=true').status_code == 403
    finally:
        site.close()


# ---- sales invoice: partial receipts -----------------------------------------------------------------------

def test_invoice_history_counts_receipts_and_tds(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        tds = GLAccount(entity_id=entity_id, code='1210', name='TDS Receivable', kind='asset', active=True, posting_allowed=True)
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        db.add(tds)
        db.commit()
        tds_id, bank_id = tds.id, bank.id
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': 'INV-HIST-1',
        # Due 30 days from today, so the PDF keeps saying PART PAID instead of turning OVERDUE as the calendar moves.
        'invoice_date': '2026-11-10', 'due_date': (_today() + timedelta(days=30)).isoformat(), 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    approve(admin, r.json()['ticket_id'])
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    for ref, amount, tds_amt in (('NEFT-HIST-A', 40_000, 0), ('NEFT-HIST-B', 30_000, 10_000)):
        rec = write(admin, 'post', '/api/sales/receipts', {
            'invoice_id': inv_id, 'deposit_account_id': bank_id, 'tds_account_id': tds_id, 'amount_paise': amount,
            'tds_paise': tds_amt, 'receipt_date': '2026-11-12', 'reference': ref})
        assert rec.status_code == 200, rec.text
        approve(admin, rec.json()['ticket_id'])

    hist = admin.get(f'/api/sales/invoices/{inv_id}/payment-history').json()
    assert hist['accounts'] and hist['entity_id'] == entity_id
    assert 'INV-HIST-1' in hist['share']['message'] and 'balance of Rs. 380.00' in hist['share']['message']
    assert hist['payment_count'] == 2 and hist['part_payment_count'] == 2
    assert hist['settled_paise'] == 80_000 and hist['owed_paise'] == 38_000 and hist['total_paise'] == 118_000
    assert sorted(r['kind'] for r in hist['rows']) == ['payment', 'payment', 'tds']

    off = text_of(admin.get(f'/api/sales/invoices/{inv_id}/pdf').content)
    assert 'NEFT-HIST-A' not in off and 'Payments and credits' in off and 'PART PAID' in off
    on = text_of(admin.get(f'/api/sales/invoices/{inv_id}/pdf?payments=true').content)
    assert 'NEFT-HIST-A' in on and 'NEFT-HIST-B' in on and 'TDS withheld by client' in on
    first_receipt = next(r for r in hist['rows'] if r['kind'] == 'payment')
    receipt = admin.get(f"/api/sales/receipts/{first_receipt['id']}/pdf")
    assert receipt.status_code == 200 and receipt.content.startswith(b'%PDF')
    body = text_of(receipt.content)
    assert 'PAYMENT RECEIPT' in body and 'NEFT-HIST-A' in body and 'Balance due' in body
    assert admin.get('/api/sales/receipts/99999/pdf').status_code == 404


def test_share_links_only_appear_with_a_phone_or_email():
    from studioos.bookkeeping_share import compose_message, share_block
    from studioos.db import Party
    subject, body = compose_message('invoice', party='Fictional Client', company='Fictional Studio', number='INV-9',
                                    total=118_000, owed=0, due_date='2026-12-10')
    assert 'fully paid' in body
    both = share_block(Party(name='Fictional Client', phone='9876500002', email='client@example.test'), subject, body)
    assert both['whatsapp_url'].startswith('https://wa.me/919876500002?text=') and both['email_url'].startswith('mailto:client%40example.test?subject=')
    none = share_block(Party(name='No Contact', phone='123', email=''), subject, body)
    assert none['whatsapp_url'] == '' and none['email_url'] == ''
    assert share_block(None, subject, body)['party_name'] == ''


def test_quote_and_credit_note_pdfs_and_overdue_reminder_wording(admin):
    from studioos.db import Party
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    q = write(admin, 'post', '/api/sales/quotes', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'quote_number': 'QT-PDF-1',
        'quote_date': '2026-11-10', 'valid_until': '2026-12-10', 'note': 'Fictional terms',
        'lines': [{'description': 'Interior design', 'sac_hsn': '998391', 'quantity': 2, 'rate_paise': 500_000, 'tax_rate_bps': 1800}]})
    assert q.status_code == 200, q.text
    approve(admin, q.json()['ticket_id'])
    quote_id = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'][0]['id']
    body = text_of(admin.get(f'/api/sales/quotes/{quote_id}/pdf').content)
    assert 'Service quotation' in body and 'QT-PDF-1 Rev 1' in body and 'Fictional terms' in body and 'ACCEPTED' not in body
    acc = write(admin, 'post', f'/api/sales/quotes/{quote_id}/accept', {'accepted_date': '2026-11-12', 'note': 'ok'})
    approve(admin, acc.json()['ticket_id'])
    assert 'ACCEPTED' in text_of(admin.get(f'/api/sales/quotes/{quote_id}/pdf').content)
    assert admin.get('/api/sales/quotes/99999/pdf').status_code == 404

    cn = write(admin, 'post', '/api/sales/credit-notes', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'note_number': 'CN-PDF-1',
        'note_date': '2026-11-19', 'ar_account_id': sa['ar_id'], 'income_account_id': sa['rev_id'],
        'tax_account_id': sa['cgst_id'], 'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional scope discount'})
    assert cn.status_code == 200, cn.text
    approve(admin, cn.json()['ticket_id'])
    from studioos.db import SalesCreditNote
    with SessionLocal() as db:
        note_id = db.query(SalesCreditNote).first().id
    body = text_of(admin.get(f'/api/sales/credit-notes/{note_id}/pdf').content)
    assert 'Credit note' in body and 'CN-PDF-1' in body and 'Fictional scope discount' in body
    assert admin.get('/api/sales/credit-notes/99999/pdf').status_code == 404

    site, _ = staff(admin, 'site.pdfsales', 'site_engineer')
    try:
        for url in (f'/api/sales/quotes/{quote_id}/pdf', f'/api/sales/credit-notes/{note_id}/pdf', '/api/sales/receipts/1/pdf'):
            assert site.get(url).status_code == 403
    finally:
        site.close()


def test_overdue_invoices_get_reminder_wording():
    from studioos.bookkeeping_share import compose_message
    subject, body = compose_message('invoice', party='Fictional Client', company='Fictional Studio', number='INV-7',
                                    total=118_000, owed=38_000, due_date='2026-11-01', today='2026-11-04')
    assert subject == 'Reminder: invoice INV-7 is 3 days overdue' and 'Rs. 380.00 is still open' in body
    _, upcoming = compose_message('invoice', party='C', company='S', number='INV-8', total=1000, owed=1000,
                                  due_date='2026-12-01', today='2026-11-04')
    assert 'gentle reminder' not in upcoming and 'due on 2026-12-01' in upcoming


def test_settings_save_designs_and_bank_details_and_preview_overrides(admin):
    ok = write(admin, 'put', '/api/settings/pdf-branding', {'designs': {'sales_invoice': 'b', 'quote': 'a'}, 'bank_details': 'Fictional Bank 1234'})
    assert ok.status_code == 200, ok.text
    got = admin.get('/api/settings/pdf-branding').json()
    assert got['designs'] == {'sales_invoice': 'b'} and got['bank_details'] == 'Fictional Bank 1234'
    docs = {d['key']: d for d in got['documents']}
    assert docs['sales_invoice']['design'] == 'b' and docs['quote']['design'] == 'a'
    assert docs['payment_voucher']['designs'] == 1 and docs['remittance_advice']['designs'] == 1 and docs['sales_invoice']['designs'] == 2
    for bad in ({'designs': {'sales_invoice': 'c'}}, {'designs': {'nope': 'a'}}, {'bank_details': 'x' * 301}):
        assert write(admin, 'put', '/api/settings/pdf-branding', bad).status_code == 422
    one = admin.get('/api/settings/pdf-branding/preview.pdf?doc=quote&design=b&style=compact')
    assert one.status_code == 200 and one.content.startswith(b'%PDF')
    assert admin.get('/api/settings/pdf-branding/preview.pdf?doc=quote&design=z').status_code == 422


def test_classic_invoice_only_asks_for_payment_when_money_is_due():
    from studioos.pdf_templates import Look, render_invoice, sample_data
    sample = sample_data('sales_invoice')
    brand = {**DEFAULT_BRAND, 'bank_details': 'Fictional bank payment instructions'}
    look = Look(brand, 'Fictional Studio', '', 'sales_invoice', design='a')
    def body(**updates):
        return text_of(render_invoice({**sample, **updates}, look))
    assert 'HOW TO PAY' in body(owed_paise=12345).upper()
    assert 'Fictional bank payment instructions' in body(owed_paise=12345)
    for settled in [body(owed_paise=0), body(owed_paise=12345, reversed=True)]:
        assert 'HOW TO PAY' not in settled.upper()
        assert 'Fictional bank payment instructions' not in settled
        assert 'Balance due' in settled


def test_preview_of_draft_brand_never_changes_saved_settings(admin):
    path = '/api/settings/pdf-branding'
    saved = admin.get(path).json()
    draft = {'display_name': 'Fictional Preview Studio', 'designs': {'sales_invoice': 'b'},
             'styles': {'sales_invoice': 'compact'}, 'show_payments_default': True}
    response = write(admin, 'post', path + '/preview.pdf?doc=sales_invoice', draft)
    assert response.status_code == 200 and response.content.startswith(b'%PDF')
    assert b'Fictional Preview Studio' in response.content
    assert write(admin, 'post', path + '/preview.pdf', {'colour': 'bad'}).status_code == 422
    assert admin.get(path).json() == saved
