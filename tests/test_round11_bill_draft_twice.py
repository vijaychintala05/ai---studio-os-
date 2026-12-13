"""Round 11: the same supplier bill entered twice is caught when the second is entered, not at approval.

Before, two drafts of bill FICT-DUP from one supplier could both wait in the Inbox; the second was only refused when
someone approved it. Zoho warns as soon as the number is typed again. A retry of the same form still returns the first
draft, and rejecting the first draft frees the number. Fictional data only."""
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor


def _bill(admin, ids, number, key=None):
    entity_id, vendor_id, exp_id, _, proj_id = ids
    body = {'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': number,
            'bill_date': '2026-11-05', 'due_date': '2026-11-15', 'payment_terms_days': 10, 'amount_paise': 30_000,
            'lines': [{'account_id': exp_id, 'project_id': proj_id, 'description': 'Fictional item', 'amount_paise': 30_000}]}
    if key:
        body['request_key'] = key
    return write(admin, 'post', '/api/books/bills', body)


def test_a_second_draft_of_the_same_bill_is_refused_at_once(admin):
    ids = _setup_company_and_vendor(admin)
    first = _bill(admin, ids, 'FICT-DUP', key='fict-key-1')
    assert first.status_code == 200, first.text
    retry = _bill(admin, ids, 'FICT-DUP', key='fict-key-1')
    assert retry.status_code == 200 and retry.json()['ticket_id'] == first.json()['ticket_id']
    again = _bill(admin, ids, ' fict-dup ', key='fict-key-2')
    assert again.status_code == 422, again.text
    assert again.json()['detail'] == ('Bill FICT-DUP from this supplier is already waiting for approval in the Inbox. '
                                      'Approve or reject that draft first.')
    rejected = write(admin, 'post', f'/api/tickets/items/{first.json()["item_id"]}/reject', {'note': 'entered twice'})
    assert rejected.status_code == 200, rejected.text
    assert _bill(admin, ids, 'FICT-DUP', key='fict-key-3').status_code == 200
