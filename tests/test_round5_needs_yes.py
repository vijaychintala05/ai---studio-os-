"""The problems found in 0.40.0 that need a change to the database, roles or sign-in (No. 368, 369, 370, 414, 422, 436, 510, 516,
518, 536). Fictional data only."""
import pytest

from studioos import notifications
from studioos.db import FinancePurchaseOrder, SessionLocal, User

from .conftest import approved_form, write
from .test_join_and_sign_in_by_email import mail      # noqa: F401 (fixture)
from .test_stock_orders import STOCK, balances, bill, issue, receive, stock
from .test_v018_time_app import staff
from .test_v0910_inventory_reconciliation import denied, policy
from .test_v098_universal_accounting import finance_setup, project, propose, save, vendor


# ------------------------------------------------------------------ purchase orders

@pytest.fixture
def firm(admin):
    pid, supplier, ent = project(admin), vendor(admin), finance_setup(admin)
    save(admin, propose(admin, 'finance_tax_setting', {'entity_id': ent, 'state_code': '33'}))
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': ent, 'standard': 'india_interiors'}))
    policy(admin, ent)
    return {'entity_id': ent, 'supplier_id': supplier, 'project_id': pid}


PIPE = {'item': 'Fictional pipe', 'qty': 12.5, 'unit': 'rft', 'unit_rate_paise': 33_333}        # 12.5 x 333.33 = 4,166.625


def order(admin, firm, number='FICT-PART-1', **more):
    return save(admin, propose(admin, 'finance_po', {**firm, 'po_number': number, 'amount_paise': 416_663, 'lines': [PIPE], **more}))['id']


def listed(admin, po):
    return next(o for o in admin.get('/api/books/orders-list').json()['orders'] if o['id'] == po)


def test_an_order_takes_part_of_a_unit_and_says_which_unit(admin, firm):
    po = order(admin, firm)
    line = listed(admin, po)['lines'][0]
    assert (line['qty'], line['unit'], line['line_total_paise']) == (12.5, 'rft', 416_663)
    paper = admin.get(f'/api/books/purchase-orders/{po}/pdf')
    assert paper.status_code == 200 and paper.content.startswith(b'%PDF')
    denied(admin, 'finance_po', {**firm, 'po_number': 'FICT-BAD-UNIT', 'amount_paise': 416_663, 'lines': [{**PIPE, 'unit': 'furlong'}]}, 'Choose a unit')
    denied(admin, 'finance_po', {**firm, 'po_number': 'FICT-BAD-QTY', 'amount_paise': 416_663, 'lines': [{**PIPE, 'qty': 12.5001}]}, 'three digits')


def test_goods_that_come_in_parts_add_up_to_the_order_to_the_paisa(admin, firm):
    po = order(admin, firm)
    line = stock(admin, po)['items'][0]
    o = {'po': po, 'ent': firm['entity_id'], 'pipe': line['po_line_id']}
    assert line['ordered_quantity'] == 12.5 and line['unit'] == 'rft'
    for n, qty in enumerate((3.333, 4.167, 5)):
        save(admin, receive(admin, o, 'pipe', qty, 33_333, f'DN-{n}'))
    now = stock(admin, po)
    assert now['received_quantity'] == 12.5 and now['received_value_paise'] == 416_663
    denied(admin, 'finance_goods_receipt', {'po_id': po, 'po_line_id': o['pipe'], 'quantity': 0.001, 'unit_cost_paise': 33_333,
                                            'receipt_reference': 'OVER', 'idempotency_key': 'OVER'}, 'over the order')
    for n, qty in enumerate((0.5, 7.25, 4.75)):
        save(admin, issue(admin, o, 'pipe', qty, f'IS-{n}'))
    left = stock(admin, po)
    assert left['available_quantity'] == 0 and left['available_value_paise'] == 0
    assert balances(admin, o)['inventory'] == 0


def test_an_order_is_changed_by_a_new_one_that_takes_its_place(admin, firm):
    old = order(admin, firm)
    new = order(admin, firm, 'FICT-PART-2', amount_paise=833_325, lines=[{**PIPE, 'qty': 25}], replaces_po_id=old)
    was = listed(admin, old)
    assert was['status'] == 'Cancelled' and was['replaced_by'] == 'FICT-PART-2' and was['left_paise'] == 0 and not was['can_close']
    assert listed(admin, new)['status'] == 'Not billed'
    denied(admin, 'finance_po', {**firm, 'po_number': 'FICT-PART-3', 'amount_paise': 416_663, 'lines': [PIPE], 'replaces_po_id': old}, 'already cancelled')
    with SessionLocal() as db:       # the row that was approved is as it was; every reader sees the new state
        row = db.get(FinancePurchaseOrder, old)
        assert row.saved_status == 'approved' and row.status == 'cancelled'


