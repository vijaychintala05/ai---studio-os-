"""A recurring template drafts one entry per period: the draft carries that period's dates and its own number,
and the template moves on to the next period so it is not drafted (or flagged at month end) again.
The template row itself is never changed: the due period is worked out from the drafts it has made.
Fictional data only."""
from sqlalchemy import select

from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor


def _template(admin, next_run='2026-10-05', cadence='monthly'):
    entity_id, vendor_id, exp_id, _, proj_id = _setup_company_and_vendor(admin)
    tpl = write(admin, 'post', '/api/books/recurring', {
        'entity_id': entity_id, 'entry_kind': 'direct_bill', 'title': 'Fictional studio rent',
        'cadence': cadence, 'next_run_date': next_run,
        'payload_json': {'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': 'FICT-RENT',
                         'bill_date': '2026-09-05', 'due_date': '2026-09-15', 'payment_terms_days': 10, 'amount_paise': 30_000,
                         'lines': [{'account_id': exp_id, 'project_id': proj_id, 'description': 'Rent', 'amount_paise': 30_000}]},
    })
    assert tpl.status_code == 200, tpl.text
    assert write(admin, 'post', f'/api/tickets/{tpl.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200
    [entry] = admin.get(f'/api/books/recurring?entity_id={entity_id}').json()['entries']
    return entry['id']


def _draft_data(ticket_id):
    with SessionLocal() as db:
        return db.scalar(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == ticket_id)).after_data


def test_each_draft_takes_its_period_dates_and_the_template_moves_on(admin):
    entry_id = _template(admin)
    first = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert first.status_code == 200, first.text
    assert first.json()['next_run_date'] == '2026-11-05'
    data = _draft_data(first.json()['ticket_id'])
    assert (data['bill_date'], data['due_date'], data['invoice_number']) == ('2026-10-05', '2026-10-15', 'FICT-RENT-2026-10')
    assert write(admin, 'post', f'/api/tickets/{first.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200
    listed = admin.get('/api/books/recurring').json()['entries']
    assert [e['next_run_date'] for e in listed if e['id'] == entry_id] == ['2026-11-05']
    second = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert second.status_code == 200, second.text      # its own number, so no duplicate-bill refusal
    assert _draft_data(second.json()['ticket_id'])['invoice_number'] == 'FICT-RENT-2026-11'


def test_a_waiting_draft_holds_its_period_and_a_rejected_one_frees_it(admin):
    entry_id = _template(admin)
    first = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {}).json()
    again = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {}).json()
    assert again['period'] == '2026-11-05' and again['ticket_id'] != first['ticket_id']   # a waiting draft holds its period
    rejected = write(admin, 'post', f'/api/tickets/items/{again["item_id"]}/reject', {'note': 'not yet'})
    assert rejected.status_code == 200, rejected.text
    redo = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {}).json()
    assert redo['period'] == '2026-11-05' and redo['ticket_id'] != again['ticket_id']


def test_month_end_counts_a_drafted_period_as_done(admin):
    entry_id = _template(admin)
    [entry] = [e for e in admin.get('/api/books/recurring').json()['entries'] if e['id'] == entry_id]
    entity_id = entry['entity_id']
    due = lambda: [i for i in admin.get(f'/api/books/month-end?entity_id={entity_id}&year_month=2026-10').json()['items']
                   if i['key'] == 'recurring_due'][0]['status']
    assert due() == 'attention'
    assert write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {}).status_code == 200
    assert due() == 'ok'


def test_month_ends_clamp_and_quarterly_steps_three_months(admin):
    from studioos.books_routes import next_period
    assert next_period('2026-01-31', 'monthly') == '2026-02-28'
    assert next_period('2026-11-30', 'quarterly') == '2027-02-28'
    assert next_period('2028-02-29', 'yearly') == '2029-02-28'
    assert next_period('2026-01-31', 'monthly', 2) == '2026-03-31'
