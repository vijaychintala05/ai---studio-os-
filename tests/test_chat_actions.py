"""Chat actions for the bookkeeping features: role rules, link-only sensitive screens, drafts for approval, and the
ontology / taxonomy that describes them. Fictional data only."""
import re
from pathlib import Path

import pytest

from studioos.chat_actions import ACTIONS, DOC_LABEL, DOCUMENT_STATUSES, PAYMENT_ROW_KINDS, SCREENS, actions_for, screens_for
from studioos.db import Config, GLAccount, SalesReceipt, SessionLocal, User
from studioos.ontology_context import build_ai_context
from studioos.security import FINANCE_WRITE
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m2_pay_bills import _create_approved_bill
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_pdf_templates import approve
from tests.test_v018_time_app import staff

ROOT = Path(__file__).resolve().parent.parent
ALL_ROLES = ('admin', 'manager', 'accounts', 'architect', 'site_engineer', 'viewer')


def say(client, text):
    r = write(client, 'post', '/api/chat', {'message': text})
    assert r.status_code == 200, r.text
    return r.json()


def links_of(reply):
    return reply.get('links') or []


# ---- documentation and taxonomy cannot drift from the code ---------------------------------------------------

def test_ontology_documents_every_action_screen_and_governed_name():
    text = (ROOT / 'ONTOLOGY.md').read_text(encoding='utf-8')
    for action in ACTIONS:
        assert f"`{action['key']}`" in text, action['key']
    for _, view, label, _, _ in SCREENS:
        assert f'`{view}`' in text and label in text
    for word in (*DOC_LABEL.values(), *PAYMENT_ROW_KINDS, *DOCUMENT_STATUSES):
        assert word in text, word
    nav = (ROOT / 'studioos' / 'static' / 'nav.js').read_text(encoding='utf-8')
    for _, view, _, _, _ in SCREENS:
        assert f"view: '{view}'" in nav, f'{view} is not a screen the menu knows'


def test_every_action_is_limited_to_the_roles_of_its_screen():
    by_key = {a['key']: a for a in ACTIONS}
    for key in ('open_pdf', 'payment_history', 'overdue_invoices', 'remind_client', 'record_client_receipt'):
        assert tuple(by_key[key]['roles']) == tuple(FINANCE_WRITE), key
    assert set(by_key['open_statement']['roles']) == {'admin', 'accounts', 'manager'}
    assert by_key['go_to_screen']['kind'] == 'screen' and by_key['capabilities']['roles'] is None and by_key['record_client_receipt']['kind'] == 'draft'
    assert all(a['kind'] in ('read', 'draft', 'screen') for a in ACTIONS)


def test_ai_context_lists_only_what_the_role_may_use(admin):
    with SessionLocal() as db:
        boss = db.query(User).filter_by(username='admin').one()
        ctx = build_ai_context(db, boss)
        assert {a['key'] for a in ctx['chat_actions']} == {a['key'] for a in ACTIONS}
        assert {s['view'] for s in ctx['screens_chat_can_link_to']} == {s[1] for s in SCREENS}
        assert ctx['pdf_document_kinds'] and ctx['payment_history_row_kinds'] == list(PAYMENT_ROW_KINDS)
    site, _ = staff(admin, 'site.ctxactions', 'site_engineer')
    try:
        with SessionLocal() as db:
            eng = db.query(User).filter_by(username='site.ctxactions').one()
            eng_keys = {a['key'] for a in actions_for(eng)}
            assert 'go_to_screen' in eng_keys and 'capabilities' in eng_keys and 'site_expense_draft' in eng_keys
            assert not (eng_keys & {'open_pdf', 'sales_summary', 'books_bills_due', 'books_reports', 'record_client_receipt'})
            assert screens_for(eng) == []
    finally:
        site.close()


# ---- books data shared by the next tests --------------------------------------------------------------------

