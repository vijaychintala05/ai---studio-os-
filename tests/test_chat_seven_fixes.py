"""Chat: a new supplier from the card, no early Approve, plain replies, several entries in one message, wider cost questions.
Every name and amount here is fictional."""
from datetime import date

import pytest
from sqlalchemy import select

from studioos.chart_card import several_spends
from studioos.chart_of_accounts import local_today
from studioos.chat_forms import keep_what_was_said
from studioos.cost_question import _dates, read, read_payee
from studioos.db import ApprovalTicketItem, ChatMessage, FinanceExpense, FinanceTextEntry, Party, SessionLocal

from .conftest import write
from .test_chat_everyday_money import PROJECT, TODAY, YESTERDAY, fields, one_tap, spend, tap
from .test_chat_quick_form import choices, drafted, expense_form, model_says, save
from .test_v0100_one_graph import add_user, client_for
from .test_v0914_chart_of_accounts import books, chat
from .test_v098_universal_accounting import vendor


def items(reply):
    return reply['preview']['items']


def db_vendor(admin):
    ident = vendor(admin)
    with SessionLocal() as db:
        return db.get(Party, ident).name


# ---- 1. a new supplier saved with the expense

def large_payee(admin, monkeypatch):
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'amount_paise': 1500000, 'title': 'Tiling labour', 'vendor': 'Raju Mistri', 'date': TODAY})
    return chat(admin, f'gave Raju Mistri 15000 for tiling at {PROJECT}')


def test_a_new_supplier_is_added_from_the_card_and_saved_only_on_approval(admin, monkeypatch):
    project_id, _ = books(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    reply = large_payee(admin, monkeypatch)
    ask = one_tap(reply, 'suggested_vendor_name')
    assert [c['label'] for c in ask['choices']] == ['Add Raju Mistri as a supplier']
    after = tap(admin, reply, ask, 'Add')
    assert one_tap(after, 'suggested_vendor_name') is None and fields(after)['suggested_vendor_name']['display'] == 'Raju Mistri'
    assert not fields(after)['vendor_id'].get('needed') and 'no_vendor_name' not in fields(after)
    assert not any('not one of your suppliers' in flag for flag in items(after)[0]['flags'])
    with SessionLocal() as db:
        assert db.scalar(select(Party.id).where(Party.name == 'Raju Mistri')) is None
    item = items(after)[0]
    r = write(admin, 'patch', f'/api/tickets/items/{item["id"]}', {'after': {**item['after'], 'paid_through_id': account}, 'note': ''})
    assert r.status_code == 200, r.text
    save(admin, reply)
    with SessionLocal() as db:
        supplier = db.scalar(select(Party).where(Party.name == 'Raju Mistri'))
        assert supplier.kind == 'vendor' and db.scalar(select(FinanceExpense.vendor_id)) == supplier.id


def test_choosing_a_saved_supplier_replaces_the_new_one(admin, monkeypatch):
    project_id, _ = books(admin)
    saved = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    reply = large_payee(admin, monkeypatch)
    item = items(tap(admin, reply, one_tap(reply, 'suggested_vendor_name'), 'Add'))[0]
    r = write(admin, 'patch', f'/api/tickets/items/{item["id"]}', {'after': {**item['after'], 'paid_through_id': account, 'vendor_id': saved}, 'note': ''})
    assert r.status_code == 200, r.text
    assert drafted(reply)['vendor_id'] == saved and 'suggested_vendor_name' not in drafted(reply)


def test_a_new_supplier_name_must_be_a_name(admin, monkeypatch):
    books(admin)
    reply = large_payee(admin, monkeypatch)
    ask = one_tap(reply, 'suggested_vendor_name')
    r = write(admin, 'post', '/api/chat/answer', {'session_id': reply['session_id'], 'item_id': ask['item_id'], 'field': ask['field'], 'value': 'x', 'label': 'x'})
    assert r.status_code == 422 and 'suggested_vendor_name' not in drafted(reply)


# ---- 2. Approve waits for what the entry needs

def test_the_card_marks_what_an_expense_cannot_be_saved_without(admin, monkeypatch):
    books(admin)
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'amount_paise': 1500000, 'title': 'Tiles', 'date': TODAY})
    shown = fields(chat(admin, f'tiles 15000 for {PROJECT}'))
    assert shown['paid_through_id']['needed'] and shown['vendor_id']['needed'] and shown['paid_through_id']['raw'] is None


