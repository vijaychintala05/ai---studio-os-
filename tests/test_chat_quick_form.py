"""Chat shortcuts, everyday sentences and usual answers. All names and amounts are fictional."""
import base64
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from studioos import views_core
from studioos.chart_of_accounts import local_today
from studioos.chat_forms import kal_day, keep_what_was_said, right_weekday, said_day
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


def test_a_forms_own_reference_never_blocks_it_or_reaches_the_draft(admin):
    """PostgreSQL never reuses a rolled-back number, so the reference the empty form carried differs from the real one."""
    project_id, _ = books(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    r = send_expense(admin, project_id, request_key='ask-expense:999999:0', amount_paise=9000, vendor_id=vendor(admin), paid_through_id=account, note='Tea')
    assert r.status_code == 200, r.text
    assert drafted(r.json())['request_key'] != 'ask-expense:999999:0'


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


# ---- What a live model really answered on 22 Dec 2026 for these fictional sentences: the day and the note were left out.

def model_says(monkeypatch, intent, data, questions=()):
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: {
        'intent': intent, 'data': data, 'questions': list(questions), 'provider': 'openai'})


def drafted(reply):
    with SessionLocal() as db:
        return db.get(ApprovalTicketItem, reply['item_id']).after_data


def test_a_site_note_keeps_the_words_whatever_the_model_calls_them(admin, monkeypatch):
    books(admin)
    model_says(monkeypatch, 'site_update', {'project': 'Fictional Project A', 'description': 'Slab casting done, 8 labour on site', 'date': None},
               ['On which date was the slab casting completed?'])
    reply = chat(admin, 'slab casting done at Fictional Project A today, 8 labour on site')
    data = drafted(reply)
    assert data['note'] == 'Slab casting done, 8 labour on site' and data['date'] == local_today().isoformat()
    assert not reply.get('ask')


def test_a_task_keeps_the_day_the_person_said(admin, monkeypatch):
    books(admin)
    day = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')[(local_today().weekday() + 2) % 7]
    model_says(monkeypatch, 'create_task', {'project': 'Fictional Project A', 'title': 'order tiles', 'due_date': None},
               [f'On which date (YYYY-MM-DD) should the task be due ({day})?'])
    reply = chat(admin, f'remind me to order tiles for Fictional Project A by {day}')
    assert drafted(reply)['due_date'] == (local_today() + timedelta(days=2)).isoformat()
    assert not reply.get('ask')


@pytest.mark.parametrize('message, planned, expected', [
    ('order tiles by Friday', True, '2026-12-25'), ('call tomorrow', True, '2026-12-23'), ('mistri ko 3000 diye aaj', False, '2026-12-22'),
    ('paid 500 yesterday', False, '2026-12-21'),
    ('order tiles', True, None), ('today or tomorrow', True, None), ('kal 1200 diye', False, None),       # kal is both yesterday and tomorrow
    ('paid on Friday', False, None), ('was due yesterday', True, None), ('do it by Tuesday', True, None),  # said on a Tuesday
])
def test_only_one_clear_day_is_used(message, planned, expected):
    assert said_day(message, planned=planned, today=date(2026, 12, 22)) == expected


def test_a_day_the_model_did_give_is_kept_unless_it_is_not_the_weekday_said():
    given = {'intent': 'create_task', 'data': {'title': 'x', 'due_date': '2027-01-01'}, 'questions': ['Who should do it?']}   # a Friday
    kept = keep_what_was_said('create_task', given, 'x by Friday')
    assert kept['data']['due_date'] == '2027-01-01' and kept['questions'] == ['Who should do it?']
    tuesday = date(2026, 12, 22)
    assert right_weekday('order tiles by Friday', '2026-12-24', tuesday) == '2026-12-25'        # a live model gave the 24th
    assert right_weekday('by Friday, or before Sunday', '2026-12-24', tuesday) == '2026-12-24'  # two days: left alone
    assert right_weekday('move this Monday call to 24 Dec', '2026-12-24', tuesday) == '2026-12-24'
    two = {'intent': 'create_task', 'data': {}, 'items': [{'intent': 'create_task', 'data': {'title': 'x'}}, {'intent': 'create_task', 'data': {'title': 'y'}}]}
    assert keep_what_was_said('create_task', two, 'x and y tomorrow') == two


def test_a_shortened_site_note_does_not_lose_a_figure():
    said = 'slab casting done at Fictional Block 7 today, 8 labour on site'
    def note(text):
        return keep_what_was_said('site_update', {'data': {'project': 'Fictional Block 7', 'note': text}}, said)['data']['note']
    assert note('Slab casting done') == said
    assert note('Slab casting done, 8 labour') == 'Slab casting done, 8 labour'
    assert keep_what_was_said('site_update', {'data': {'project': 'Fictional Block 7'}}, said)['data']['note'] is None   # the form asks


def test_a_task_for_tomorrow_is_due_tomorrow_even_when_the_model_only_gave_a_start():
    tomorrow = (local_today() + timedelta(days=1)).isoformat()
    def due(start):
        return keep_what_was_said('create_task', {'data': {'title': 'x', 'start_date': start}}, 'check plumbing tomorrow')['data'].get('due_date')
    assert due(tomorrow) == tomorrow and due(None) == tomorrow and due('2030-01-01') is None
