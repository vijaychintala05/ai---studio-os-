"""What everyday words must not get wrong in chat: "kal", how it was paid, who was paid, and what was spent. All fictional."""
import io
import json
import urllib.error
from datetime import date, timedelta

import anyio
import pytest
from sqlalchemy import select

from studioos import agent_chat, agent_loop, provider_stream, providers
from studioos.chart_of_accounts import local_today
from studioos.chat_forms import kal_day
from studioos.cost_question import read
from studioos.db import FinanceExpense, Party, ProjectMember, SessionLocal
from studioos.views_core import classify

from .conftest import write
from .test_agent_chat_wiring import scripted  # noqa: F401  (fixture)
from .test_chat_quick_form import choices, drafted, expense_form, model_says, save, send_expense
from .test_v0100_one_graph import add_user, client_for
from .test_v0914_chart_of_accounts import approve, books, chat
from .test_v098_universal_accounting import propose, save as universal_save, vendor

PROJECT = 'Fictional Project A'
YESTERDAY, TODAY, TOMORROW = ((local_today() + timedelta(days=n)).isoformat() for n in (-1, 0, 1))


def tap(admin, reply, ask, label):
    value = next(c['value'] for c in ask['choices'] if c['label'].startswith(label))
    r = write(admin, 'post', '/api/chat/answer', {'session_id': reply['session_id'], 'item_id': ask['item_id'], 'field': ask['field'],
                                                  'value': value, 'label': label})
    assert r.status_code == 200, r.text
    return r.json()


def one_tap(reply, field):
    return next((a for a in reply.get('ask') or [] if a.get('tap') and a['field'] == field), None)


def fields(reply):
    return {f['key']: f for f in reply['preview']['items'][0]['fields']}


# ---- "kal"

@pytest.mark.parametrize('message, planned, expected', [
    ('kal cement 5000 diya', False, '2026-12-21'), ('kal tiles order karna hai', True, '2026-12-23'),
    ('kal 5000 dena hoga', False, None), ('paid 5000 yesterday, not kal', False, None), ('5000 for cement', False, None),
])
def test_kal_is_yesterday_for_money_and_tomorrow_for_work(message, planned, expected):
    assert kal_day(message, planned=planned, today=date(2026, 12, 22)) == expected


def test_kal_on_an_expense_is_asked_with_one_tap_and_never_dated_today(admin, monkeypatch):
    books(admin)
    vendor(admin)
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'amount_paise': 500000, 'title': 'Cement', 'vendor': 'ABC Fictional Suppliers', 'date': TODAY})
    reply = chat(admin, f'{PROJECT} ka cement ABC Fictional Suppliers ko kal 5000 diya')
    assert drafted(reply)['date'] == YESTERDAY and fields(reply)['date']['marker'] == 'guessed'
    ask = one_tap(reply, 'date')
    assert [c['label'].split(',')[0] for c in ask['choices']] == ['Yesterday', 'Today']
    after = tap(admin, reply, ask, 'Today')
    assert drafted(reply)['date'] == TODAY and one_tap(after, 'date') is None


def test_kal_can_be_answered_while_other_details_are_still_blank(admin, monkeypatch):
    books(admin)
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'amount_paise': None, 'title': 'Cement', 'date': None})
    reply = chat(admin, f'kal cement liya for {PROJECT}')
    tap(admin, reply, one_tap(reply, 'date'), 'Yesterday')
    assert drafted(reply)['date'] == YESTERDAY


def test_kal_on_a_task_is_tomorrow_until_tapped(admin, monkeypatch):
    books(admin)
    model_says(monkeypatch, 'create_task', {'project': PROJECT, 'title': 'Order tiles', 'due_date': None})
    reply = chat(admin, f'kal tiles order karna hai for {PROJECT}')
    assert drafted(reply)['due_date'] == TOMORROW and one_tap(reply, 'due_date')


def test_kal_on_a_typed_money_entry_is_asked_and_left_out_of_what_was_bought(admin):
    books(admin)
    reply = chat(admin, f'Spent 5000 kal on cement for {PROJECT}')
    slots = drafted(reply)['slots']
    assert (slots['date'], slots['item']) == (YESTERDAY, 'cement')
    after = tap(admin, reply, one_tap(reply, 'slots.date'), 'Today')
    assert drafted(reply)['slots']['date'] == TODAY and one_tap(after, 'slots.date') is None