def test_a_typed_entry_with_a_gap_is_not_ready(admin):
    books(admin)
    unclear = chat(admin, 'spent 5000 on cement with gst')
    assert items(unclear)[-1]['not_ready'] is True
    assert items(chat(admin, 'spent 500 on cement'))[-1]['not_ready'] is False


def test_a_large_typed_expense_can_name_its_supplier(admin):
    """It used to offer Approve, refuse it for want of a supplier, and give nowhere to choose one."""
    books(admin)
    supplier = db_vendor(admin)
    reply = chat(admin, f'spent 5000 cash on cement for {PROJECT}')
    field = fields(reply)['slots.from_party']
    assert field['needed'] and supplier in [c['value'] for c in field['choices']] and items(reply)[0]['not_ready'] and not items(reply)[0]['problems']
    assert 'needs a saved supplier' in reply['reply']
    item = items(reply)[0]
    r = write(admin, 'patch', f'/api/tickets/items/{item["id"]}', {'after': {**item['after'], 'slots': {**item['after']['slots'], 'from_party': supplier}}, 'note': ''})
    assert r.status_code == 200, r.text
    save(admin, reply)
    assert chat(admin, 'how much did we spend on cement')['reply'].startswith('₹5,000 on cement')


# ---- 4. plain replies

@pytest.mark.parametrize('message, words', [
    ('spent 500 cash on cement', '**₹500 for cement, paid in cash**'),
    ('spent 500 on cement by upi yesterday', '**₹500 for cement, paid from ICICI Current - Fictional, on '),
    ('bought cement for 21000 from Sri Ram Traders', '**₹21,000 for cement from Sri Ram Traders, on credit**'),
    ('received 50000 from Mr Fictional', '**₹50,000 received from Mr Fictional into ICICI Current - Fictional**'),
    ('bought cement for 1000 plus 18% gst from Sri Ram Traders', '**₹1,180 for cement from Sri Ram Traders, on credit, including ₹180 GST**'),
])
def test_the_reply_is_in_plain_words_and_the_lines_stay_on_the_card(admin, message, words):
    books(admin)
    reply = chat(admin, message)
    assert words in reply['reply'] and 'Dr ' not in reply['reply'] and 'Cr ' not in reply['reply'] and 'assumed' not in reply['reply']
    assert items(reply)[-1]['journal'][0]['side'] == 'Dr'


# ---- 6. several entries in one message

@pytest.mark.parametrize('message, parts', [
    ('spent 5000 on cement and 2000 on sand', ['spent 5000 on cement', 'spent 2000 on sand']),
    ('kal cement 5000, sand 2000 cash diya', ['spent 5000 cash on cement kal', 'spent 2000 cash on sand kal']),
    ('paid 5,000 for cement, 2,000 for sand and 900 for tea by upi', ['spent 5,000 upi on cement', 'spent 2,000 upi on sand', 'spent 900 upi on tea']),
    ('spent 5000 on cement and sand', []), ('spent 5000 on cement', []), ('bought 50 bags cement for 21000 and 10 bags sand', []),
    ('paid 5000 to Raju Mistri and 2000 for sand', []), ('spent 5000 on cement and 2000 on sand plus 18% gst', []),
    ('cement 5000, sand 2000', []), ('how much is cement 5000 and sand 2000', []),
])
def test_a_list_of_costs_is_split_only_when_every_part_is_clear(message, parts):
    assert several_spends(message) == parts


