"""Materials on an order with several items: receipts by item, part bills with GST, and undoing a mistake. Fictional data."""
import pytest

from studioos.db import GLJournal, SessionLocal

from .conftest import write
from .test_v0910_inventory_reconciliation import denied, policy
from .test_v098_universal_accounting import finance_setup, project, propose, save, vendor

STOCK = '/api/finance-ledger/inventory'


@pytest.fixture
def order(admin):
    """20 sheets at ₹1,800 and 50 hinges at ₹90: ₹40,500 on one order, stock tracking on, supplier from another state."""
    pid, supplier, ent = project(admin), vendor(admin), finance_setup(admin)
    save(admin, propose(admin, 'finance_tax_setting', {'entity_id': ent, 'state_code': '33'}))     # the supplier's GSTIN is from state 29
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': ent, 'standard': 'india_interiors'}))
    policy(admin, ent)
    po = save(admin, propose(admin, 'finance_po', {'entity_id': ent, 'supplier_id': supplier, 'project_id': pid, 'po_number': 'FICT-2ITEM', 'amount_paise': 4_050_000,
              'lines': [{'item': 'Fictional ply', 'qty': 20, 'unit_rate_paise': 180_000}, {'item': 'Fictional hinges', 'qty': 50, 'unit_rate_paise': 9_000}]}))['id']
    lines = {i['item'].split()[1]: i['po_line_id'] for i in stock(admin, po)['items']}
    return {'po': po, 'ent': ent, 'supplier': supplier, 'pid': pid, **lines}


def stock(admin, po):
    return admin.get(f'{STOCK}/po/{po}').json()


def receive(admin, o, item, qty, rate, ref, key=''):
    return propose(admin, 'finance_goods_receipt', {'po_id': o['po'], 'po_line_id': o[item], 'quantity': qty, 'unit_cost_paise': rate,
                                                    'receipt_reference': ref, 'idempotency_key': 'k-' + ref + key})


def issue(admin, o, item, qty, ref, key=''):
    return propose(admin, 'finance_material_issue', {'po_id': o['po'], 'po_line_id': o[item], 'quantity': qty, 'issue_reference': ref, 'idempotency_key': 'k-' + ref + key})


def bill(admin, o, number, amount, gst=1800):
    return write(admin, 'post', f"{STOCK}/po/{o['po']}/bill", {'invoice_number': number, 'amount_paise': amount, 'gst_rate_bps': gst, 'bill_date': '2026-12-10',
                                                              'due_date': '2026-12-25', 'payment_terms_days': 15})


def held(admin, o):
    return {i['item'].split()[1]: (i['received_quantity'], i['available_quantity'], i['available_value_paise']) for i in stock(admin, o['po'])['items']}


def balances(admin, o):
    book = admin.get(f"/api/finance-ledger/trial-balance/{o['ent']}").json()
    assert book['total_debit_paise'] == book['total_credit_paise']
    out = {}
    for a in book['accounts']:
        out[a['kind']] = out.get(a['kind'], 0) + a['debit_paise'] - a['credit_paise']
    return out


def undo(admin, **which):
    return propose(admin, 'finance_reverse_bill', {**which, 'reason': 'Fictional mistake in the entry'})


def test_each_item_comes_in_and_goes_out_at_its_own_cost(admin, order):
    denied(admin, 'finance_goods_receipt', {'po_id': order['po'], 'quantity': 1, 'unit_cost_paise': 9000, 'receipt_reference': 'NO-ITEM', 'idempotency_key': 'NO-ITEM'},
           'Choose which item came')
    save(admin, receive(admin, order, 'ply', 20, 180_000, 'DN-1'))
    save(admin, receive(admin, order, 'hinges', 50, 9_000, 'DN-2'))       # a second item at another price: refused before
    assert held(admin, order) == {'ply': (20, 20, 3_600_000), 'hinges': (50, 50, 450_000)}
    denied(admin, 'finance_goods_receipt', {'po_id': order['po'], 'po_line_id': order['hinges'], 'quantity': 1, 'unit_cost_paise': 9000,
                                            'receipt_reference': 'OVER', 'idempotency_key': 'OVER'}, 'is left to receive')
    denied(admin, 'finance_material_issue', {'po_id': order['po'], 'quantity': 1, 'issue_reference': 'NO-ITEM', 'idempotency_key': 'NO-ITEM-2'}, 'Choose which item goes')
    denied(admin, 'finance_material_issue', {'po_id': order['po'], 'po_line_id': order['ply'], 'quantity': 21, 'issue_reference': 'MORE', 'idempotency_key': 'MORE'}, 'more material than received')
    save(admin, issue(admin, order, 'ply', 5, 'IS-1'))
    save(admin, issue(admin, order, 'hinges', 10, 'IS-2'))
    assert held(admin, order) == {'ply': (20, 15, 2_700_000), 'hinges': (50, 40, 360_000)}
    now = balances(admin, order)
    assert (now['inventory'], now['expense'], now['grni']) == (3_060_000, 990_000, -4_050_000)
    everything = admin.get(f"{STOCK}/{order['ent']}").json()
    assert [(i['item'], i['quantity'], i['value_paise']) for i in everything['in_hand']] == [('Fictional hinges', 40, 360_000), ('Fictional ply', 15, 2_700_000)]
    assert everything['orders'][0]['received'] == 'All received' and everything['stock_tracking'] is True
    assert admin.get('/api/books/orders-list').json()['orders'][0]['received'] == 'All received'
    seen = stock(admin, order['po'])
    assert [(r['item'], r['reference']) for r in seen['receipts']] == [('Fictional ply', 'DN-1'), ('Fictional hinges', 'DN-2')] and all(r['date'] for r in seen['receipts'])