# ---- how it was paid

def test_cash_is_asked_not_assumed_in_silence(admin):
    books(admin)
    reply = chat(admin, f'Spent 5000 on cement for {PROJECT}')
    assert 'did not say how it was paid' in reply['reply'] and 'assumed' not in reply['reply'].lower()
    after = tap(admin, reply, one_tap(reply, 'slots.settlement'), 'UPI')
    assert drafted(reply)['slots']['settlement'] == 'bank' and one_tap(after, 'slots.settlement') is None
    assert one_tap(chat(admin, f'Spent 5000 cash on cement for {PROJECT}'), 'slots.settlement') is None


def test_the_next_typed_entry_suggests_how_the_last_one_was_paid(admin):
    books(admin)
    first = chat(admin, f'Spent 1500 by bank on cement for {PROJECT}')
    done = approve(admin, first, ('duplicate', 'amount'))
    assert done.status_code == 200, done.text
    again = chat(admin, f'Spent 700 on sand for {PROJECT}')
    assert drafted(again)['slots']['settlement'] == 'bank' and fields(again)['slots.settlement']['marker'] == 'suggested'
    assert one_tap(again, 'slots.settlement') is None


# ---- what was bought, and who was paid

def expense_said(admin, monkeypatch, message, **data):
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'date': TODAY, **data})
    return chat(admin, message)


@pytest.mark.parametrize('title, category, shown', [
    (None, 'Other', 'Cement'), ('Material', 'Material', 'Cement'), ('River sand', 'Other', 'River sand'), (None, 'Electrical', 'Electrical'),
])
def test_the_card_says_what_was_bought(admin, monkeypatch, title, category, shown):
    books(admin)
    vendor(admin)
    reply = expense_said(admin, monkeypatch, f'gave ABC Fictional Suppliers 1500 for cement at {PROJECT}',
                         title=title, category=category, vendor='ABC Fictional Suppliers', amount_paise=150000)
    assert drafted(reply)['note'].startswith(shown)


