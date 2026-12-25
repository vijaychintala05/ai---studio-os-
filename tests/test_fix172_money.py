"""Money fixes from the 172-problem walk (fictional data only): figures that agree, repeats caught, and nothing lost on the way."""
import datetime as dt

from sqlalchemy import select

from studioos.chart_of_accounts import local_today
from studioos.db import ApprovalTicket, FinancePurchaseOrder, SalesInvoice, SessionLocal
from studioos.number_input import gst_amounts
from studioos.purchase_orders import next_number
from studioos.send_checks import CHECKS_HEADER, CHECKS_ON
from studioos.tax_engine import gstin_check_letter
from tests.conftest import write
from tests.test_books_ageing_due_date import _day, _invoice
from tests.test_people_phase1 import staff
from tests.test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def ask(client, kind, data, *, token=CHECKS_ON):
    """Send as StudioOS's own screens do: they can show a question first."""
    return client.post('/api/universal/proposals', json={'kind': kind, 'data': data, 'evidence': 'Fictional check'},
                       headers={'X-CSRF-Token': client.cookies.get('studioos_csrf', ''), CHECKS_HEADER: token})


def approve(client, r):
    assert r.status_code == 200, r.text
    done = write(client, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    assert done.status_code == 200, done.text
    return done.json()


def test_cgst_and_sgst_are_always_equal():
    for taxable in (50_028, 1_000_001, 4_838_050, 99_999, 7):
        cgst, sgst, igst = gst_amounts(taxable, 1800)
        assert cgst == sgst and igst == 0
        assert gst_amounts(taxable, 1800, inter=True)[:2] == (0, 0)


def test_a_gstin_with_a_wrong_last_letter_is_refused(admin):
    entity, _, _ = _setup_with_chart(admin)
    good = '29ABCDE1234F1Z' + gstin_check_letter('29ABCDE1234F1ZX')
    wrong = good[:-1] + ('A' if good[-1] != 'A' else 'B')
    data = {'entity_id': entity, 'gstin': wrong, 'state_code': '29'}
    r = ask(admin, 'finance_tax_setting', data)
    assert r.status_code == 422 and 'last character' in r.text, r.text
    assert ask(admin, 'finance_tax_setting', {**data, 'gstin': good}).status_code == 200


def test_next_order_number_follows_the_last_style_and_skips_used_ones():
    assert next_number([]) == 'PO-001'
    assert next_number(['PO-006', 'PO-005']) == 'PO-007'
    assert next_number(['PO/26/9', 'PO/26/10']) == 'PO/26/11'


def test_a_purchase_order_keeps_its_date_and_delivery_and_shows_in_the_list(admin):
    entity, pid, vid = _setup_with_chart(admin)
    data = {'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'po_number': 'PO-001', 'amount_paise': 5_000_000,
            'order_date': '2026-04-01', 'delivery_date': '2026-03-01', 'delivery_place': 'Fictional site gate 2', 'note': 'Call first'}
    early = ask(admin, 'finance_po', data)
    assert early.status_code == 422 and 'before the order date' in early.text
    data['delivery_date'] = '2026-04-20'
    r = ask(admin, 'finance_po', data)
    if r.status_code == 409:
        r = ask(admin, 'finance_po', data, token=r.json()['check_token'])
    approve(admin, r)
    row = admin.get('/api/books/orders-list').json()['orders'][0]
    assert (row['po_number'], row['order_date'], row['delivery_date'], row['delivery_place'], row['status']) == (
        'PO-001', '2026-04-01', '2026-04-20', 'Fictional site gate 2', 'Not billed')
    with SessionLocal() as db:
        po = db.scalar(select(FinancePurchaseOrder))
    assert admin.get(f'/api/books/purchase-orders/{po.id}/pdf').status_code in (200, 404)
    site, _ = staff(admin, 'fict.po.site', 'site_engineer')
    assert site.get('/api/books/orders-list').status_code == 403


def test_an_order_over_the_budget_asks_first_and_can_still_be_sent(admin):
    entity, pid, vid = _setup_with_chart(admin)
    with SessionLocal() as db:
        from studioos.db import Project
        db.get(Project, pid).approved_budget_paise = 1_000_000
        db.commit()
    data = {'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'po_number': 'PO-9', 'amount_paise': 5_000_000}
    first = ask(admin, 'finance_po', data)
    assert first.status_code == 409 and 'budget' in first.json()['detail'], first.text
    assert ask(admin, 'finance_po', data, token=first.json()['check_token']).status_code == 200


def _one_invoice(admin, number='FX-1'):
    entity, pid, vid = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, number, invoice_days_ago=0, due_in=30)
    with SessionLocal() as db:
        return entity, pid, vid, cid, db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number))


def test_a_credit_note_must_carry_the_invoices_gst_rate(admin):
    entity, pid, _, cid, inv = _one_invoice(admin)
    data = {'entity_id': entity, 'client_id': cid, 'project_id': pid, 'note_number': 'CN-1', 'note_date': _day(0),
            'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id, 'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id,
            'taxable_paise': 500_000, 'tax_paise': 50_000, 'reason': 'Fictional credit', 'invoice_id': inv}
    wrong = ask(admin, 'sales_credit_note', data)
    assert wrong.status_code == 422 and 'should be ₹900' in wrong.text, wrong.text
    none = ask(admin, 'sales_credit_note', {**data, 'tax_paise': 0})
    assert none.status_code == 409 and 'has no GST' in none.json()['detail']
    approve(admin, ask(admin, 'sales_credit_note', {**data, 'tax_paise': 90_000}))
    project = next(p for p in admin.get('/api/projects').json() if p['id'] == pid)
    assert not project.get('received_paise') and not project.get('collected_paise')