def test_an_order_is_cancelled_or_closed_and_takes_nothing_more(admin, firm):
    empty, part = order(admin, firm), order(admin, firm, 'FICT-PART-2')
    line = stock(admin, part)['items'][0]['po_line_id']
    receipt = {'po_line_id': line, 'quantity': 2.5, 'unit_cost_paise': 33_333, 'receipt_reference': 'DN-A', 'idempotency_key': 'DN-A'}
    save(admin, propose(admin, 'finance_goods_receipt', {'po_id': part, **receipt}))
    for po in (empty, part):
        save(admin, propose(admin, 'finance_close_po', {'po_id': po, 'reason': 'Fictional change of plan'}))
    assert listed(admin, empty)['status'] == 'Cancelled' and listed(admin, part)['status'] == 'Closed'
    denied(admin, 'finance_goods_receipt', {'po_id': part, **receipt, 'receipt_reference': 'DN-B', 'idempotency_key': 'DN-B'}, 'Approved purchase order')
    denied(admin, 'finance_close_po', {'po_id': part, 'reason': 'Fictional again'}, 'already closed')
    denied(admin, 'finance_po', {**firm, 'po_number': 'FICT-PART-9', 'amount_paise': 416_663, 'lines': [PIPE], 'replaces_po_id': part}, 'already closed')


def test_goods_that_came_before_an_order_was_closed_are_still_billed_and_used(admin, firm):
    po = order(admin, firm)
    line = stock(admin, po)['items'][0]['po_line_id']
    o = {'po': po, 'ent': firm['entity_id'], 'pipe': line}
    came = receive(admin, o, 'pipe', 2.5, 33_333, 'DN-A')
    assert [x['amount_paise'] for x in came['accounting_preview']['journal_lines']] == [83_333, 83_333]      # whole paise
    save(admin, came)
    assert listed(admin, po)['not_come_paise'] == 416_663 - 83_333
    save(admin, propose(admin, 'finance_close_po', {'po_id': po, 'reason': 'Fictional rest will not come'}))
    assert listed(admin, po)['left_paise'] == 83_333 and not listed(admin, po)['can_close']
    seen = admin.get(f"{STOCK}/{firm['entity_id']}").json()
    assert [(x['id'], x['closed']) for x in seen['orders']] == [(po, True)] and seen['in_hand'][0]['quantity'] == 2.5
    assert stock(admin, po)['closed'] and stock(admin, po)['to_bill_paise'] == 83_333
    sent = bill(admin, o, 'FICT-LATE', 83_333)
    assert sent.status_code == 200, sent.text
    save(admin, sent.json())
    used = issue(admin, o, 'pipe', 2.5, 'IS-A')
    assert [x['amount_paise'] for x in used['accounting_preview']['journal_lines']] == [83_333, 83_333]
    save(admin, used)
    now = balances(admin, o)
    assert now['grni'] == 0 and now['inventory'] == 0 and now['payable'] < 0
    seen = admin.get(f"{STOCK}/{firm['entity_id']}").json()
    assert seen['orders'] == [] and seen['in_hand'] == []          # billed and used up: nothing is left to do on it
    assert bill(admin, o, 'FICT-MORE', 1_000).status_code == 422


def test_a_closed_order_cannot_be_opened_again_by_hand(admin, firm):
    from sqlalchemy import text
    po = order(admin, firm)
    save(admin, propose(admin, 'finance_close_po', {'po_id': po, 'reason': 'Fictional change of plan'}))
    for words in ('DELETE FROM finance_po_closures', "UPDATE finance_po_closures SET outcome = 'approved'"):
        with SessionLocal() as db, pytest.raises(Exception):
            db.execute(text(words))
            db.commit()


# ------------------------------------------------------------------ weekly updates and RFIs

def test_a_weekly_update_can_be_corrected_and_removed(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Villa', 'budget': '100000'}).json()['id']
    url = f'/api/projects/{pid}/updates'
    first = write(admin, 'post', url, {'health': 'off_track', 'done': 'Fictional tiles cam'}).json()
    fixed = write(admin, 'post', url, {'health': 'on_track', 'done': 'Fictional tiles came', 'replaces_id': first['id']})
    assert fixed.status_code == 200, fixed.text
    seen = admin.get(url).json()['updates']
    assert [(u['done'], u['health'], u['corrected'], u['can_correct']) for u in seen] == [('Fictional tiles came', 'on_track', True, True)]
    assert write(admin, 'post', url, {'health': 'on_track', 'done': 'Late', 'replaces_id': first['id']}).status_code == 404
    other, uid = staff(admin, 'fict.other', 'architect')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]})
    assert other.get(url).json()['updates'][0]['can_correct'] is False
    assert write(other, 'post', url, {'removes_id': fixed.json()['id']}).status_code == 403
    assert write(admin, 'post', url, {'removes_id': fixed.json()['id']}).json() == {'removed': True}
    assert admin.get(url).json()['updates'] == []