def test_a_small_payee_is_filled_in_and_can_be_saved(admin, monkeypatch):
    project_id, _ = books(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    reply = expense_said(admin, monkeypatch, f'gave Raju Mistri 1500 for tiling at {PROJECT}', title='Tiling', vendor='Raju Mistri', amount_paise=150000)
    item = reply['preview']['items'][0]
    shown = fields(reply)
    assert (shown['no_vendor_name']['display'], shown['vendor_id']['marker']) == ('Raju Mistri', 'empty') and 'no_vendor' not in shown
    r = write(admin, 'patch', f"/api/tickets/items/{item['id']}", {'after': {**item['after'], 'paid_through_id': account}, 'note': ''})
    assert r.status_code == 200, r.text
    save(admin, reply)
    with SessionLocal() as db:
        row = db.scalar(select(FinanceExpense))
        assert (row.no_vendor_name, row.vendor_id) == ('Raju Mistri', None)


def test_money_given_to_a_mistri_is_an_expense_not_a_bill_payment(admin, monkeypatch):
    """What a live model answered on 22 Dec 2026: record_payment, and three questions about an invoice and a bank."""
    books(admin)
    said = {'invoice_number': None, 'amount_paise': 150000, 'reference': 'Mistri payment', 'date': None, 'supplier': 'Mistri', 'project': PROJECT}
    model_says(monkeypatch, 'record_payment', said, ["What is the invoice number for the mistri's bill?"])
    reply = chat(admin, f'mistri ko 1500 diye aaj {PROJECT}')
    now = drafted(reply)
    assert (now['amount_paise'], now['no_vendor_name'], now['date']) == (150000, 'Mistri', TODAY)
    vendor(admin)
    model_says(monkeypatch, 'record_payment', {**said, 'supplier': 'ABC Fictional Suppliers'})
    assert not chat(admin, 'ABC Fictional Suppliers ko 1500 diye').get('item_id')      # a saved supplier may have a bill: still asked


@pytest.mark.parametrize('message, kind', [('mistri ko 3000 diye aaj', 'entry'), ('kal 1200 ka cement liya', 'entry'),
                                           ('mistri ko kitna diya?', 'question'), ('tiles ke liye 500', 'unsure')])
def test_everyday_hinglish_money_is_something_to_record(message, kind):
    assert classify(message)['kind'] == kind


def test_a_supplier_and_a_small_payee_replace_each_other(admin, monkeypatch):
    project_id, _ = books(admin)
    supplier = vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    reply = expense_said(admin, monkeypatch, f'gave Raju Mistri 1500 for tiling at {PROJECT}', title='Tiling', vendor='Raju Mistri', amount_paise=150000)
    item = reply['preview']['items'][0]
    path = f"/api/tickets/items/{item['id']}"
    base = {**item['after'], 'paid_through_id': account}
    assert write(admin, 'patch', path, {'after': {**base, 'vendor_id': supplier}, 'note': ''}).status_code == 200
    now = drafted(reply)
    assert now['vendor_id'] == supplier and not now.get('no_vendor') and not now.get('no_vendor_name')
    assert write(admin, 'patch', path, {'after': {**now, 'no_vendor_name': 'Fictional Tea Stall'}, 'note': ''}).status_code == 200
    now = drafted(reply)
    assert (now['vendor_id'], now['no_vendor'], now['no_vendor_name']) == (None, True, 'Fictional Tea Stall')


def test_a_large_payment_to_an_unknown_payee_says_what_to_do(admin, monkeypatch):
    books(admin)
    reply = expense_said(admin, monkeypatch, f'gave Raju Mistri 15000 for tiling at {PROJECT}', title='Tiling', vendor='Raju Mistri', amount_paise=1500000)
    assert not drafted(reply).get('no_vendor')
    assert any('Raju Mistri is not one of your suppliers' in flag and '₹2,000' in flag for flag in reply['preview']['items'][0]['flags'])


def test_a_name_close_to_a_saved_supplier_is_never_called_unregistered(admin, monkeypatch):
    books(admin)
    vendor(admin)
    reply = expense_said(admin, monkeypatch, f'gave ABC 1500 for tiles at {PROJECT}', title='Tiles', vendor='ABC', amount_paise=150000)
    assert not drafted(reply).get('no_vendor')


def test_the_shortcut_form_takes_a_small_payee(admin):
    project_id, _ = books(admin)
    form = expense_form(admin, project_id)
    account = choices(form, 'paid_through_id')[0]['value']
    assert any(f['key'] == 'no_vendor_name' for f in form['fields'])
    r = send_expense(admin, project_id, amount_paise=9000, paid_through_id=account, note='Tea', no_vendor_name='Fictional Tea Stall')
    assert r.status_code == 200, r.text
    assert 'Fictional Tea Stall' in r.json()['preview']['items'][0]['line']


# ---- how much did we spend

@pytest.mark.parametrize('message, thing, project, period', [
    ('How much did we spend on cement for Fictional Villa?', 'cement', 'Fictional Villa', None),
    ('how much have we spent on cement this month', 'cement', None, 'this month'),
    ('What did we spend on river sand at Fictional Villa last month?', 'river sand', 'Fictional Villa', 'last month'),
    ('How much was spent on cement for this project for Fictional Villa', 'cement', 'Fictional Villa', None),
    ('Fictional Villa mein cement pe kitna kharcha hua', 'cement', 'Fictional Villa', None),
])
def test_cost_questions_are_understood(message, thing, project, period):
    assert read(message, ['Fictional Villa']) == {'thing': thing, 'project': project, 'period': period}


@pytest.mark.parametrize('message', [
    'How much did we spend on Fictional Villa?', 'How much did we spend on this project?', 'how much did we spend on cement at Unknown Place',
    'spent 5000 on cement', 'how much budget is left', 'how much did we spend on cement since March', 'how much did we spend on cement or steel',
])
def test_other_questions_are_left_to_the_rest_of_chat(message):
    assert read(message, ['Fictional Villa']) is None


def spend(admin, project_id, note, paise, day=TODAY, category=None):
    with SessionLocal() as db:
        supplier = db.scalar(select(Party.id).where(Party.name == 'ABC Fictional Suppliers'))
    supplier = supplier or vendor(admin)
    account = choices(expense_form(admin, project_id), 'paid_through_id')[0]['value']
    r = send_expense(admin, project_id, key=f'fictional-{note}-{paise}', amount_paise=paise, vendor_id=supplier, paid_through_id=account, note=note, date=day)
    assert r.status_code == 200, r.text
    save(admin, r.json())


def test_chat_adds_up_cement_from_the_books_without_the_ai(admin, monkeypatch):
    project_id, _ = books(admin)
    spend(admin, project_id, 'Cement 10 bags', 400000)
    spend(admin, project_id, 'River sand', 90000)
    done = approve(admin, chat(admin, f'Spent 1500 cash on cement for {PROJECT}'), ('duplicate', 'amount'))
    assert done.status_code == 200, done.text
    monkeypatch.setattr('studioos.main.extract', lambda *a, **kw: pytest.fail('the AI must not work out a figure'))
    reply = chat(admin, f'How much did we spend on cement for {PROJECT}?')['reply']
    assert reply.startswith(f'₹5,500 on cement at {PROJECT}, from 2 saved entries.')
    assert chat(admin, 'how much have we spent on marble')['reply'].startswith('No saved cost names marble')
    scoped = write(admin, 'post', '/api/chat', {'message': 'How much did we spend on sand for this project?', 'project_id': project_id}).json()
    assert scoped['reply'].startswith(f'₹900 on sand at {PROJECT}, from 1 saved entry.')


def test_an_undone_expense_is_not_counted(admin):
    project_id, _ = books(admin)
    spend(admin, project_id, 'Cement', 400000)
    with SessionLocal() as db:
        expense = db.scalar(select(FinanceExpense.id))
    universal_save(admin, propose(admin, 'finance_reverse_expense', {'expense_id': expense, 'reason': 'Fictional mistake'}))
    assert chat(admin, 'how much did we spend on cement')['reply'].startswith('No saved cost names cement')


def test_costs_are_only_told_to_people_who_may_see_money(admin, monkeypatch):
    project_id, _ = books(admin)
    spend(admin, project_id, 'Cement', 400000)
    engineer = add_user(admin, 'fictional.engineer', 'site_engineer')
    with SessionLocal() as db:
        db.add(ProjectMember(project_id=project_id, user_id=engineer))
        db.commit()
    model_says(monkeypatch, 'unknown', {})
    reply = chat(client_for('fictional.engineer'), f'How much did we spend on cement for {PROJECT}?')
    assert '4,000' not in json.dumps(reply)


# ---- a busy AI service

def busy(headers=None, text=''):
    return urllib.error.HTTPError('https://example.test', 429, 'busy', headers or {}, io.BytesIO(text.encode()))


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def ask_busy(monkeypatch, outcomes):
    waits = []
    monkeypatch.setattr(providers._time, 'sleep', waits.append)

    def urlopen(req, timeout=0):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return Reply(b'{"ok": true}')

    monkeypatch.setattr(providers.request, 'urlopen', urlopen)
    return waits


def test_a_short_wait_is_waited_out(monkeypatch):
    waits = ask_busy(monkeypatch, [busy({'retry-after': '3'}), busy(text='{"error":{"message":"Please try again in 1.5s."}}'), 'ok'])
    assert providers._post_json('https://example.test', {}, {}) == {'ok': True} and waits == [3.5, 2.0]


@pytest.mark.parametrize('error', [busy(), busy({'retry-after': '3600'}), busy(text='try again in 7m12s'), busy({'retry-after': 'nan'})])
def test_a_long_or_unknown_wait_is_told_at_once(monkeypatch, error):
    waits = ask_busy(monkeypatch, [error])
    with pytest.raises(RuntimeError, match='HTTP 429'):
        providers._post_json('https://example.test', {}, {})
    assert waits == []


def test_a_streamed_answer_waits_too(monkeypatch):
    import httpx
    seen, waits = [], []

    def handler(request):
        seen.append(1)
        if len(seen) == 1:
            return httpx.Response(429, headers={'retry-after': '2'}, text='{}')
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"hello"}}]}\n\ndata: [DONE]\n\n')

    real = httpx.AsyncClient
    monkeypatch.setattr(provider_stream.httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def nap(seconds):
        waits.append(seconds)

    async def preview(text):
        pass

    async def run():
        with monkeypatch.context() as patch:
            patch.setattr(provider_stream.anyio, 'sleep', nap)
            return await provider_stream.read_stream('groq', 'https://example.test', {}, {}, preview)

    assert anyio.run(run)[0] == 'hello' and waits == [2.5]


# ---- assistant mode

def test_with_cards_off_the_ordinary_chat_makes_the_draft(admin, scripted, monkeypatch):  # noqa: F811
    """The assistant used to tell the owner that their role could not record an expense."""
    books(admin)
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: pytest.fail('there is no card for the assistant to draft on'))
    reply = chat(admin, f'Spent 5000 cash on cement for {PROJECT}')
    assert reply['item_id'] and 'role' not in reply['reply']


