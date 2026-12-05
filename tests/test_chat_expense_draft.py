"""Section B, defects 27 and 75: an expense draft keeps only its description as the note, and a blocking set-up
problem replaces the other questions. Fictional data only."""
from studioos.db import ApprovalTicketItem, SessionLocal
from tests.conftest import write, approved_form


def test_expense_note_keeps_only_the_description(client, admin):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Note Site', 'budget': '10000'})
    write(client, 'post', '/api/chat', {'message': 'Paid ₹ 500 for cement at Fictional Note Site'})
    with SessionLocal() as db:
        notes = [(i.after_data or {}).get('note') for i in db.query(ApprovalTicketItem).filter(
            ApprovalTicketItem.item_type == 'finance_expense').all()]
    assert notes and notes[-1] == 'cement', notes


def test_company_set_up_is_the_only_question_when_it_blocks(client, admin):
    approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Setup Site', 'budget': '10000'})
    r = write(client, 'post', '/api/chat', {'message': 'Paid ₹ 500 for cement at Fictional Setup Site'}).json()
    assert r.get('questions') == ['Set up the company in Books first.'], r.get('questions')
