"""Books notices: invoices past due and due soon, supplier bills, payments received, reversals and drafts waiting.
Each email lists every record with its facts for money roles, and never reaches or shows an amount to a site engineer.
Fictional data only; no real email is sent (the emails are composed, not delivered)."""
import datetime as dt
import json
import re

from sqlalchemy import select

from studioos import business_notices as B
from studioos import email_notices
from studioos.books_routes import _today
from studioos.db import GLAccount, NotificationEvent, SalesInvoice, SessionLocal, User
from studioos.security import hash_password
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m2_pay_bills import _create_approved_bill
from tests.test_m3_invoices import _setup_sales_accounts


def _person(db, username, role):
    u = User(username=username, display_name=username.replace('_', ' ').title(), role=role,
             password_hash=hash_password('CobaltTest-Strong92!'), active=True, email=f'{username}@example.test')
    db.add(u)
    db.flush()
    return u


def _people():
    with SessionLocal() as db:
        ids = {r: _person(db, f'fictional_{r}', r).id for r in ('accounts', 'manager', 'site_engineer', 'viewer')}
        db.commit()
    return ids


def _invoice(admin, entity_id, sa, proj_id, number, invoice_date, due_date, rate=100_000, approve=True):
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': number,
        'invoice_date': invoice_date, 'due_date': due_date, 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': rate, 'tax_rate_bps': 1800}]})
    assert r.status_code == 200, r.text
    if approve:
        ok = write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
        assert ok.status_code == 200, ok.text
    return r.json()['ticket_id']


def _events(db, prefix):
    return [e for e in db.scalars(select(NotificationEvent).order_by(NotificationEvent.id)) if e.kind.startswith(prefix)]


def _ld(html):
    found = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    return json.loads(found.group(1))


def test_invoice_notices_list_each_invoice_for_money_roles_only(admin):
    today = _today()
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    late_due = (today - dt.timedelta(days=10)).isoformat()
    soon_due = (today + dt.timedelta(days=2)).isoformat()
    _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-LATE', (today - dt.timedelta(days=40)).isoformat(), late_due)
    _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-SOON', (today - dt.timedelta(days=5)).isoformat(), soon_due)
    _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-LATER', today.isoformat(), (today + dt.timedelta(days=30)).isoformat())
    ids = _people()
    with SessionLocal() as db:
        assert B.invoices_overdue(db, today) >= 1
        assert B.invoices_due_soon(db, today) >= 1
        assert B.invoices_due_soon(db, today) == 0           # once a day
        db.commit()
        late, soon = _events(db, 'inv_late'), _events(db, 'inv_soon')
        for e in late + soon:
            assert db.get(User, e.recipient_id).role in ('admin', 'accounts', 'manager')
            assert not any(c.isdigit() for c in e.title) and '₹' not in e.title
        assert '1 invoice past the due date, ₹1,180 still to collect.' == late[0].body
        assert soon[0].urgency == 'needs_action'

        accounts = db.get(User, ids['accounts'])
        event = next(e for e in late if e.recipient_id == accounts.id)
        subject, text, html, headers = email_notices.compose(event, accounts, db, today=today)
        assert '\nInvoice INV-FIC-LATE to Fictional Residency Client (₹1,180, 10 days late)\n' in text
        assert '\nInvoice INV-FIC-LATE to Fictional Residency Client\n  Client:' in text
        assert '  Client: Fictional Residency Client' in text
        assert f'  Due: {late_due} (10 days late)' in text
        assert '  Amount still to collect: ₹1,180' in text
        assert 'INV-FIC-SOON' not in text and 'INV-FIC-LATER' not in text
        assert 'What to do: Follow up with each client for payment' in text
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'INV-FIC-LATE'))
        assert headers['X-StudioOS-Records'] == f'invoice:{inv_id}' and 'X-StudioOS-Tasks' not in headers
        data = _ld(html)
        about = data['about'][0]
        assert about['@type'] == 'Invoice' and about['paymentDueDate'] == late_due
        assert about['totalPaymentDue'] == {'@type': 'MonetaryAmount', 'currency': 'INR', 'value': 1180.0}
        assert about['customer']['name'] == 'Fictional Residency Client'
        assert data['studioos']['records'][0]['amount'] == '₹1,180'
        assert 'INV-FIC-LATE' in html and '₹1,180' in html

        soon_event = next(e for e in soon if e.recipient_id == accounts.id)
        _, soon_text, _, _ = email_notices.compose(soon_event, accounts, db, today=today)
        assert 'INV-FIC-SOON' in soon_text and '(due in 2 days)' in soon_text and 'INV-FIC-LATE' not in soon_text

        # Even if a Books notice somehow reached a site engineer, the email holds no record and no amount.
        site = db.get(User, ids['site_engineer'])
        _, s_text, s_html, s_headers = email_notices.compose(event, site, db, today=today)
        assert 'INV-FIC' not in s_text + s_html and '₹' not in s_text + s_html
        assert 'X-StudioOS-Records' not in s_headers