def test_with_cards_off_the_assistant_still_answers_questions(monkeypatch):
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CARDS', 'false')
    assert agent_chat.enabled('claude', 'Show my projects') and not agent_chat.enabled('claude', 'spent 500 on tea')
    assert 'Never say that their role' in agent_chat.CARDS_OFF_NOTE


def test_when_the_assistant_runs_out_of_lookups_the_ordinary_chat_answers(admin, scripted, monkeypatch):  # noqa: F811
    books(admin)
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS', 'CHAT_CARDS'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')
    monkeypatch.setattr(agent_chat, 'answer', lambda *a, **k: (agent_loop.LIMIT_REPLY, []))
    assert chat(admin, f'Spent 5000 cash on cement for {PROJECT}')['item_id']


def test_an_expense_the_assistant_left_incomplete_gets_a_form_not_a_dead_end(admin, scripted, monkeypatch):  # noqa: F811
    """A live model proposed the expense without a payee; the reply was "Choose a supplier ... No record changed"."""
    project_id, _ = books(admin)
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS', 'CHAT_CARDS'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')

    def answer(db, user, message, *args, sink, **kw):
        sink['proposals'] = [{'key': 'costs', 'kind': 'finance_expense', 'payload': {'project_id': project_id, 'amount_paise': 120000, 'date': TODAY}}]
        return 'It is ready on the card below.', []

    monkeypatch.setattr(agent_chat, 'answer', answer)
    monkeypatch.setattr('studioos.main.validate_item', lambda db, item: (_ for _ in ()).throw(ValueError('Choose a supplier.')))
    monkeypatch.setattr('studioos.main.agent_drafts_action_keys', lambda: {'costs'})
    model_says(monkeypatch, 'record_cost', {'project': PROJECT, 'amount_paise': 120000, 'title': 'Tea', 'date': None})
    reply = chat(admin, f'chai 1200 diya, {PROJECT}')
    assert drafted(reply)['note'] == 'Tea'