def test_two_costs_in_one_message_make_two_entries_with_one_question_each(admin):
    project_id, _ = books(admin)
    reply = chat(admin, f'kal cement 5000, sand 2000 diya for {PROJECT}')
    assert [(i['after']['slots']['amount'], i['after']['slots']['item'], i['after']['slots']['date'], i['after']['project_id']) for i in items(reply)] == [
        (500000, 'cement', YESTERDAY, project_id), (200000, 'sand', YESTERDAY, project_id)]
    assert '2 entries' in reply['reply'] and '₹5,000 for cement' in reply['reply'] and '₹2,000 for sand' in reply['reply']
    assert [a['field'] for a in reply['ask']] == ['slots.settlement', 'slots.date'] and all(len(a['also']) == 1 for a in reply['ask'])
    for field, label in (('slots.date', 'Today'), ('slots.settlement', 'UPI')):
        ask = one_tap(reply, field)
        r = write(admin, 'post', '/api/chat/answer', {'session_id': reply['session_id'], 'item_id': ask['item_id'], 'also': ask['also'], 'field': field,
                                                      'value': next(c['value'] for c in ask['choices'] if c['label'].startswith(label)), 'label': label})
        assert r.status_code == 200, r.text
    assert {(i['after']['slots']['date'], i['after']['slots']['settlement']) for i in items(r.json())} == {(TODAY, 'bank')} and not r.json()['ask']
    with SessionLocal() as db:
        said = db.scalars(select(ChatMessage.content).where(ChatMessage.session_id == reply['session_id'], ChatMessage.speaker == 'user')).all()
    assert said[1:] == ['Today', 'UPI']                 # the tap shows once in the conversation, not once for each entry
    supplier = db_vendor(admin)
    for item in items(r.json()):
        assert item['not_ready'] and next(f for f in item['fields'] if f['key'] == 'slots.from_party')['needed']
        done = write(admin, 'post', '/api/chat/answer', {'session_id': reply['session_id'], 'item_id': item['id'], 'field': 'slots.from_party', 'value': supplier, 'label': supplier})
        assert done.status_code == 200, done.text
    assert not any(i['not_ready'] or i['problems'] for i in items(done.json()))
    save(admin, reply)
    with SessionLocal() as db:
        assert sorted(db.scalars(select(FinanceTextEntry.total_paise))) == [200000, 500000]


def test_one_tap_for_several_drafts_is_only_for_the_day_and_how_it_was_paid(admin, monkeypatch):
    books(admin)
    reply = large_payee(admin, monkeypatch)
    r = write(admin, 'post', '/api/chat/answer', {'session_id': reply['session_id'], 'item_id': reply['item_id'], 'also': [reply['item_id']],
                                                  'field': 'amount_paise', 'value': 100, 'label': '1'})
    assert r.status_code == 422 and drafted(reply)['amount_paise'] == 1500000


def test_one_tap_cannot_reach_a_draft_in_another_conversation(admin):
    books(admin)
    first, second = chat(admin, 'spent 500 on cement'), chat(admin, 'spent 700 on sand')
    ask = one_tap(first, 'slots.settlement')
    r = write(admin, 'post', '/api/chat/answer', {'session_id': first['session_id'], 'item_id': ask['item_id'], 'also': [items(second)[0]['id']],
                                                  'field': ask['field'], 'value': 'bank', 'label': 'UPI'})
    assert r.status_code == 404
    with SessionLocal() as db:
        assert 'settlement' not in db.get(ApprovalTicketItem, items(second)[0]['id']).after_data['slots']


def test_an_amount_left_out_of_the_entry_is_never_silent(admin):
    books(admin)
    reply = chat(admin, 'spent 5000 on cement and the mason also wants 2000')
    assert len(items(reply)) == 1 and '₹2,000' in reply['reply'] and '**not** in this entry' in reply['reply']
    assert 'not** in this entry' not in chat(admin, 'spent 5000 on 50 bags cement on 2026-12-15')['reply']


def test_each_of_several_entries_from_the_ai_gets_the_day_and_is_asked_once(admin, monkeypatch):
    books(admin)
    vendor(admin)
    rows = [{'intent': 'record_cost', 'data': {'project': PROJECT, 'amount_paise': paise, 'title': title, 'vendor': 'ABC Fictional Suppliers', 'date': TODAY}}
            for title, paise in (('Cement', 500000), ('Sand', 200000))]
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: {'intent': 'record_cost', 'data': {}, 'items': rows, 'questions': [], 'provider': 'openai'})
    reply = chat(admin, f'{PROJECT}: kal cement 5000, sand 2000 from ABC Fictional Suppliers')
    assert [i['after']['date'] for i in items(reply)] == [YESTERDAY, YESTERDAY]
    asks = [a for a in reply['ask'] if a['field'] == 'date']
    assert len(asks) == 1 and asks[0]['also'] == [items(reply)[1]['id']]