def test_same_item_at_two_prices_goes_out_oldest_first(admin, order):
    save(admin, receive(admin, order, 'ply', 5, 180_000, 'A'))
    save(admin, receive(admin, order, 'ply', 5, 170_000, 'B'))
    save(admin, issue(admin, order, 'ply', 7, 'S'))
    assert held(admin, order)['ply'] == (10, 3, 510_000)                 # 5 at 1,800 and 2 at 1,700 left; 3 at 1,700 stay
    assert balances(admin, order)['inventory'] == 510_000


def test_part_delivery_is_billed_with_gst_and_never_beyond_what_came(admin, order):
    save(admin, receive(admin, order, 'ply', 10, 180_000, 'DN-1'))
    assert 'were received' in bill(admin, order, 'FICT-1', 1_800_001).text
    made = bill(admin, order, 'FICT-1', 1_800_000)
    assert made.status_code == 200, made.text
    save(admin, made.json())
    now = balances(admin, order)
    assert (now['grni'], now['input_tax'], now['payable']) == (0, 324_000, -2_124_000)
    seen = stock(admin, order['po'])
    assert (seen['billed_paise'], seen['to_bill_paise']) == (1_800_000, 0)
    save(admin, receive(admin, order, 'hinges', 50, 9_000, 'DN-2'))     # the rest can still come after the first bill
    save(admin, bill(admin, order, 'FICT-2', 450_000).json())
    assert balances(admin, order)['grni'] == 0
    listed = [b for b in admin.get(f"/api/finance-ledger/payables/{order['ent']}").json()['direct_bills'] if b['po_id']]
    assert {b['invoice_number'] for b in listed} == {'FICT-1', 'FICT-2'} and all(b['supplier_name'] and b['po_number'] == 'FICT-2ITEM' for b in listed)


def test_goods_in_stock_cannot_be_billed_again_straight_to_cost(admin, order):
    save(admin, receive(admin, order, 'ply', 10, 180_000, 'DN-1'))
    expense = next(a for a in admin.get('/api/books/bill-options').json()['accounts'] if a['kind'] == 'expense')
    r = write(admin, 'post', '/api/books/bills', {'entity_id': order['ent'], 'supplier_id': order['supplier'], 'po_id': order['po'], 'invoice_number': 'TWICE', 'bill_date': '2026-12-10',
              'due_date': '2026-12-25', 'payment_terms_days': 15, 'amount_paise': 1_800_000, 'lines': [{'account_id': expense['id'], 'amount_paise': 1_800_000}]})
    assert r.status_code == 422 and 'not counted twice' in r.text


