"""PR C round 3: more screen-versus-chat parity (project and leave), scripted model, fictional data only."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import func, select

from studioos.db import ApprovalTicketItem, Project, SessionLocal
from studioos.work_mgmt_models import LeaveRequest
from tests.conftest import write
from tests.test_agent_work_notes import _text, _tool, drafts, model  # noqa: F401
from tests.test_people_leave import Y, ask, decide, monday, team  # noqa: F401
from tests.test_data_workspace import world  # noqa: F401


def _call(name, args, call_id='c1'):
    return {'content': [{'type': 'tool_use', 'id': call_id, 'name': name, 'input': args}]}


def test_leave_through_the_screen_and_through_chat_saves_the_same_record(admin, team, model, drafts):  # noqa: F811
    site, manager = team['site'], team['manager']
    replies, _ = model
    a, b = monday(Y, 3), monday(Y, 5)

    screen = ask(site, 'Casual', a, a + dt.timedelta(days=1), reason='Fictional family function')
    assert screen.status_code == 200, screen.text

    replies.append(_call('open_form', {'forms': ['people_leave_draft']}, 'o1'))
    replies.append(_call('propose_people_leave_draft', {
        'operation': 'request_leave', 'leave_type': 'Casual', 'from_date': b.isoformat(),
        'to_date': (b + dt.timedelta(days=1)).isoformat(), 'reason': 'Fictional family function'}, 'p1'))
    replies.append(_text('Leave drafted for approval.'))
    r = write(site, 'post', '/api/chat', {'message': 'I need two days casual leave'})
    assert r.status_code == 200, r.text
    item_id = r.json().get('item_id')
    assert item_id, r.json()
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, item_id).ticket_id
        pending_after_draft = db.scalars(select(LeaveRequest).where(LeaveRequest.from_date == b.isoformat())).all()
    for row in pending_after_draft:
        assert row.status != 'approved'                     # a draft never counts as granted leave

    assert decide(manager, screen.json()['ticket_id']).status_code == 200
    assert decide(manager, ticket_id).status_code == 200
    with SessionLocal() as db:
        rows = db.scalars(select(LeaveRequest).where(LeaveRequest.user_id == team['site_id']).order_by(LeaveRequest.from_date)).all()
        assert len(rows) == 2
        shape = [(r.status, r.leave_type, r.kind, r.reviewed_by, r.reason, r.half_day,
                  (dt.date.fromisoformat(r.to_date) - dt.date.fromisoformat(r.from_date)).days) for r in rows]
        assert shape[0] == shape[1], shape
    # Repeating the approval does not add leave.
    decide(manager, ticket_id)
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(LeaveRequest).where(LeaveRequest.user_id == team['site_id'])) == 2


def test_project_through_the_screen_and_through_chat_saves_the_same_record(admin, world, model, drafts):  # noqa: F811
    replies, _ = model

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
        assert r.status_code == 200, r.text

    screen = write(admin, 'post', '/api/projects', {'name': 'Fictional Screen Parity House', 'location': 'Fictional Lane 1',
                                                   'stage': ''})
    assert screen.status_code == 200, screen.text
    approve(screen.json()['ticket_id'])

    replies.append(_call('open_form', {'forms': ['project_and_work_manage']}, 'o1'))
    replies.append(_call('propose_project_and_work_manage', {
        'operation': 'create_project', 'name': 'Fictional Chat Parity House', 'location': 'Fictional Lane 1'}, 'p1'))
    replies.append(_text('Project drafted for approval.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Create a project Fictional Chat Parity House at Fictional Lane 1'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id'), r.json()
    with SessionLocal() as db:
        assert db.scalar(select(Project).where(Project.name == 'Fictional Chat Parity House')) is None   # not before approval
        ticket_id = db.get(ApprovalTicketItem, r.json()['item_id']).ticket_id
    approve(ticket_id)
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate']})
    assert again.status_code == 409, again.text              # a repeated approval is refused: "Already saved"
    cols = ('location', 'stage', 'company_id', 'client_id')
    with SessionLocal() as db:
        a = db.scalar(select(Project).where(Project.name == 'Fictional Screen Parity House'))
        rows = db.scalars(select(Project).where(Project.name == 'Fictional Chat Parity House')).all()
        assert len(rows) == 1
        assert {c: getattr(a, c) for c in cols} == {c: getattr(rows[0], c) for c in cols}


def _financial_snapshot(header, line, foreign_key, number):
    from studioos.db import GLLine
    with SessionLocal() as db:
        row = db.scalars(select(header).where(header.invoice_number == number)).one_or_none()
        if row is None:
            return None

        def fields(record, excluded):
            return {col.key: getattr(record, col.key) for col in record.__table__.columns if col.key not in excluded}

        lines = db.scalars(select(line).where(getattr(line, foreign_key) == row.id).order_by(line.id)).all()
        journal = db.scalars(select(GLLine).where(GLLine.journal_id == row.journal_id)).all()
        assert lines and journal
        assert sum(x.amount_paise if x.side == 'debit' else -x.amount_paise for x in journal) == 0
        return (fields(row, {'id', 'ticket_id', 'invoice_number', 'journal_id', 'created_at'}),
                [fields(x, {'id', foreign_key}) for x in lines],
                sorted((x.account_id, x.side, x.amount_paise, x.project_id or 0) for x in journal))


def _compare_finance(admin, model, route, form, data, header, line, foreign_key):
    from studioos.db import GLJournal

    def count():
        with SessionLocal() as db:
            return db.scalar(select(func.count()).select_from(GLJournal))

    def saved(number):
        return _financial_snapshot(header, line, foreign_key, number)

    def approve(ticket_id):
        return write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})

    baseline = count()
    screen = write(admin, 'post', route, dict(data, invoice_number='FIX-SCREEN-101'))
    assert screen.status_code == 200, screen.text
    assert saved('FIX-SCREEN-101') is None and count() == baseline
    response = approve(screen.json()['ticket_id'])
    assert response.status_code == 200, response.text
    expected = saved('FIX-SCREEN-101')
    assert expected and count() == baseline + 1
    replies, _ = model
    replies.extend([_call('open_form', {'forms': [form]}, 'open-fixture'),
                    _call('propose_' + form, dict(data, invoice_number='FIX-CHAT-102'), 'propose-fixture'),
                    _text('Review the draft before approving it.')])
    label = 'supplier bill' if form == 'supplier_bill_draft' else 'sales invoice'
    result = write(admin, 'post', '/api/chat', {'message': f'Draft a {label} FIX-CHAT-102 for the fictional project.'})
    assert result.status_code == 200 and result.json().get('item_id'), result.text
    assert saved('FIX-CHAT-102') is None and count() == baseline + 1
    with SessionLocal() as db:
        ticket_id = db.get(ApprovalTicketItem, result.json()['item_id']).ticket_id
    response = approve(ticket_id)
    assert response.status_code == 200, response.text
    assert saved('FIX-CHAT-102') == expected
    assert approve(ticket_id).status_code == 409
    assert count() == baseline + 2 and saved('FIX-CHAT-102') == expected


def test_supplier_bill_saved_lines_and_journal_match_chat(admin, world, model, drafts, monkeypatch):
    from studioos.db import FinanceDirectBill, FinanceDirectBillLine
    from tests.test_m2_bill_form import _setup_company_and_vendor
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    entity, supplier, first, second, project = _setup_company_and_vendor(admin)
    data = dict(entity_id=entity, supplier_id=supplier, bill_date='2026-11-10', due_date='2026-12-10',
                payment_terms_days=30, amount_paise=150_000, lines=[
                    dict(account_id=first, project_id=project, description='Fictional labour', amount_paise=100_001),
                    dict(account_id=second, project_id=project, description='Fictional tiles', amount_paise=49_999)])
    _compare_finance(admin, model, '/api/books/bills', 'supplier_bill_draft', data,
                     FinanceDirectBill, FinanceDirectBillLine, 'bill_id')


def test_invoice_saved_gst_lines_and_journal_match_chat(admin, world, model, drafts, monkeypatch):
    from studioos.db import SalesInvoice, SalesInvoiceLine
    from tests.test_m2_bill_form import _setup_company_and_vendor
    from tests.test_m3_invoices import _setup_sales_accounts
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    accounts = _setup_sales_accounts(entity)
    data = dict(entity_id=entity, client_id=accounts['client_id'], project_id=project, invoice_date='2026-11-10',
                due_date='2026-11-20', supply_type='intra', ar_account_id=accounts['ar_id'],
                cgst_account_id=accounts['cgst_id'], sgst_account_id=accounts['sgst_id'],
                lines=[dict(income_account_id=accounts['rev_id'], description='Fictional design fee',
                            sac_hsn='998391', quantity=1, rate_paise=100_000, tax_rate_bps=1800)])
    _compare_finance(admin, model, '/api/sales/invoices', 'draft_sales_invoice', data,
                     SalesInvoice, SalesInvoiceLine, 'invoice_id')
