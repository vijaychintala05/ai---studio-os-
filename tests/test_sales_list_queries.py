"""Sales lists: pending drafts are found for the right company, and the invoice list does not run more
queries as invoices pile up. Fictional data only."""
import uuid

from sqlalchemy import select

from studioos.db import ApprovalTicket, ApprovalTicketItem, ChatSession, SessionLocal, User
from tests.conftest import write
from tests.test_bank_file_performance import measure_request
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _draft(entity_id, number):
    with SessionLocal() as db:
        uid = db.scalar(select(User.id).order_by(User.id))
        session = ChatSession(id=f'fictional-{uuid.uuid4().hex}', user_id=uid)
        db.add(session)
        db.flush()
        ticket = ApprovalTicket(session_id=session.id, submitter_id=uid, summary='Fictional sales draft', status='draft')
        db.add(ticket)
        db.flush()
        db.add(ApprovalTicketItem(ticket_id=ticket.id, item_type='sales_invoice', status='pending',
                                  after_data={'entity_id': entity_id, 'invoice_number': number}))
        db.commit()
        return ticket.id


def test_busy_second_company_does_not_hide_this_companys_drafts(admin):
    entity_id, *_ = _setup_company_and_vendor(admin)
    mine = _draft(entity_id, 'FICT-A-1')
    for n in range(35):
        _draft(entity_id + 1000, f'FICT-B-{n}')
    summary = admin.get(f'/api/sales/summary?entity_id={entity_id}&include_details=true')
    assert summary.status_code == 200, summary.text
    drafts = summary.json()['pending_drafts']
    assert [d['ticket_id'] for d in drafts] == [mine]
    assert drafts[0]['number'] == 'FICT-A-1'


def _invoice(admin, entity_id, proj_id, sa, n):
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id,
        'invoice_number': f'FICT-INV-{n}', 'invoice_date': '2026-11-15', 'due_date': '2026-12-15',
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
        'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': f'Fictional design stage {n}', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 10_000, 'tax_rate_bps': 1800},
                  {'income_account_id': sa['rev_id'], 'description': 'Fictional site visit', 'sac_hsn': '998391',
                   'quantity': 2, 'rate_paise': 500, 'tax_rate_bps': 1800}],
    })
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200


def test_invoice_list_query_count_does_not_grow_per_invoice(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _invoice(admin, entity_id, proj_id, sa, 1)
    with measure_request('one invoice') as one:
        first = admin.get(f'/api/sales/invoices?entity_id={entity_id}')
    for n in range(2, 6):
        _invoice(admin, entity_id, proj_id, sa, n)
    with measure_request('five invoices') as five:
        listed = admin.get(f'/api/sales/invoices?entity_id={entity_id}')
    assert first.status_code == 200 and listed.status_code == 200
    assert len(five) == len(one), (len(one), len(five))

    invs = listed.json()['invoices']
    assert [i['invoice_number'] for i in invs] == [f'FICT-INV-{n}' for n in range(5, 0, -1)]
    for inv in invs:
        assert [line['description'] for line in inv['lines']][1] == 'Fictional site visit'
        assert len(inv['lines']) == 2
        assert inv['owed_paise'] == inv['total_paise'] > 0
        assert inv['company_name'] == 'Fictional Interiors Studio' and inv['client_name'] == 'Fictional Residency Client'