@pytest.fixture
def books(admin):
    entity_id, vendor_id, acc1, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    _create_approved_bill(admin, entity_id, vendor_id, acc1, proj_id, 'FICT-CHAT-B1', '2026-11-01', '2026-12-01', 30, 100_000)
    due = admin.get('/api/books/bills-due').json()
    bill = (due['overdue'] + due['due_this_week'] + due['due_later'])[0]
    pay_account = due['paying_accounts'][str(entity_id)][0]
    r = write(admin, 'post', '/api/books/pay-selected', {
        'entity_id': entity_id, 'paid_through_id': pay_account['id'], 'payment_date': '2026-11-10', 'payment_reference': 'FICT-CHAT-PAY1',
        'items': [{'kind': 'direct_bill', 'bill_id': bill['bill_id'], 'amount_paise': 30_000}]})
    approve(admin, r.json()['ticket_id'])
    inv = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': 'INV-CHAT-1',
        'invoice_date': '2026-10-01', 'due_date': '2026-10-31', 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391', 'quantity': 1,
                   'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    approve(admin, inv.json()['ticket_id'])
    invoice_id = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices'][0]['id']
    with SessionLocal() as db:
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first()
        bank_name, bank_id = bank.name, bank.id
    return {'entity': entity_id, 'bill': bill['bill_id'], 'invoice': invoice_id, 'bank': bank_name, 'bank_id': bank_id}


# ---- reads: same answers and same permission as the screens ---------------------------------------------------

def test_pdf_links_open_only_for_roles_that_may_open_them(admin, books):
    link_for = {
        'invoice': ('open invoice INV-CHAT-1', f"/api/sales/invoices/{books['invoice']}/pdf"),
        'bill': ('open bill FICT-CHAT-B1 with payments', f"/api/books/bills/{books['bill']}/pdf?payments=true"),
        'without': ('show bill FICT-CHAT-B1 without payment history', f"/api/books/bills/{books['bill']}/pdf?payments=false"),
    }
    for text, expected in link_for.values():
        reply = say(admin, text)
        assert [l['href'] for l in links_of(reply)] == [expected] and links_of(reply)[0]['kind'] == 'pdf'
        assert admin.get(expected).status_code == 200
    for role in ALL_ROLES[1:]:
        person, _ = staff(admin, f'chat.pdf.{role}', role)
        try:
            reply = say(person, 'open invoice INV-CHAT-1')
            allowed = role in FINANCE_WRITE
            assert bool(links_of(reply)) == allowed, role
            if not allowed:
                assert 'does not include' in reply['reply'] and 'INV-CHAT-1' not in reply['reply'].replace('invoice INV-CHAT-1', '')
                assert person.get(f"/api/sales/invoices/{books['invoice']}/pdf").status_code == 403    # the screen agrees
            else:
                assert person.get(links_of(reply)[0]['href']).status_code == 200
        finally:
            person.close()


def test_unknown_numbers_and_payment_history_answers(admin, books):
    assert 'could not find invoice NOPE-9' in say(admin, 'open invoice NOPE-9')['reply']
    answer = say(admin, 'how much is still owed on bill FICT-CHAT-B1')['reply']
    assert 'total Rs. 1,000.00' in answer and 'settled Rs. 300.00' in answer and 'still owed Rs. 700.00' in answer
    assert '1 part-payment so far' in answer and 'FICT-CHAT-PAY1' in answer
    inv = say(admin, 'what is the balance on invoice INV-CHAT-1')
    assert 'still owed Rs. 1,180.00' in inv['reply'] and 'Nothing has been paid yet' in inv['reply']
    assert inv['links'][0]['href'].endswith('/pdf?payments=true')


def test_overdue_list_and_reminder_message_are_ready_but_never_sent(admin, books):
    listed = say(admin, 'show overdue invoices')['reply']
    assert 'INV-CHAT-1' in listed and 'Rs. 1,180.00 owed' in listed
    reminder = say(admin, 'remind invoice INV-CHAT-1')
    assert 'Reminder: invoice INV-CHAT-1' in reminder['reply'] and 'nothing is sent' in reminder['reply'].lower()
    kinds = {l['kind'] for l in reminder['links']}
    assert kinds <= {'external', 'pdf'} and 'pdf' in kinds
    assert all(l['href'].startswith(('https://wa.me/', 'mailto:')) for l in reminder['links'] if l['kind'] == 'external')
    site, _ = staff(admin, 'chat.remind.site', 'site_engineer')
    try:
        assert 'does not include' in say(site, 'show overdue invoices')['reply']
        assert links_of(say(site, 'remind invoice INV-CHAT-1')) == []
    finally:
        site.close()


# ---- sensitive screens: a link, never a change ----------------------------------------------------------------