def test_an_rfi_holds_its_question_and_tells_who_must_answer(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Villa', 'budget': '100000'}).json()['id']
    c, uid = staff(admin, 'fict.answer', 'architect')
    with SessionLocal() as db:       # no quiet hours, so this passes at night too
        notifications.set_quiet_hours(db, db.get(User, uid), 3, 3)
        db.commit()
    body = {'project_id': pid, 'rfi_no': 'RFI-001', 'title': 'Fictional riser', 'question': 'Where does the fictional riser go?', 'answer_by_id': uid}
    assert write(admin, 'post', '/api/work-mgmt/rfis', body).status_code == 422          # not on this project yet
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]})
    made = write(admin, 'post', '/api/work-mgmt/rfis', body).json()['rfi']
    assert made['question'] == body['question'] and made['answer_by_id'] == uid and made['answer_by']
    assert any('question needs your answer' in n['title'] for n in c.get('/api/notifications/mine').json()['items'])
    off = write(admin, 'patch', f"/api/work-mgmt/rfis/{made['id']}", {'answer_by_id': 0, 'question': ''}).json()['rfi']
    assert off['answer_by_id'] is None and off['question'] == ''


# ------------------------------------------------------------------ sign-in, roles and the log

@pytest.mark.parametrize('easy', ['passwordpassword', 'Password@1234', 'aaaaaaaaaaaa', '123456789012', 'abcabcabcabc', 'qwertyuiop12'])
def test_an_easy_password_is_refused(easy):
    from studioos.security import check_new_password
    with pytest.raises(ValueError, match='easy to guess'):
        check_new_password(easy, 'fict.person')


@pytest.mark.parametrize('good', ['quiet-granite-window-71', 'fictional-site-password-123', 'meera-walks-to-work'])
def test_an_ordinary_long_password_is_taken(good):
    from studioos.security import check_new_password
    check_new_password(good, 'fict.person')


def test_a_wrong_sign_in_speaks_of_the_email_too(client, admin):
    said = client.post('/api/auth/login', json={'username': 'nobody@example.test', 'password': 'x' * 14})
    assert said.status_code == 401 and said.json()['detail'] == 'The email, username or password is not right'


def test_a_changed_password_is_told_by_email(admin, mail):       # noqa: F811
    c, uid = staff(admin, 'fict.mail', 'architect')
    with SessionLocal() as db:
        db.get(User, uid).email = 'fict.mail@example.test'
        db.commit()
    assert write(admin, 'post', f'/api/users/{uid}/reset-password', {'new_password': 'quiet-granite-window-71'}).status_code == 200
    told = [m for m in mail if m['to'] == 'fict.mail@example.test']
    assert len(told) == 1 and 'password was changed' in told[0]['subject'] and 'quiet-granite' not in str(told[0])


def test_accounts_staff_do_not_see_who_signed_in_or_changes_to_people(admin):
    c, _ = staff(admin, 'fict.books', 'accounts')
    staff(admin, 'fict.newcomer', 'architect')
    rows = c.get('/api/activity?limit=500').json()
    private = [r for r in rows if r['action'] in ('login', 'logout') or r['entity_type'] == 'user']
    assert all(r['actor'] == 'fict.books' for r in private)
    assert any(r['actor'] != 'fict.books' and r['action'] == 'login' for r in admin.get('/api/activity?limit=500').json())


def test_a_role_with_a_dashboard_is_told_so_at_sign_in(admin):
    from studioos.security import signed_in
    from studioos import views_wiring
    c, uid = staff(admin, 'fict.site', 'site_engineer')
    assert c.get('/api/auth/me').json()['user']['dashboard'] is False
    board = {'key': 'fict', 'title': 'Fictional', 'roles': ['site_engineer'], 'tiles': []}
    old, views_wiring.latest = views_wiring.latest, lambda db, kind: {'fict': board}
    try:
        with SessionLocal() as db:
            assert signed_in(db.get(User, uid))['dashboard'] is True
    finally:
        views_wiring.latest = old
