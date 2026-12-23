"""Approved staff hours on a project can be put on its client invoice, once. Fictional data only."""
from studioos.db import SessionLocal, Task
from tests.conftest import write
from tests.test_quote_invoiced_once import _accepted_quote, _approve
from tests.test_v018_time_app import save, staff, workday


def test_approved_hours_are_billed_once_and_free_again_after_a_reversal(admin):
    entity_id, invoice = _accepted_quote(admin)
    data = invoice('FICT-HRS-1')
    pid = data['project_id']
    with SessionLocal() as db:
        task = Task(project_id=pid, title='Fictional drawings')
        db.add(task); db.commit()
        task_id = task.id
    designer, _ = staff(admin, 'designer.fict', 'manager')
    save(admin, admin, 'time_log', {'task_id': task_id, 'work_date': workday(), 'minutes': 150})
    [entry] = admin.get('/api/time/entries').json()

    def waiting():
        return admin.get(f'/api/sales/unbilled-time?project_id={pid}').json()['people']

    assert waiting() == []                                             # only approved time
    save(admin, admin, 'time_submit', {'entry_id': entry['id']})
    save(admin, admin, 'time_approve', {'entry_id': entry['id']})
    [person] = waiting()
    assert (person['hours'], person['entry_ids']) == (2.5, [entry['id']])

    data.pop('quote_id')
    r = write(admin, 'post', '/api/sales/invoices', {**data, 'time_entry_ids': person['entry_ids']})
    assert _approve(admin, r.json()['ticket_id']).status_code == 200, r.text
    assert waiting() == []
    twice = write(admin, 'post', '/api/sales/invoices', {**data, 'invoice_number': 'FICT-HRS-2', 'time_entry_ids': person['entry_ids']})
    assert twice.status_code == 422 and 'already billed' in twice.text

    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    rev = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_reverse_invoice', 'evidence': 'Fictional reversal',
                                                             'data': {'invoice_id': inv_id, 'reason': 'Raised in error'}})
    assert _approve(admin, rev.json()['ticket_id']).status_code == 200
    assert [p['entry_ids'] for p in waiting()] == [[entry['id']]]
    designer.close()
