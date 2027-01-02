"""Sensy's lists, the greeting's count, "Undo save", and alerts that say enough and open the right page. Fictional data only."""
import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos import business_notices, chat_ux, email_notices, improve_core, mywork_core, notifications
from studioos.db import ApprovalTicket, NotificationEvent, SessionLocal, User
from studioos.notification_core import has_amount, names_amount
from studioos.providers import offline_parse

from .conftest import approved_form, write
from .test_email_notices_and_calendar import _fresh, ist, person  # noqa: F401
from .test_v098_universal_accounting import finance_setup, project, propose, save, vendor

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


# ------------------------------------------------------------------ Sensy

def ask(admin, words):
    return write(admin, 'post', '/api/chat', {'message': words}).json()['reply']


def test_my_open_tasks_are_mine_and_say_how_many_there_are(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Villa List', 'budget': '10000'}).json()['id']
    me = admin.get('/api/auth/me').json()['user']['username']
    for n in range(12):
        approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': f'Mine {n}', 'assignee': me, 'due_date': f'2027-01-{28 - n:02d}'})
    approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Not mine', 'assignee': 'Someone Else'})
    said = ask(admin, 'Show my open tasks')
    assert 'Your open tasks (the first 10 of 12):' in said and 'Not mine' not in said
    assert said.index('Mine 11') < said.index('Mine 10') and 'Mine 0 ' not in said       # soonest due first
    assert 'Villa List' in said and '(open)' not in said


def test_pending_approvals_are_read_in_words(admin):
    pid = project(admin)
    write(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Order tiles'})
    said = ask(admin, 'Show pending approvals')
    assert 'Requests waiting for approval (1):' in said and 'Order tiles' in said
    assert '{' not in said and 'draft)' not in said and 'reviewed as' not in said


@pytest.mark.parametrize('words, title', [
    ('Create a task to call the tile supplier on Monday', 'Call the tile supplier on Monday'),
    ('Add a task to order tiles', 'Order tiles'),
    ('Add a task: buy tiles', 'buy tiles'),
    ('Create a task to Ravi for painting', 'to Ravi for painting'),        # a person's name is not an instruction
])
def test_a_task_is_named_by_what_is_to_be_done(words, title):
    assert offline_parse(words, [], [])['data']['title'] == title


def test_a_draft_reply_counts_only_what_this_message_made():
    old = [{'id': n, 'status': 'pending', 'item_type': 'create_task', 'after': {'title': f'Old {n}'}, 'title': 'Task'} for n in (1, 2)]
    new = {'id': 3, 'status': 'pending', 'item_type': 'create_task', 'after': {'title': 'New'}, 'title': 'Task'}
    alone = chat_ux.draft_summary([new], [])
    assert chat_ux.draft_summary([*old, new], [], {3}) == alone + ' 2 earlier drafts are still open on the same card.'
    assert '3' in chat_ux.draft_summary([*old, new], [], {1, 2, 3})


def test_the_greeting_counts_requests_as_home_does_and_names_timesheets_apart():
    def item(n, kind):
        return {'id': f'x:{n}', 'work_type': kind, 'sections': ['approvals'], 'title': f'Fictional {n}', 'can_decide': True, 'amount_paise': None, 'status': 'open',
                'dependency': {'blocked_by': []}, 'priority': 'Medium', 'due_date': None}
    def said(*kinds):
        lines = mywork_core.daily_brief('Fictional', [item(n, k) for n, k in enumerate(kinds)], dt.date(2026, 12, 26), 9, 'admin')['lines']
        return ' '.join(line['text'] for line in lines)
    assert '2 approvals waiting for your decision, and 1 timesheet to check.' in said('approval', 'approval', 'timesheet_approval')
    assert '1 approval waiting for your decision.' in said('approval')
    both = said('timesheet_approval', 'timesheet_approval')
    assert '2 timesheets to check.' in both and 'approval' not in both


# ------------------------------------------------------------------ Undo save

def test_undo_is_offered_only_where_it_works_and_else_says_what_to_do(admin):
    made = write(admin, 'post', '/api/projects', {'name': 'Villa Undo', 'budget': '10000'}).json()['ticket_id']
    def view(ticket):
        return admin.get(f'/api/tickets/{ticket}').json()
    assert 'can_undo' not in view(made)                                       # nothing is saved yet
    assert write(admin, 'post', f'/api/tickets/{made}/approve-and-save', {'confirmed': ['duplicate', 'amount']}).status_code == 200
    assert view(made)['can_undo'] is True and view(made)['undo_note'] == ''
    finance_setup(admin)
    with SessionLocal() as db:
        company = db.scalar(select(ApprovalTicket.id).order_by(ApprovalTicket.id.desc()))
    seen = view(company)
    assert seen['can_undo'] is False and 'Change it again where you set it' in seen['undo_note']
    assert write(admin, 'post', f'/api/tickets/{company}/reverse', {'reason': 'Fictional reason to undo'}).status_code == 409
    page = (STATIC / 'app.js').read_text()
    assert "t.can_undo?`<button class=\"btn btn-danger\" data-action=\"reverse-ticket\"" in page and 'esc(t.undo_note)' in page


def test_a_saved_purchase_order_says_where_to_change_it(admin):
    ent, supplier, pid = finance_setup(admin), vendor(admin), project(admin)
    save(admin, propose(admin, 'finance_po', {'entity_id': ent, 'supplier_id': supplier, 'project_id': pid, 'po_number': 'FICT-UNDO', 'amount_paise': 1000}))
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket.id).order_by(ApprovalTicket.id.desc()))
    assert 'open Money, Purchase orders and use the buttons beside the order' in admin.get(f'/api/tickets/{ticket}').json()['undo_note']


