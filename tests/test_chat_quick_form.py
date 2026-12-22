"""Chat shortcuts, everyday sentences and usual answers. All names and amounts are fictional."""
import base64

import pytest
from sqlalchemy import func, select

from studioos import views_core
from studioos.db import ApprovalTicketItem, ChatMessage, ChatSession, FinanceExpense, SessionLocal
from studioos.demo_extractor import interpret

from .conftest import write
from .test_snag_photos import png
from .test_v0100_one_graph import add_user, client_for
from .test_v0914_chart_of_accounts import books, chat
from .test_v098_universal_accounting import vendor

URL = '/api/chat/quick-form'
KEY = 'fictional-form-key-1'


def counts():
    with SessionLocal() as db:
        return [db.scalar(select(func.count()).select_from(model)) for model in (ChatSession, ChatMessage, ApprovalTicketItem)]


def expense_form(admin, project_id):
    r = write(admin, 'post', URL, {'kind': 'expense', 'project_id': project_id})
    assert r.status_code == 200, r.text
    return r.json()['item']


def send_expense(admin, project_id, key=KEY, **changes):
    item = expense_form(admin, project_id)
    return write(admin, 'post', URL, {'kind': 'expense', 'project_id': project_id, 'request_key': key,
                                      'after': {**item['after'], **changes}})


def choices(item, key):
    return next(f['choices'] for f in item['fields'] if f['key'] == key)


def save(admin, reply):
    card = admin.get('/api/chat/history/' + reply['session_id']).json()['card']
    r = write(admin, 'post', f"/api/tickets/{card['id']}/approve-and-save",
              {'confirmed': ['duplicate', 'amount'], 'review_fingerprints': {i['id']: i['review_fingerprint'] for i in card['items']}})
    assert r.status_code == 200, r.text


def test_opening_a_shortcut_form_keeps_nothing(admin):
    project_id, _ = books(admin)
    before = counts()
    for kind in ('expense', 'task', 'personal_task', 'site_update'):
        r = write(admin, 'post', URL, {'kind': kind, 'project_id': project_id})
        assert r.status_code == 200, r.text
        assert r.json()['item']['status'] == 'pending'
    assert counts() == before


def test_ok_makes_one_draft_with_a_clear_line_and_saves_no_expense(admin):
    project_id, _ = books(admin)
    vendor_id = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]
    values = dict(amount_paise=500000, vendor_id=vendor_id, paid_through_id=account['value'], note='Cement')
    first = send_expense(admin, project_id, **values)
    assert first.status_code == 200, first.text
    after_first = counts()
    again = send_expense(admin, project_id, **values)                    # a second tap or a retry finds the same draft
    assert again.json()['session_id'] == first.json()['session_id'] and counts() == after_first
    item = first.json()['preview']['items'][0]
    assert item['line'] == f"Expense · ₹5,000 · Cement · ABC Fictional Suppliers · Fictional Project A · {account['label']}"
    assert {f['key']: f['marker'] for f in item['fields']}['amount_paise'] == 'answered'
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 0


def test_a_shortcut_refuses_what_a_typed_message_would(admin):
    project_id, _ = books(admin)
    before = counts()
    assert send_expense(admin, project_id, amount_paise=500000).status_code == 422                       # no supplier
    assert send_expense(admin, project_id, request_key='mine-instead').status_code == 422                # the server's own reference
    assert send_expense(admin, project_id, site_expense=True).status_code == 422
    assert write(admin, 'post', URL, {'kind': 'expense', 'after': {}, 'request_key': 'short'}).status_code == 422
    assert write(admin, 'post', URL, {'kind': 'task', 'project_id': 99999}).status_code == 404
    assert counts() == before
    for role, kind in (('viewer', 'task'), ('site_engineer', 'expense'), ('accounts', 'site_update')):
        add_user(admin, 'fict_' + role, role)
        assert write(client_for('fict_' + role), 'post', URL, {'kind': kind}).status_code == 403, role


def test_a_site_engineer_cannot_use_a_project_they_are_not_on(admin):
    project_id, _ = books(admin)
    add_user(admin, 'fict_site', 'site_engineer')
    site = client_for('fict_site')
    assert write(site, 'post', URL, {'kind': 'site_update', 'project_id': project_id}).status_code == 404
    r = write(site, 'post', URL, {'kind': 'site_update', 'request_key': KEY,
                                  'after': {'project': 'Fictional Project A', 'note': 'Slab cast', 'date': '2026-11-10'}})
    assert r.status_code in (404, 422), r.text