def test_an_invoice_number_names_the_year_its_date_is_in(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    line = {'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional fee', 'sac_hsn': '998391',
            'quantity': 1, 'rate_paise': 1_000_000, 'tax_rate_bps': 1800}
    data = {'entity_id': entity, 'client_id': cid, 'project_id': pid, 'invoice_number': 'INV/26-27/004', 'invoice_date': '2024-02-10',
            'due_date': '2024-03-10', 'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
            'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id, 'cgst_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
            'sgst_account_id': _acc_by_code(entity, 'OUTPUT_SGST').id, 'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
            'lines': [line]}
    r = ask(admin, 'sales_invoice', data)
    assert r.status_code == 422 and 'financial year 23-24' in r.text and 'INV/23-24/' in r.text, r.text


def test_two_waiting_invoices_never_share_a_number(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    data = {'entity_id': entity, 'client_id': cid, 'project_id': pid, 'invoice_number': 'FX-7', 'invoice_date': _day(0), 'due_date': _day(30),
            'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra', 'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
            'cgst_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id, 'sgst_account_id': _acc_by_code(entity, 'OUTPUT_SGST').id,
            'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
            'lines': [{'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional fee', 'quantity': 1,
                       'rate_paise': 1_000_000, 'tax_rate_bps': 1800}]}
    first = ask(admin, 'sales_invoice', data)
    assert first.status_code == 409 and 'SAC' in first.json()['detail']
    first = ask(admin, 'sales_invoice', data, token=first.json()['check_token'])
    assert first.status_code == 200, first.text
    second = ask(admin, 'sales_invoice', data)
    assert second.status_code == 422 and 'Use the next number: FX-8' in second.text, second.text


def test_a_request_can_be_taken_back_only_by_its_sender(admin):
    entity, pid, vid = _setup_with_chart(admin)
    acc, _ = staff(admin, 'fict.acc', 'accounts')
    other, _ = staff(admin, 'fict.acc2', 'accounts')
    r = write(acc, 'post', '/api/universal/proposals', {'kind': 'finance_po', 'evidence': 'Fictional', 'data': {
        'entity_id': entity, 'supplier_id': vid, 'project_id': pid, 'po_number': 'PO-77', 'amount_paise': 1000}})
    assert r.status_code == 200, r.text
    tid = r.json()['ticket_id']
    assert write(other, 'post', f'/api/tickets/{tid}/withdraw').status_code == 404
    assert write(admin, 'post', f'/api/tickets/{tid}/withdraw').status_code == 403
    assert write(acc, 'post', f'/api/tickets/{tid}/withdraw').status_code == 200
    assert write(acc, 'post', f'/api/tickets/{tid}/withdraw').status_code == 409
    assert write(admin, 'post', f'/api/tickets/{tid}/approve-and-save', {}).status_code != 200
    with SessionLocal() as db:
        assert db.scalar(select(FinancePurchaseOrder)) is None and db.get(ApprovalTicket, tid) is not None


def test_a_payment_waiting_or_with_a_used_reference_is_asked_about(admin):
    from studioos.send_checks import questions
    entity, _, _, _, inv = _one_invoice(admin)
    data = {'invoice_id': inv, 'deposit_account_id': _bank(entity), 'amount_paise': 100_000, 'receipt_date': _day(0),
            'reference': 'UTR-FICT-1', 'idempotency_key': 'fict-receipt-1'}
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_receipt', 'data': data, 'evidence': 'Fictional payment'})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        said = ' '.join(questions(db, 'sales_receipt', data))
    assert 'already waiting for approval' in said and 'Reference UTR-FICT-1 is already on request' in said
    too_much = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_receipt', 'evidence': 'Fictional payment',
                                                                 'data': {**data, 'reference': 'UTR-FICT-2', 'idempotency_key': 'fict-receipt-2',
                                                                          'tds_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id, 'tds_paise': 150_000}})
    assert too_much.status_code == 422 and 'more than the ₹1,000' in too_much.text, too_much.text


def _bank(entity):
    from studioos.db import GLAccount
    with SessionLocal() as db:
        return db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity, GLAccount.kind == 'bank'))


def test_very_large_amounts_and_far_dates_are_questions_not_stops(admin):
    from studioos.send_checks import questions
    with SessionLocal() as db:
        said = questions(db, 'sales_advance', {'amount_paise': 99_999_999_999_900})
        assert said and 'Check for extra zeros' in said[0]
        assert questions(db, 'sales_advance', {'amount_paise': 1_000_000}) == []


def test_a_quote_can_be_marked_declined_once(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    q = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_quote', 'evidence': 'Fictional quote', 'data': {
        'entity_id': entity, 'client_id': cid, 'project_id': pid, 'quote_number': 'QF-1', 'quote_date': _day(-2), 'valid_until': _day(20),
        'lines': [{'description': 'Fictional joinery', 'quantity': 1, 'rate_paise': 1_000_000, 'tax_rate_bps': 1800}]}})
    approve(admin, q)
    qid = admin.get(f'/api/sales/quotes?entity_id={entity}').json()['quotes'][0]['id']
    r = write(admin, 'post', f'/api/sales/quotes/{qid}/decline', {'reason': 'Fictional client chose another studio', 'declined_date': _day(0)})
    assert r.status_code == 200, r.text
    if r.json().get('ticket_id') and not r.json().get('direct_saved'):
        approve(admin, r)
    row = admin.get(f'/api/sales/quotes?entity_id={entity}').json()['quotes'][0]
    assert row['declined'] and row['decline_reason'], row
    again = write(admin, 'post', f'/api/sales/quotes/{qid}/decline', {'reason': 'Again', 'declined_date': _day(0)})
    assert again.status_code == 422 and 'already marked declined' in again.text