# ------------------------------------------------------------------ alerts

def test_a_year_or_a_code_is_not_money_but_money_still_is():
    for words in ('Working drawing T00043', 'Leave on 4 May 2027', 'PO-1204 is late', 'Site measurement T00066 due 2 Jan 2027'):
        assert not names_amount(words), words
    for words in ('₹5', 'Rs. 200', 'Pay 45000 today', '1,58,504 over', '2 lakh', '2027/- to pay', 'INR 9', '2500 rupees'):
        assert names_amount(words), words
    assert has_amount('Leave on 4 May 2027')           # the lock screen rule stays strict


def test_switching_email_on_sends_one_email_for_the_old_notices():
    mail = improve_core.FakeSender()
    with SessionLocal() as db:
        u = person(db, 'fictional_backlog')
        for n in range(8):
            notifications.send(db, [u.id], kind=f'fictional:{n}', urgency='needs_action', title='A task was given to you', body=f'Fictional task {n}', at=ist(9))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11)) == 1
        assert '8 notices came before email was switched on' in mail.sent[0]['text']
        notifications.send(db, [u.id], kind='fictional:new', urgency='needs_action', title='A task was given to you', body='Fictional new task', at=ist(11, 5))
        db.commit()
        assert email_notices.deliver_due(db, mail=mail, at=ist(11, 6)) == 1 and 'Fictional new task' in mail.sent[1]['text']


def test_nobody_is_told_that_they_approved_their_own_request(admin):
    approved_form(admin, 'post', '/api/projects', {'name': 'Villa Own', 'budget': '10000'})
    with SessionLocal() as db:
        business_notices.approvals(db, dt.date(2026, 12, 26))
        db.commit()
        assert not [e for e in db.scalars(select(NotificationEvent)) if 'approved' in e.title.lower()]


def test_every_notice_link_opens_a_page_not_home():
    source = (STATIC.parent / 'business_notices.py').read_text()
    calls = [part for part in source.split('_once(db, ')[1:]]
    for title in ('Supplier bills are past due', 'Invoices are past due', 'A project budget has been passed', 'Your team has overdue tasks', 'A client wrote to you'):
        (call,) = [c for c in calls if title in c]
        assert "'/#/" in call[:500], title


# ------------------------------------------------------------------ the page

def test_screens_say_and_place_things_right():
    notify, uikit, forms = ((STATIC / f).read_text() for f in ('notify.js', 'uikit.css', 'forms_ui.js'))
    assert 'Get an alert on this ${device} when something needs you.' in notify and "'computer'" in notify
    assert '.has-stack' in uikit and "contains('field-error')" in forms
    assert '.g-form>.form-summary' in (STATIC / 'styles.css').read_text()
    chat = (STATIC / 'chat.css').read_text()
    assert '.cx-card .cx-fields { grid-template-columns: repeat(auto-fit' in chat and '.cx-card .cx-fields { grid-template-columns: 1fr 1fr; }' not in chat
    books = (STATIC / 'books.js').read_text()
    assert books.count('data-label="Bill"') == 1 and 'w-table w-table-stack' in books
    assert "BM_PAGES[state.bm?.page]?.[0]) || v[0]" in (STATIC / 'reports.js').read_text()
    assert 'function uLedgerNothing(' in (STATIC / 'universal.js').read_text()
    portal = (STATIC / 'portal_admin.js').read_text()
    assert portal.index("/chat`, {body: g('body')})") < portal.index('if (state.pa.inbox?.unread) await paPost')