def test_the_next_expense_suggests_the_last_account_and_marks_it(admin):
    project_id, _ = books(admin)
    vendor_id = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    save(admin, send_expense(admin, project_id, amount_paise=500000, vendor_id=vendor_id, paid_through_id=account, note='Cement').json())
    item = expense_form(admin, project_id)
    field = next(f for f in item['fields'] if f['key'] == 'paid_through_id')
    assert (field['raw'], field['marker']) == (account, 'suggested')
    typed = chat(admin, 'spent 5000 on sand from ABC Fictional Suppliers for Fictional Project A')
    draft = typed['preview']['items'][0]
    assert draft['item_type'] == 'finance_expense' and draft['line'].startswith('Expense · ₹5,000 · Sand · ABC Fictional Suppliers')
    assert draft['after']['amount_paise'] == 500000 and draft['after']['paid_through_id'] == account
    assert next(f for f in draft['fields'] if f['key'] == 'paid_through_id')['marker'] == 'suggested'


def test_a_suggestion_never_contradicts_how_it_was_paid(admin):
    from studioos.books_chat import usual_answers
    from studioos.db import GLAccount, User
    project_id, _ = books(admin)
    vendor_id = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    save(admin, send_expense(admin, project_id, amount_paise=500000, vendor_id=vendor_id, paid_through_id=account, note='Cement').json())
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == 'admin'))
        kind = db.get(GLAccount, account).kind
        same, other = ('cash', 'by UPI') if kind == 'cash' else ('by UPI', 'in cash')
        assert usual_answers(db, user, {'project_id': project_id}, 'paid ' + same)['paid_through_id'] == account
        assert 'paid_through_id' not in usual_answers(db, user, {'project_id': project_id}, 'paid ' + other)


def test_a_bill_can_be_attached_to_the_waiting_draft(admin):
    project_id, _ = books(admin)
    vendor_id = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    reply = send_expense(admin, project_id, amount_paise=500000, vendor_id=vendor_id, paid_through_id=account, note='Cement').json()
    item = reply['preview']['items'][0]
    assert any(flag.startswith('No receipt') for flag in item['flags'])
    photo = write(admin, 'post', '/api/expense-images', {'filename': 'fictional-bill.png', 'base64': base64.b64encode(png()).decode()})
    assert photo.status_code == 200, photo.text
    r = write(admin, 'patch', f"/api/tickets/items/{item['id']}", {'after': {**item['after'], 'receipt_ids': [photo.json()['id']]}, 'note': ''})
    assert r.status_code == 200, r.text
    now = admin.get('/api/chat/history/' + reply['session_id']).json()['card']['items'][0]
    assert not any(flag.startswith('No receipt') for flag in now['flags'])
    assert next(f for f in now['fields'] if f['key'] == 'receipt_ids')['display'] == '1 file attached'


@pytest.mark.parametrize('text,kind', [
    ('spent 5000 on cement for Fictional Villa', 'entry'), ('I spent ₹1,200 on tea', 'entry'), ('5000 for cement', 'entry'),
    ('bought 20 lights for 4000', 'entry'), ('remind Asha to order tiles', 'entry'),
    ('How much was spent on 5000 bricks?', 'question'), ('show expenses paid above 5000', 'question'),
    ('spent more than 5000', 'unsure'), ('tell me who paid 5000', 'question'),
])
def test_everyday_sentences_are_not_questioned(text, kind):
    assert views_core.classify(text)['kind'] == kind


def test_the_offline_reader_takes_the_amount_and_what_it_was_for():
    got = interpret('spent 5000 on cement for Fictional Villa', [{'name': 'Fictional Villa'}])
    assert got['data']['amount_paise'] == 500000 and got['data']['title'] == 'cement' and got['data']['project'] == 'Fictional Villa'
    first = interpret('5000 for cement at Fictional Villa', [{'name': 'Fictional Villa'}])
    assert first['data']['amount_paise'] == 500000 and first['data']['title'] == 'cement'