def test_a_paid_invoice_drops_out_and_the_payment_is_announced(admin):
    today = _today()
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-PAY', (today - dt.timedelta(days=30)).isoformat(),
             (today - dt.timedelta(days=3)).isoformat())
    ids = _people()
    with SessionLocal() as db:
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'INV-FIC-PAY'))
        bank_id = db.scalars(select(GLAccount.id).where(GLAccount.entity_id == entity_id, GLAccount.kind == 'bank')).first()
        assert B.invoices_overdue(db, today) >= 1
        db.commit()
    rec = write(admin, 'post', '/api/sales/receipts', {
        'invoice_id': inv_id, 'deposit_account_id': bank_id, 'amount_paise': 50_000,
        'receipt_date': today.isoformat(), 'reference': 'NEFT-FIC-1'})
    assert rec.status_code == 200, rec.text
    assert write(admin, 'post', f'/api/tickets/{rec.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200
    with SessionLocal() as db:
        assert B.payments_received(db, today) >= 1
        assert B.payments_received(db, today) == 0
        db.commit()
        got = _events(db, 'receipt')
        assert {db.get(User, e.recipient_id).role for e in got} == {'admin', 'accounts', 'manager'}
        assert got[0].urgency == 'normal' and got[0].body == '₹500 received.'
        accounts = db.get(User, ids['accounts'])
        event = next(e for e in got if e.recipient_id == accounts.id)
        _, text, html, headers = email_notices.compose(event, accounts, db, today=today)
        assert 'Payment from Fictional Residency Client for invoice INV-FIC-PAY' in text
        assert '  Amount received: ₹500' in text and '  Status: part paid' in text
        assert '₹680 still owed on invoice INV-FIC-PAY' in text
        assert headers['X-StudioOS-Records'].startswith('receipt:')
        assert _ld(html)['about'][0]['@type'] == 'MoneyTransfer'

        # The late-invoice email written now shows what is still owed, not what was owed when the notice was raised.
        late = next(e for e in _events(db, 'inv_late') if e.recipient_id == accounts.id)
        _, late_text, _, _ = email_notices.compose(late, accounts, db, today=today)
        assert '  Amount still to collect: ₹680' in late_text


def test_a_reversal_tells_books_people_with_the_reason(admin):
    today = _today()
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-REV', today.isoformat(),
                      (today + dt.timedelta(days=20)).isoformat())
    ids = _people()
    with SessionLocal() as db:
        inv_id = db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == 'INV-FIC-REV'))
    undo = write(admin, 'post', '/api/universal/proposals', {
        'kind': 'sales_reverse_invoice', 'evidence': 'Fictional test',
        'data': {'invoice_id': inv_id, 'reason': 'Fictional invoice raised twice'}})
    assert undo.status_code == 200, undo.text
    assert write(admin, 'post', f'/api/tickets/{undo.json()["ticket_id"]}/approve-and-save',
                 {'confirmed': [], 'note': 'ok'}).status_code == 200
    with SessionLocal() as db:
        assert B.books_reversals(db, today) >= 1
        assert B.books_reversals(db, today) == 0
        db.commit()
        got = _events(db, 'reversal')
        assert {db.get(User, e.recipient_id).role for e in got} == {'admin', 'accounts'}
        accounts = db.get(User, ids['accounts'])
        event = next(e for e in got if e.recipient_id == accounts.id)
        _, text, _, headers = email_notices.compose(event, accounts, db, today=today)
        assert 'was reversed' in text and '  Note: Reason given: Fictional invoice raised twice' in text
        assert 'What to do: Check the reason' in text
        assert headers['X-StudioOS-Records'].startswith('reversal:')


def test_supplier_bills_due_list_each_bill(admin):
    today = _today()
    entity_id, vendor_id, acc_id, _, proj_id = _setup_company_and_vendor(admin)
    late_due = (today - dt.timedelta(days=5)).isoformat()
    _create_approved_bill(admin, entity_id, vendor_id, acc_id, proj_id, 'FIC-BILL-LATE',
                          (today - dt.timedelta(days=35)).isoformat(), late_due, 30, 70_000)
    _create_approved_bill(admin, entity_id, vendor_id, acc_id, proj_id, 'FIC-BILL-SOON', today.isoformat(),
                          (today + dt.timedelta(days=1)).isoformat(), 1, 30_000)
    ids = _people()
    with SessionLocal() as db:
        assert B.bills_due(db, today) >= 2
        db.commit()
        late = _events(db, 'bill_late')
        assert late[0].urgency == 'urgent' and late[0].body == '1 supplier bill past due, ₹700 owed.'
        for e in late + _events(db, 'bill_soon'):
            assert db.get(User, e.recipient_id).role in ('admin', 'accounts', 'manager')
        manager = db.get(User, ids['manager'])
        event = next(e for e in late if e.recipient_id == manager.id)
        _, text, html, headers = email_notices.compose(event, manager, db, today=today)
        assert 'Bill FIC-BILL-LATE from ' in text and '  Supplier: ' in text
        assert f'  Due: {late_due} (5 days late)' in text and '  Amount still to pay: ₹700' in text
        assert 'FIC-BILL-SOON' not in text
        assert _ld(html)['about'][0]['paymentDueDate'] == late_due
        assert 'provider' in _ld(html)['about'][0]


def test_drafts_waiting_list_each_draft(admin):
    today = _today()
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    ticket = _invoice(admin, entity_id, sa, proj_id, 'INV-FIC-WAIT', today.isoformat(),
                      (today + dt.timedelta(days=20)).isoformat(), approve=False)
    with SessionLocal() as db:
        assert B.approvals(db, today) >= 1
        db.commit()
        admin_user = db.scalars(select(User).where(User.role == 'admin')).first()
        event = next(e for e in _events(db, 'approve_wait') if e.recipient_id == admin_user.id)
        _, text, _, headers = email_notices.compose(event, admin_user, db, today=today)
        assert f'Draft #{ticket}: ' in text and '  Sent by: ' in text and 'waiting (' in text
        assert f'draft:{ticket}' in headers['X-StudioOS-Records']
