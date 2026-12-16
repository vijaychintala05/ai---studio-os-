"""PR C round 5: a sales invoice through the regular screen route and through Ask Studio posts the same figures.
Scripted model, fictional data only."""
from sqlalchemy import func, select

from studioos.db import ApprovalTicketItem, GLLine, SalesInvoice, SessionLocal
from tests.conftest import write
from tests.test_agent_work_notes import _text, drafts, model  # noqa: F401
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _call(name, args, call_id='c1'):
    return {'content': [{'type': 'tool_use', 'id': call_id, 'name': name, 'input': args}]}


def _posted(number):
    with SessionLocal() as db:
        inv = db.scalar(select(SalesInvoice).where(SalesInvoice.invoice_number == number))
        assert inv is not None, number
        lines = db.scalars(select(GLLine).where(GLLine.journal_id == inv.journal_id)).all()
        shape = {c: getattr(inv, c) for c in ('entity_id', 'client_id', 'project_id', 'subtotal_paise', 'cgst_paise', 'sgst_paise',
                                              'igst_paise', 'rounding_paise', 'total_paise', 'due_date', 'invoice_date')}
        shape['journal'] = sorted((l.account_id, l.side, l.amount_paise) for l in lines)
        return shape


def test_invoice_through_the_screen_and_through_chat_posts_the_same_figures(admin, model, drafts):  # noqa: F811
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    replies, _ = model

    def payload(number):
        return {'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': number,
                'invoice_date': '2026-11-15', 'due_date': '2026-12-15', 'place_of_supply': 'Karnataka (29)',
                'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'],
                'sgst_account_id': sa['sgst_id'], 'rounding_account_id': sa['rnd_id'],
                'lines': [{'income_account_id': sa['rev_id'], 'description': 'Concept design', 'sac_hsn': '998391',
                           'quantity': 1, 'rate_paise': 10_001, 'tax_rate_bps': 1800}]}

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional'})
        assert r.status_code == 200, r.text

    screen = write(admin, 'post', '/api/sales/invoices', payload('INV-SCREEN-0001'))
    assert screen.status_code == 200, screen.text
    approve(screen.json()['ticket_id'])

    replies.append(_call('open_form', {'forms': ['draft_sales_invoice']}, 'o1'))
    replies.append(_call('propose_draft_sales_invoice', {'operation': 'create', **payload('INV-CHAT-0001')}, 'p1'))
    replies.append(_text('Invoice drafted for approval.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Raise invoice INV-CHAT-0001 for the concept design'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id'), r.json()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SalesInvoice).where(SalesInvoice.invoice_number == 'INV-CHAT-0001')) == 0
        ticket_id = db.get(ApprovalTicketItem, r.json()['item_id']).ticket_id
    approve(ticket_id)
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional'})
    assert again.status_code == 409, again.text
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SalesInvoice).where(SalesInvoice.invoice_number == 'INV-CHAT-0001')) == 1
    screen_shape, chat_shape = _posted('INV-SCREEN-0001'), _posted('INV-CHAT-0001')
    assert screen_shape['journal'] and screen_shape == chat_shape      # the ledger lines exist and are identical
    assert chat_shape['total_paise'] == 11_800


def test_supplier_bill_through_the_screen_and_through_chat_posts_the_same_figures(admin, model, drafts):  # noqa: F811
    from studioos.accounting_kernel import trial_balance
    from studioos.db import FinanceDirectBill

    entity_id, vendor_id, acc1, acc2, proj_id = _setup_company_and_vendor(admin)
    replies, _ = model

    def payload(number):
        return {'entity_id': entity_id, 'supplier_id': vendor_id, 'invoice_number': number, 'bill_date': '2026-11-10',
                'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': 150_000,
                'lines': [{'account_id': acc1, 'project_id': proj_id, 'description': 'Fictional labour', 'amount_paise': 100_000},
                          {'account_id': acc2, 'project_id': proj_id, 'description': 'Fictional tiles', 'amount_paise': 50_000}],
                'note': 'Fictional delivery'}

    def approve(ticket_id):
        r = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional'})
        assert r.status_code == 200, r.text

    screen = write(admin, 'post', '/api/books/bills', payload('FICT-SCREEN-101'))
    assert screen.status_code == 200, screen.text
    approve(screen.json()['ticket_id'])

    replies.append(_call('open_form', {'forms': ['supplier_bill_draft']}, 'o1'))
    replies.append(_call('propose_supplier_bill_draft', {'operation': 'create', **payload('FICT-CHAT-101')}, 'p1'))
    replies.append(_text('Bill drafted for approval.'))
    r = write(admin, 'post', '/api/chat', {'message': 'Enter supplier bill FICT-CHAT-101 for 1,500'})
    assert r.status_code == 200, r.text
    assert r.json().get('item_id'), r.json()
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceDirectBill).where(FinanceDirectBill.invoice_number == 'FICT-CHAT-101')) == 0
        ticket_id = db.get(ApprovalTicketItem, r.json()['item_id']).ticket_id
    approve(ticket_id)
    again = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': [], 'note': 'fictional'})
    assert again.status_code == 409, again.text

    def shape(number):
        with SessionLocal() as db:
            rows = db.scalars(select(FinanceDirectBill).where(FinanceDirectBill.invoice_number == number)).all()
            assert len(rows) == 1, number
            b = rows[0]
            lines = db.scalars(select(GLLine).where(GLLine.journal_id == b.journal_id)).all()
            assert lines
            return ({c: getattr(b, c) for c in ('entity_id', 'supplier_id', 'bill_date', 'due_date', 'amount_paise')},
                    sorted((l.account_id, l.side, l.amount_paise, l.project_id) for l in lines))

    assert shape('FICT-SCREEN-101') == shape('FICT-CHAT-101')
    with SessionLocal() as db:
        tb = trial_balance(db, entity_id)
        assert tb['total_debit_paise'] == tb['total_credit_paise'] == 300_000        # two bills of 1,500, nothing doubled
    books = admin.get('/api/books/home').json()['companies'][0]
    assert books['payable_paise'] == 300_000 and books['open_bills'] == 2