def test_days_in_a_message_with_several_entries():
    def days(message, *rows):
        got = keep_what_was_said('create_task', {'items': [{'intent': kind, 'data': data} for kind, data in rows]}, message)
        return [(row['data'].get('due_date') or row['data'].get('date'), row.get('unsure_day')) for row in got['items']]
    assert days('paid 5000 for cement yesterday and 2000 for sand', ('record_cost', {'date': TODAY}), ('record_cost', {})) == [(YESTERDAY, None)] * 2
    assert days('kal cement 5000, sand 2000 on 15 Dec', ('record_cost', {'date': '2026-12-15'}), ('record_cost', {})) == [('2026-12-15', None), (None, None)]
    friday = days('order tiles by friday and call the client', ('create_task', {'due_date': '2027-01-04'}), ('create_task', {}))
    assert date.fromisoformat(friday[0][0]).weekday() == 4 or local_today().weekday() == 4   # the studio's day, not the server's
    assert friday[1] == (None, None)


# ---- 7. wider cost questions

def test_months_and_weeks_are_understood():
    today = date(2026, 12, 22)
    asked = read('How much did we spend on cement in March?')
    assert asked == {'thing': 'cement', 'project': None, 'period': 'march'} and _dates('march', today) == (date(2026, 3, 1), date(2026, 3, 31))
    assert read('how much did we spend on cement in feb 2024')['period'] == 'february 2024'
    assert _dates('february 2024', today) == (date(2024, 2, 1), date(2024, 2, 29)) and _dates('december', today) == (date(2026, 12, 1), today)
    assert _dates('march', date(2027, 1, 5)) == (date(2026, 3, 1), date(2026, 3, 31))
    assert _dates('last week', today) == (date(2026, 12, 14), date(2026, 12, 20)) and _dates('this week', today) == (date(2026, 12, 21), today)


@pytest.mark.parametrize('message, who, period', [
    ('How much did we pay ABC Suppliers?', 'ABC Suppliers', None), ('how much have we paid to ABC Suppliers this year', 'ABC Suppliers', 'this year'),
    ('ABC Suppliers ko kitna diya', 'ABC Suppliers', None), ('how much was paid to ABC Suppliers in March', 'ABC Suppliers', 'march'),
])
def test_supplier_payment_questions_are_understood(message, who, period):
    asked = read_payee(message)
    assert (asked['who'], asked['period']) == (who, period)


def test_two_things_are_added_up_with_nothing_counted_twice(admin):
    project_id, _ = books(admin)
    for note, paise in (('Cement', 400000), ('River sand', 90000), ('Cement and sand loading', 10000)):
        spend(admin, project_id, note, paise)
    reply = chat(admin, 'how much did we spend on cement and sand')['reply']
    assert reply.startswith('₹5,000 on cement and sand in all, from 3 saved entries. cement: ₹4,100, sand: ₹1,000.') and 'counted once' in reply


def test_what_was_paid_to_a_supplier_comes_from_the_books(admin, monkeypatch):
    project_id, _ = books(admin)
    spend(admin, project_id, 'Cement', 400000)
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: pytest.fail('the AI must not work out a figure'))
    reply = chat(admin, 'How much did we pay ABC Fictional Suppliers?')['reply']
    assert reply.startswith('₹4,000 paid to ABC Fictional Suppliers in all: ₹4,000 in expenses (1).')
    assert chat(admin, f'how much did we pay ABC Fictional Suppliers for {PROJECT} last month')['reply'].startswith(
        f'No saved payment to ABC Fictional Suppliers at {PROJECT} from ')


def test_supplier_payments_are_only_told_to_people_who_may_see_money(admin, monkeypatch):
    project_id, _ = books(admin)
    spend(admin, project_id, 'Cement', 400000)
    engineer = add_user(admin, 'fictional.engineer', 'site_engineer')
    del engineer
    reply = chat(client_for('fictional.engineer'), 'How much did we pay ABC Fictional Suppliers?')
    assert '4,000' not in reply['reply']
