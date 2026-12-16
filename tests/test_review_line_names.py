"""Fictional ticket names for reviewers. Display metadata must not rewrite the draft."""
from .test_integrity_direct_bills import _bill
from .test_v098_universal_accounting import propose
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart
from studioos.db import Party, Project, SessionLocal


def test_journal_review_identifies_both_accounts_and_allocations(admin):
    entity, project, vendor = _setup_with_chart(admin)
    expense = _acc_by_code(entity, 'CEMENT')
    bank = _acc_by_code(entity, '1000')
    lines = [
        dict(side='debit', account_id=expense.id, amount_paise=70025, project_id=project, supplier_id=vendor),
        dict(side='credit', account_id=bank.id, amount_paise=70025),
    ]
    draft = propose(admin, 'finance_manual_journal', dict(entity_id=entity, entry_date='2026-04-15',
                    reference='QA-JOURNAL', narration='Sample supplies', idempotency_key='fictional-journal', lines=lines))
    item = admin.get(f"/api/tickets/{draft['ticket_id']}").json()['items'][0]
    with SessionLocal() as db:
        assert item['line_names'] == [
            dict(account_id=expense.name, project_id=db.get(Project, project).name,
                 supplier_id=db.get(Party, vendor).name),
            dict(account_id=bank.name),
        ]
    assert item['after']['lines'] == lines


def test_payment_review_identifies_supplier(admin):
    entity, project, vendor = _setup_with_chart(admin)
    bill = _bill(admin, entity, vendor, project, _acc_by_code(entity, 'CEMENT'), number='REVIEW-1')
    draft = propose(admin, 'finance_direct_bill_payment', dict(bill_id=bill,
                    paid_through_id=_acc_by_code(entity, '1000').id, amount_paise=50000,
                    payment_reference='UTR-REVIEW', payment_date='2026-04-15', idempotency_key='pay-review'))
    item = admin.get(f"/api/tickets/{draft['ticket_id']}").json()['items'][0]
    with SessionLocal() as db:
        assert item['payment_supplier'] == db.get(Party, vendor).name


def test_partial_project_review_shows_the_saved_project_identity(admin):
    from .conftest import approved_form, write

    project = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Review Loft', 'location': 'Fictional North Wing',
    }).json()['id']
    response = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'data': {
        'id': project, 'service_type': 'Interior design',
        'contract_status': 'finalised', 'contract_value_paise': 12500065,
    }, 'evidence': 'Fictional project update'})
    assert response.is_success, response.text
    draft = response.json()
    item = admin.get(f"/api/tickets/{draft['ticket_id']}").json()['items'][0]
    assert item['review_details']['project_id'] == 'Fictional Review Loft'
    assert 'missing_project_name' not in item['flags']
    assert 'missing_location' not in item['flags']
    assert item['after']['contract_value_paise'] == 12500065