def test_the_assistant_gets_the_dates_and_the_records_named(admin, scripted, monkeypatch):  # noqa: F811
    project_id, _ = books(admin)
    seen = {}
    for name in ('AGENT_CHAT', 'AGENT_DRAFTS', 'CHAT_CARDS'):
        monkeypatch.setenv('STUDIOOS_' + name, 'true')

    def run(*args, **kw):
        seen.update(kw)
        return 'ok'

    monkeypatch.setattr(agent_loop, 'run', run)
    chat(admin, f'Order tiles for {PROJECT} by the end of the week')
    assert f'Today is {local_today():%A} {TODAY}' in seen['system'] and TOMORROW in seen['system']
    assert f'"id": {project_id}, "name": "{PROJECT}"' in seen['system']


def test_the_assistant_keeps_the_day_the_person_said():
    day = local_today() + timedelta(days=3)
    wrong = (day - timedelta(days=1)).isoformat()
    args, unsure = agent_chat.mind_the_day('create_task', {'title': 'x', 'due_date': wrong}, f'order tiles by {day:%A}')
    assert (args['due_date'], unsure) == (day.isoformat(), None)
    said = agent_chat.say_the_right_day('Order tiles, due Friday 2026\u201112\u201127.', '2026-12-27', '2026-12-25')     # a live model's words
    assert '27' not in said and said.endswith('The due date on the card is Friday 25 Dec 2026.')
    args, unsure = agent_chat.mind_the_day('costs', {'date': TODAY}, 'kal cement 5000 diya')
    assert (args['date'], unsure) == (YESTERDAY, 'date')