def test_sensitive_screens_get_a_link_and_nothing_is_changed(admin, books):
    with SessionLocal() as db:
        before = db.get(Config, 'pdf_brand')
        before = before.value if before else None
    asked = say(admin, 'change my logo and brand colour')
    assert asked['links'] == [{'label': 'Open Document look', 'view': 'pdflook', 'kind': 'screen'}]
    assert 'nothing is changed from chat' in asked['reply']
    again = say(admin, 'set the brand colour to red')           # even a direct instruction is only a link
    assert again['links'][0]['view'] == 'pdflook'
    status = say(admin, 'what colour are my pdfs set to')
    assert 'colour #1E293B' in status['reply'] and status['links'][0]['view'] == 'pdflook'
    for text, view in (('open approval rules', 'approvalrules'), ('add a user', 'team'), ('change the ai provider', 'settings'),
                       ('where are backups', 'safety')):
        assert say(admin, text)['links'][0]['view'] == view, text
    with SessionLocal() as db:
        after = db.get(Config, 'pdf_brand')
        assert (after.value if after else None) == before


def test_other_roles_are_told_who_can_open_a_sensitive_screen(admin):
    for role in ALL_ROLES[1:]:
        person, _ = staff(admin, f'chat.screen.{role}', role)
        try:
            reply = say(person, 'change my logo and brand colour')
            assert links_of(reply) == [] and 'Only the Admin' in reply['reply'], role
            assert write(person, 'put', '/api/settings/pdf-branding', {'colour': '#112233'}).status_code == 403   # the screen agrees
        finally:
            person.close()


# ---- the one draft: a client receipt -----------------------------------------------------------------------------

def test_receipt_draft_needs_approval_and_everything_it_needs(admin, books):
    with SessionLocal() as db:
        assert db.query(SalesReceipt).count() == 0
    asked = say(admin, 'received 400 on invoice INV-CHAT-1')
    assert 'payment reference' in asked['reply'] and not asked.get('item_id')            # asks, creates nothing
    with SessionLocal() as db:
        assert db.query(SalesReceipt).count() == 0
    reply = say(admin, f"received Rs 400 on invoice INV-CHAT-1 ref UTR-CHAT-1 into {books['bank']}")
    assert reply.get('item_id') and reply.get('ticket_id'), reply
    with SessionLocal() as db:
        assert db.query(SalesReceipt).count() == 0                                         # a draft is not a record
    approve(admin, reply['ticket_id'])
    with SessionLocal() as db:
        rec = db.query(SalesReceipt).one()
        assert (rec.reference, rec.amount_paise, rec.invoice_id) == ('UTR-CHAT-1', 40_000, books['invoice'])
    assert 'settled Rs. 400.00' in say(admin, 'what is the balance on invoice INV-CHAT-1')['reply']


def test_receipt_draft_refuses_too_much_tds_and_wrong_roles(admin, books):
    over = say(admin, f"received Rs 99999 on invoice INV-CHAT-1 ref UTR-BIG-1 into {books['bank']}")
    assert not over.get('item_id') and 'more than the Rs. 1,180.00 still owed' in over['reply']
    tds = say(admin, 'received 400 on invoice INV-CHAT-1 with TDS 40')
    assert tds['links'] == [{'label': 'Open Receipts', 'view': 'receipts', 'kind': 'screen'}]
    for role in ('architect', 'site_engineer', 'viewer'):
        person, _ = staff(admin, f'chat.rec.{role}', role)
        try:
            reply = say(person, f"received Rs 400 on invoice INV-CHAT-1 ref UTR-NO-1 into {books['bank']}")
            assert 'does not include' in reply['reply'] and not reply.get('item_id') and not links_of(reply), role
        finally:
            person.close()
    with SessionLocal() as db:
        assert db.query(SalesReceipt).count() == 0


def test_links_survive_reopening_the_conversation(admin, books):
    reply = say(admin, 'open invoice INV-CHAT-1')
    history = admin.get(f"/api/chat/history/{reply['session_id']}").json()
    last = [m for m in history['messages'] if m['speaker'] == 'assistant'][-1]
    assert last['links'] == reply['links'] and 'CHAT-LINKS' not in last['content']


# ---- the browser side only opens what the server may offer --------------------------------------------------------