def test_a_wrong_receipt_issue_or_bill_can_be_undone_newest_first(admin, order):
    got = save(admin, receive(admin, order, 'ply', 10, 180_000, 'DN-1'))
    out = save(admin, issue(admin, order, 'ply', 4, 'IS-1'))
    later = save(admin, issue(admin, order, 'ply', 2, 'IS-2'))
    denied(admin, 'finance_reverse_bill', {'issue_id': out['id'], 'reason': 'Fictional reason'}, 'later issues')
    denied(admin, 'finance_reverse_bill', {'receipt_id': got['id'], 'reason': 'Fictional reason'}, 'gone to site')
    marks = {(r['reference'], r['can_undo']) for r in [*stock(admin, order['po'])['receipts'], *stock(admin, order['po'])['issues']]}
    assert marks == {('DN-1', False), ('IS-1', False), ('IS-2', True)}
    save(admin, undo(admin, issue_id=later['id']))
    save(admin, undo(admin, issue_id=out['id']))
    denied(admin, 'finance_reverse_bill', {'issue_id': out['id'], 'reason': 'Fictional reason'}, 'already been undone')
    save(admin, bill(admin, order, 'FICT-1', 1_800_000).json())
    denied(admin, 'finance_reverse_bill', {'receipt_id': got['id'], 'reason': 'Fictional reason'}, 'on a supplier bill')
    posted = next(b for b in admin.get(f"/api/finance-ledger/payables/{order['ent']}").json()['direct_bills'] if b['invoice_number'] == 'FICT-1')
    save(admin, propose(admin, 'finance_reverse_direct_bill', {'bill_id': posted['bill_id'], 'reason': 'Fictional wrong bill'}))
    save(admin, undo(admin, receipt_id=got['id']))
    assert held(admin, order)['ply'] == (0, 0, 0)
    assert {k: v for k, v in balances(admin, order).items() if v} == {}
    # The right entry can carry the same delivery note number, and the wrong one stays in the list, marked.
    save(admin, receive(admin, order, 'ply', 9, 180_000, 'DN-1', key='again'))
    denied(admin, 'finance_goods_receipt', {'po_id': order['po'], 'po_line_id': order['ply'], 'quantity': 1, 'unit_cost_paise': 180_000,
                                            'receipt_reference': 'DN-1', 'idempotency_key': 'third'}, 'Duplicate')
    assert [(r['quantity'], r['reversed']) for r in stock(admin, order['po'])['receipts']] == [(10, True), (9, False)]
    with SessionLocal() as db:
        assert db.get(GLJournal, got['journal_id']) is not None        # nothing is erased from the books


def test_the_old_whole_order_bill_can_be_reversed_too(admin, order):
    save(admin, receive(admin, order, 'ply', 20, 180_000, 'DN-1'))
    save(admin, receive(admin, order, 'hinges', 50, 9_000, 'DN-2'))
    posted = save(admin, propose(admin, 'finance_inventory_bill', {'po_id': order['po'], 'invoice_number': 'WHOLE', 'amount_paise': 4_050_000}))
    assert balances(admin, order)['grni'] == 0 and stock(admin, order['po'])['to_bill_paise'] == 0
    assert 'were received' in bill(admin, order, 'AGAIN', 100).text or 'exceeds' in bill(admin, order, 'AGAIN', 100).text
    save(admin, undo(admin, bill_id=posted['id']))
    assert balances(admin, order)['grni'] == -4_050_000
    save(admin, bill(admin, order, 'WHOLE', 4_050_000).json())                 # the right bill, now with its GST
    assert balances(admin, order)['grni'] == 0


def test_requests_name_the_material_and_the_amount(admin, order):
    from studioos.approval_facts import facts, headline
    from studioos.db import ApprovalTicketItem
    r = receive(admin, order, 'ply', 3, 180_000, 'DN-9')
    with SessionLocal() as db:
        item = db.query(ApprovalTicketItem).filter_by(ticket_id=r['ticket_id']).one()
        lines = facts(db, item)
        assert headline(db, item, lines).startswith('Goods received')
        assert '₹5,400' in headline(db, item, lines)
        assert {'Material': 'Fictional ply', 'Delivery note': 'DN-9'}.items() <= {x['label']: x['value'] for x in lines}.items()


def test_entries_made_before_items_could_be_chosen_are_named_by_their_cost(admin, order):
    from sqlalchemy import select

    from studioos.db import ApprovalTicketItem
    save(admin, receive(admin, order, 'ply', 20, 180_000, 'DN-OLD'))
    save(admin, issue(admin, order, 'ply', 5, 'IS-OLD'))
    with SessionLocal() as db:
        for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.item_type.in_(('finance_goods_receipt', 'finance_material_issue')))):
            item.after_data = {k: v for k, v in item.after_data.items() if k != 'po_line_id'}       # as an older entry was kept
        db.commit()
    assert held(admin, order) == {'ply': (20, 15, 2_700_000), 'hinges': (0, 0, 0)}
    save(admin, receive(admin, order, 'hinges', 50, 9_000, 'DN-NEW'))        # a new entry never changes what the old ones were for
    assert held(admin, order) == {'ply': (20, 15, 2_700_000), 'hinges': (50, 50, 450_000)}
    seen = stock(admin, order['po'])
    assert [x['item'] for x in seen['receipts'] + seen['issues']] == ['Fictional ply', 'Fictional hinges', 'Fictional ply']
