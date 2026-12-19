"""Second round of daily-job simplifications (fictional data only).

Before: a first invoice took four trips across screens, Books showed about twenty buttons at once, the accounting
screens used words like "Protected INR ledger" and "GRNI", an open quote was labelled "Draft", and the chat's own
"What's pending?" chip only answered about tasks when no AI key was set."""
from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import select

from studioos.db import Party, SessionLocal
from tests.conftest import write
from tests.test_chat_actions import say
from tests.test_v098_universal_accounting import finance_setup, propose, save

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'studioos' / 'static'


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def test_whats_pending_chip_lists_tasks_and_approvals_offline(admin):
    for text in ("What's pending?", 'what is pending', 'Anything pending?'):
        reply = say(admin, text)['reply']
        assert 'tasks' in reply.lower(), (text, reply)
        assert 'approv' in reply.lower(), (text, reply)
    # The chip sends the question it shows, so a person can see what was asked.
    assert "send: \"What's pending?\"" in _js('chat.js')


def test_task_question_keeps_its_assignee_filter(admin):
    from studioos.main import sanitize_ai_data
    kept = sanitize_ai_data('query_tasks', {'project': 'Villa', 'assignee': 'Priya', 'with_approvals': 'yes', 'other': 1})
    assert kept == {'project': 'Villa', 'assignee': 'Priya', 'with_approvals': False}


def test_client_account_opened_from_the_invoice_form_is_picked_up(admin):
    # The new "Open account for <client>" button sends this proposal; once approved, the sales form finds the
    # client's own receivable account without a trip to the chart of accounts.
    company = finance_setup(admin)
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': company, 'standard': 'india_interiors'}))
    r = write(admin, 'post', '/api/books/clients', {'entity_id': company, 'name': 'Round Two Interiors (test)'})
    assert r.status_code == 200, r.text
    write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {})
    with SessionLocal() as db:
        client_id = db.scalars(select(Party.id).where(Party.name == 'Round Two Interiors (test)')).one()

    def client_account():
        options = admin.get('/api/sales/options').json()
        row = next(c for c in options['companies'] if c['id'] == company)
        return row['client_accounts'].get(str(client_id)), row['income_accounts']

    account, income = client_account()
    assert account is None and income
    save(admin, propose(admin, 'finance_open_account', {
        'entity_id': company, 'name': 'Round Two Interiors (test)', 'account_type': 'accounts_receivable'}))
    assert client_account()[0]


def test_invoice_form_offers_the_fix_in_place():
    sales = _js('sales.js')
    assert 'data-sales-action="open-client-account"' in sales
    assert "kind: 'finance_open_account'" in sales and "account_type: 'accounts_receivable'" in sales
    assert 'function salesKeepForm' in sales            # what was typed survives the approval
    assert 'function salesSetupNotice' in sales and 'Set up accounts' in sales
    assert "senseOfferImmediateReview(r.ticket_id, 'Chart of accounts ready for approval')" in _js('chart.js')


def test_open_quote_is_called_open_not_draft():
    sales = _js('sales.js')
    assert "['open','Open']" in sales.replace(' ', '')
    assert "['draft','Draft']" not in sales.replace(' ', '')


def test_books_shows_fewer_buttons_with_the_rest_under_more():
    books = _js('books.js')
    # The old "quick switch" row repeated the Money tabs and was removed (one row of tabs, not two), so the bar starts at the actions.
    assert 'const quickSwitch' not in books
    bar = books[books.index('const addBillBtn'):books.index("(ap === 'vendor' ? bkVendorFormHtml()")]
    top, more = bar.split('<details class="money-more"', 1)
    visible = len(re.findall(r'<button type="button"', top))
    assert visible <= 10, visible                       # was 21 buttons in a row
    for action in ('data-sense-new="vendor"', 'data-sense-new="client"', 'data-sense-new="journal"',
                   'data-sense-new="transfer"', 'data-bk="open-vendor-credit"', 'data-sense-new="paid"'):
        assert action in more, action
    assert '.money-more-menu' in (STATIC / 'money.css').read_text(encoding='utf-8')


def test_accounting_screens_use_plain_words():
    universal = _js('universal.js')
    for jargon in ('Protected INR ledger', 'GRNI', 'Ledger assurance', 'Integrity findings',
                   'PostgreSQL concurrency', 'AP control'):
        assert jargon not in universal, jargon
    nav = _js('nav.js')
    assert "label: 'Accounting and setup'" in nav and 'Ledger & setup' not in nav
    for name in ('chat_actions.py', 'chat_actions_finance.py', 'chat_screens.py', 'chat_app_help.py'):
        assert 'Ledger & setup' not in (ROOT / 'studioos' / name).read_text(encoding='utf-8'), name
