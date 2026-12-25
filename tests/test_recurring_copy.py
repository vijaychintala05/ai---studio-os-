"""A recurring template is made by repeating a saved bill, invoice or journal, so every draft it makes is complete.
Before this, the Tax and recurring form saved only an amount and a note, and Generate Draft could never succeed.
Fictional data only."""
from pathlib import Path

from sqlalchemy import select

from studioos.db import ApprovalTicketItem, FinanceRecurringEntry, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor

APPROVE = {'confirmed': [], 'note': 'ok'}


def _saved_bill(admin):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    bill = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-RENT', 'bill_date': '2026-09-05',
        'due_date': '2026-09-15', 'payment_terms_days': 10, 'amount_paise': 30_000, 'note': 'Fictional rent',
        'lines': [{'account_id': exp_id, 'project_id': proj_id, 'description': 'Rent', 'amount_paise': 30_000}],
    })
    assert bill.status_code == 200, bill.text
    assert write(admin, 'post', f'/api/tickets/{bill.json()["ticket_id"]}/approve-and-save', APPROVE).status_code == 200
    return entity_id


def test_template_copies_a_saved_bill_and_its_drafts_go_through(admin):
    entity_id = _saved_bill(admin)
    sources = admin.get(f'/api/books/recurring/sources?entity_id={entity_id}&entry_kind=direct_bill')
    assert sources.status_code == 200, sources.text
    [src] = sources.json()['sources']
    assert src['label'].startswith('Bill FICT-RENT · 5 Sep 2026')
    assert admin.get(f'/api/books/recurring/sources?entity_id={entity_id}&entry_kind=sales_invoice').json() == {'sources': []}

    tpl = write(admin, 'post', '/api/books/recurring', {
        'entity_id': entity_id, 'entry_kind': 'direct_bill', 'title': 'Fictional studio rent',
        'cadence': 'monthly', 'next_run_date': '2026-10-05', 'copy_from_id': src['id']})
    assert tpl.status_code == 200, tpl.text
    assert write(admin, 'post', f'/api/tickets/{tpl.json()["ticket_id"]}/approve-and-save', APPROVE).status_code == 200
    with SessionLocal() as db:
        entry = db.scalar(select(FinanceRecurringEntry).where(FinanceRecurringEntry.entity_id == entity_id))
        payload = entry.payload_json
    assert payload['invoice_number'] == 'FICT-RENT' and len(payload['lines']) == 1
    assert 'attachment_id' not in payload and 'po_id' not in payload

    draft = write(admin, 'post', f'/api/books/recurring/{entry.id}/generate-draft', {})
    assert draft.status_code == 200, draft.text
    with SessionLocal() as db:
        data = db.scalar(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == draft.json()['ticket_id'])).after_data
    assert (data['bill_date'], data['invoice_number'], data['amount_paise']) == ('2026-10-05', 'FICT-RENT-2026-10', 30_000)
    assert write(admin, 'post', f'/api/tickets/{draft.json()["ticket_id"]}/approve-and-save', APPROVE).status_code == 200


def test_a_template_with_nothing_to_repeat_is_refused(admin):
    entity_id = _saved_bill(admin)
    thin = write(admin, 'post', '/api/books/recurring', {
        'entity_id': entity_id, 'entry_kind': 'direct_bill', 'title': 'Fictional rent', 'next_run_date': '2026-10-05',
        'payload_json': {'entity_id': entity_id, 'amount_paise': 30_000, 'note': 'Rent'}})
    assert thin.status_code == 422 and 'lines to repeat' in thin.text
    wrong = write(admin, 'post', '/api/books/recurring', {
        'entity_id': entity_id, 'entry_kind': 'direct_bill', 'title': 'Fictional rent', 'next_run_date': '2026-10-05',
        'copy_from_id': 999_999})
    assert wrong.status_code == 422 and 'saved entry' in wrong.text


def test_the_form_sends_the_entry_to_copy_and_not_a_bare_amount():
    js = Path('studioos/static/reports.js').read_text()
    form = js[js.index('id="rpRecurringForm"'):js.index('Send repeating entry for approval')]   # the button was 'Send template for approval'
    assert 'name="copy_from_id"' in form and 'name="amount"' not in form
    assert 'copy_from_id: copyFromId' in js and '/api/books/recurring/sources?' in js


def test_an_expense_can_be_repeated_every_month(admin):
    """Rent, internet and the like: copy a saved expense, and each month's draft goes through approval as usual."""
    from tests.test_finance_expense import expense_data
    from tests.test_money_document_dates import draft as propose
    from tests.test_v098_universal_accounting import finance_setup, save
    company = finance_setup(admin)
    posted = save(admin, propose(admin, 'finance_expense', expense_data(admin, company, amount_paise=45_000, date='2026-09-05')).json())
    [src] = admin.get(f'/api/books/recurring/sources?entity_id={company}&entry_kind=expense').json()['sources']
    assert src['id'] == posted['id'] and src['label'].startswith('Expense ')
    tpl = write(admin, 'post', '/api/books/recurring', {'entity_id': company, 'entry_kind': 'expense', 'title': 'Fictional internet',
                'cadence': 'monthly', 'next_run_date': '2026-10-05', 'copy_from_id': src['id']})
    assert tpl.status_code == 200, tpl.text
    assert write(admin, 'post', f'/api/tickets/{tpl.json()["ticket_id"]}/approve-and-save', APPROVE).status_code == 200
    with SessionLocal() as db:
        entry = db.scalar(select(FinanceRecurringEntry).where(FinanceRecurringEntry.entity_id == company))
    made = write(admin, 'post', f'/api/books/recurring/{entry.id}/generate-draft', {})
    assert made.status_code == 200, made.text
    assert write(admin, 'post', f'/api/tickets/{made.json()["ticket_id"]}/approve-and-save', APPROVE).status_code == 200
    rows = admin.get('/api/books/expenses').json()['expenses']
    assert sorted((r['date'], r['amount_paise']) for r in rows) == [('2026-09-05', 45_000), ('2026-10-05', 45_000)]