def test_chat_screen_only_opens_safe_links():
    import json, shutil, subprocess
    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    src = (ROOT / 'studioos' / 'static' / 'chat.js').read_text(encoding='utf-8')
    fn = src[src.index('function cxLinks'):src.index('function cxAsks')]
    program = ("const esc = s => String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');\n" + fn +
               "\nconsole.log(JSON.stringify(cxLinks([\n"
               "{kind:'pdf',href:'/api/sales/invoices/1/pdf?payments=true',label:'a'},{kind:'pdf',href:'javascript:alert(1)',label:'b'},\n"
               "{kind:'pdf',href:'https://evil.test/x.pdf',label:'c'},{kind:'external',href:'https://wa.me/919876500002?text=Hi',label:'d'},\n"
               "{kind:'external',href:'https://evil.test/',label:'e'},{kind:'screen',view:'pdflook',label:'f'},{kind:'screen',view:'x\"><img',label:'g'}])));")
    out = subprocess.run(['node', '-'], input=program, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    html = json.loads(out.stdout)
    assert html.count('<a ') == 2 and html.count('<button') == 1
    assert 'javascript:' not in html and 'evil.test' not in html and '<img' not in html and 'data-view="pdflook"' in html


def test_chat_screen_sends_these_messages_to_chat_not_to_the_report_reader(admin):
    """Found in a real browser: the screen first classifies a message; these must classify as chat entries."""
    for text in ('open invoice INV-1', 'how much is still owed on bill B-12', 'show overdue invoices', 'remind invoice INV-2',
                 'received 400 on invoice INV-3 ref UTR1', 'change my logo and brand colour', 'what colour are my pdfs set to'):
        r = write(admin, 'post', '/api/views/classify', {'message': text})
        assert r.status_code == 200 and r.json()['kind'] == 'entry', (text, r.json())


# ---- "what can you do" and secrets (phase 1 of CHAT_EVERYTHING_PLAN.md) ---------------------------------------------------

def test_what_can_you_do_lists_only_what_the_role_may_use(admin, books):
    boss = say(admin, 'what can you do')['reply']
    assert 'Open a PDF' in boss and 'Draft a supplier bill' in boss and 'Document look' in boss and 'create a project' in boss.lower()
    assert 'example: "open invoice INV-12 with payments"' in boss
    for role, hidden in (('accounts', 'Document look'), ('architect', 'Open a PDF'), ('site_engineer', 'Draft a supplier bill')):
        person, _ = staff(admin, f'chat.can.{role}', role)
        try:
            reply = say(person, 'what can you do')
            assert hidden not in reply['reply'] and 'only do what your role allows' in reply['reply'], role
        finally:
            person.close()
    site, _ = staff(admin, 'chat.can.site2', 'site_engineer')
    try:
        text = say(site, 'what can you do')['reply']
        assert 'add a site report' in text and 'create a project' not in text.lower() and 'record a cost' not in text.lower()
    finally:
        site.close()


def test_secrets_typed_into_chat_are_refused_and_never_saved(admin):
    from studioos.db import ChatMessage
    for text, view in (('my password is hunter2hunter2', 'account'), ('use sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123 for claude', 'settings'),
                       ('the verification code is 123456', 'account'), ('api key: AIzaSyA1234567890abcdefghijklmnopqrstu', 'settings')):
        reply = say(admin, text)
        assert 'I did not save it' in reply['reply'] and links_of(reply)[0]['view'] == view, text
        with SessionLocal() as db:
            assert db.query(ChatMessage).filter(ChatMessage.content.contains(text[:24])).count() == 0, 'a secret reached the chat history'
    accounts, _ = staff(admin, 'chat.secret.acct', 'accounts')
    try:
        reply = say(accounts, 'api key is sk-abcdefghijklmnopqrstuvwxyz12345')
        assert 'Ask the Admin' in reply['reply'] and links_of(reply) == []
    finally:
        accounts.close()
    for fine in ('paid bill T-9 ref 123456', 'received 5000 on invoice INV-12 ref UTR123456'):
        assert 'I did not save it' not in say(admin, fine)['reply']
    for text in ('what can you do', 'my password is hunter2hunter2'):
        assert write(admin, 'post', '/api/views/classify', {'message': text}).json()['kind'] == 'entry'
