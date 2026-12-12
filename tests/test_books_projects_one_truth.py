"""Books and Projects must tell the same story about the same project, client or supplier (BOOKS_PROJECTS_GAPS.md).

Each test makes something in one area and reads it back in the other. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.db import FinancePurchaseOrder, Party, Project, SessionLocal

from .conftest import write
from .test_books_ageing_due_date import _day, _invoice
from .test_v098_universal_accounting import propose as books_propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def ok(admin, ticket_id):
    r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    assert r.status_code == 200, r.text
    return r.json()


def propose(admin, kind, data):
    """A typed business proposal (project, client, supplier, task), as the screens send it."""
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})
    assert r.status_code == 200, r.text
    return r.json()


def books_client(admin, name):
    r = write(admin, 'post', '/api/books/clients', {'name': name, 'gst_treatment': 'unregistered'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        return db.scalar(select(Party.id).where(Party.name == name)), r.json()['ticket_id']


def project_row(admin, pid):
    return next(p for p in admin.get('/api/projects').json() if p['id'] == pid)


def money(admin, pid):
    return admin.get(f'/api/projects/{pid}/page').json()['data']['money']


def bill(admin, entity, vid, pid, number, amount, po_id=None):
    cement = _acc_by_code(entity, 'CEMENT')
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'po_id': po_id,
        'bill_date': _day(0), 'due_date': _day(30), 'payment_terms_days': 30, 'supply_type': 'intra',
        'tds_section': '', 'tds_paise': 0, 'amount_paise': amount,
        'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement',
                   'amount_paise': amount, 'tax_rate_bps': 0}]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])


# E1 ---------------------------------------------------------------------------------------------------------
def test_an_order_billed_through_the_bill_form_is_not_counted_twice(admin):
    entity, pid, vid = _setup_with_chart(admin)
    save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                                    'po_number': 'ONE-PO-1', 'amount_paise': 1_000_000}))
    with SessionLocal() as db:
        po_id = db.scalar(select(FinancePurchaseOrder.id).where(FinancePurchaseOrder.po_number == 'ONE-PO-1'))
    assert money(admin, pid)['committed_paise'] == 1_000_000

    bill(admin, entity, vid, pid, 'ONE-BILL-1', 400_000, po_id=po_id)
    m = money(admin, pid)
    assert (m['cost_to_date_paise'], m['committed_paise'], m['known_costs_paise']) == (400_000, 600_000, 1_000_000)

    bill(admin, entity, vid, pid, 'ONE-BILL-2', 600_000, po_id=po_id)
    m = money(admin, pid)
    assert (m['cost_to_date_paise'], m['committed_paise'], m['known_costs_paise']) == (1_000_000, 0, 1_000_000)
    budgets = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    assert budgets['commitments_paise'] == 0
    accounting = admin.get(f'/api/books/projects/{pid}/accounting').json()
    assert accounting['po_remaining_paise'] == m['committed_paise']


# F1, F2 ------------------------------------------------------------------------------------------------------
def test_a_client_who_owes_money_cannot_be_undone(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid, ticket = books_client(admin, 'Fictional Owing Client')
    _invoice(admin, entity, cid, pid, 'ONE-UNDO-1', invoice_days_ago=0, due_in=30)
    undo = write(admin, 'post', f'/api/tickets/{ticket}/reverse', {'reason': 'Fictional: entered by mistake'})
    assert undo.status_code == 409 and 'sales invoices' in undo.text, undo.text
    assert admin.get(f'/api/books/parties/{cid}').status_code == 200


def test_a_client_with_nothing_linked_can_still_be_undone(admin):
    cid, ticket = books_client(admin, 'Fictional Spare Client')
    undo = write(admin, 'post', f'/api/tickets/{ticket}/reverse', {'reason': 'Fictional: entered by mistake'})
    assert undo.status_code == 200, undo.text
    ok(admin, undo.json()['ticket_id'])
    assert admin.get(f'/api/books/parties/{cid}').status_code == 404


def test_a_project_with_files_or_a_draft_waiting_cannot_be_undone(admin):
    from studioos.db import Document

    made = write(admin, 'post', '/api/projects', {'name': 'Fictional Undo Project', 'budget': ''})
    ok(admin, made.json()['ticket_id'])
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.name == 'Fictional Undo Project'))
        db.add(Document(project_id=pid, name='plan.pdf', relative_path='fictional/undo/plan.pdf'))
        db.commit()
    undo = write(admin, 'post', f'/api/tickets/{made.json()["ticket_id"]}/reverse', {'reason': 'Fictional: entered twice'})
    assert undo.status_code == 409 and 'files' in undo.text, undo.text

    other = write(admin, 'post', '/api/projects', {'name': 'Fictional Draft Project', 'budget': ''})
    ok(admin, other.json()['ticket_id'])
    with SessionLocal() as db:
        pid2 = db.scalar(select(Project.id).where(Project.name == 'Fictional Draft Project'))
    propose(admin, 'update_project', {'id': pid2, 'location': 'Fictional Nagar'})
    undo = write(admin, 'post', f'/api/tickets/{other.json()["ticket_id"]}/reverse', {'reason': 'Fictional: entered twice'})
    assert undo.status_code == 409 and 'drafts waiting' in undo.text, undo.text
