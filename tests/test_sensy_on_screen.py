"""Ask Sensy about an invoice, a bill, a contact or a report: picked with @, or open next to the chat.
Scripted model, fictional data only."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest
from sqlalchemy import select

from studioos import chat_context
from studioos.ai_turns import _clean_request
from studioos.chat_models import ChatIn, OnScreen
from studioos.db import ChatMessage, GLAccount, Party, SessionLocal
from tests.conftest import write
from tests.test_agent_work_notes import _login, _text, drafts, model  # noqa: F401  (fixtures)
from tests.test_chat_ledger_roles import staff
from tests.test_client_statement_payments import _invoice, _propose, _receipt
from tests.test_integrity_direct_bills import _bill
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts
from tests.test_sensy_chats import _ask
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

STATIC = pathlib.Path(__file__).resolve().parents[1] / 'studioos' / 'static'


@pytest.fixture
def books(admin):
    """One company with a part-paid client invoice, and one person of each role that matters."""
    entity_id, _, vendor_id, _, project_id = _setup_company_and_vendor(admin)
    sales = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
        client = db.get(Party, sales['client_id']).name
    invoice = _invoice(admin, entity_id, project_id, sales, 'INV-FIC-7')
    _receipt(admin, invoice, bank, 'NEFT-FIC-1', 50_000)
    for name, role in (('site.sc', 'site_engineer'), ('accounts.sc', 'accounts'), ('manager.sc', 'manager')):
        staff(admin, name, role)
    return {'entity': entity_id, 'client_id': sales['client_id'], 'client': client, 'invoice': invoice, 'project': project_id, 'sales': sales}


def _system(bodies, n=-1):
    """What the AI service was sent as instructions, as plain text."""
    system = bodies[n]['system']
    return system if isinstance(system, str) else '\n'.join(part['text'] for part in system)


def test_an_open_invoice_is_given_with_what_is_still_owed_and_hidden_from_the_ai_service(admin, books, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        from studioos.db import User
        owner = db.scalar(select(User).where(User.username == 'admin'))
        row = chat_context.open_on_screen(db, owner, OnScreen(kind='invoice', id=books['invoice']))
    assert row['title'] == 'INV-FIC-7' and books['client'] in row['more']
    for fact in ('total ₹1,180', 'of which tax ₹180', 'still owed ₹680', 'due 2026-11-20', 'Receipt ₹500', 'Fictional design fee ₹1,000'):
        assert fact in row['more'], row['more']
    replies, bodies = model
    replies.append(_text('₹680 is still owed.'))
    out = _ask(admin, 'How much is still owed on this?', on_screen={'kind': 'invoice', 'id': books['invoice']})
    sent = _system(bodies)
    assert 'INV-FIC-7' in sent and 'open on screen now' in sent and len(bodies) == 1
    assert books['client'] not in sent and '₹680' not in sent and '[AMOUNT_' in sent
    assert 'Finance: sales invoices' in out['sources']


def test_a_project_in_view_does_not_change_a_question_about_the_open_invoice(admin, books, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.extend([_text('Due soon.'), _text('Two.')])
    here = {'kind': 'invoice', 'id': books['invoice']}
    _ask(admin, 'When is this due?', on_screen=here, project_id=books['project'])
    assert ' for ' not in json.dumps(bodies[0]['messages'][-1])
    _ask(admin, 'Tell me about site progress', on_screen=here, project_id=books['project'])
    assert ' for ' in json.dumps(bodies[1]['messages'][-1])


def test_a_reversed_invoice_says_so(admin, books, model, drafts):  # noqa: F811
    wrong = _invoice(admin, books['entity'], books['project'], books['sales'], 'INV-FIC-8')
    _propose(admin, 'sales_reverse_invoice', {'invoice_id': wrong, 'reason': 'Fictional wrong client'})
    replies, bodies = model
    replies.append(_text('It was reversed.'))
    _ask(admin, 'What is this?', mentions=[{'kind': 'invoice', 'id': wrong}])
    assert 'INV-FIC-8' in _system(bodies) and 'REVERSED' in _system(bodies)


def test_a_supplier_bill_is_given_with_its_tax_and_what_we_owe(admin, model, drafts):  # noqa: F811
    entity, project, vendor = _setup_with_chart(admin)
    bill = _bill(admin, entity, vendor, project, _acc_by_code(entity, 'CEMENT'))
    replies, bodies = model
    replies.append(_text('It is unpaid.'))
    out = _ask(admin, 'Is @Bill INT-001 paid?', mentions=[{'kind': 'bill', 'id': bill}])
    sent = _system(bodies)
    assert f'supplier bill #{bill}: INT-001' in sent and 'Fictional cement' in sent and 'payments and credits: none' in sent
    assert 'Finance: supplier bills' in out['sources'] and any(s.startswith('Project: ') for s in out['sources'])
    assert ('bill', 'Bill INT-001') in _found(admin, 'bill', mention='true')


def test_an_open_report_is_given_as_its_own_rows_with_ranks_instead_of_figures(admin, books, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('One client owes money.'))
    out = _ask(admin, 'Who owes the most here?', on_screen={'kind': 'report', 'report': 'ar-ageing', 'entity_id': books['entity'],
                                                              'as_of': '2026-12-01'})
    sent = _system(bodies)
    report = sent[sent.index('<report>'):sent.index('</report>')]
    assert 'as of 2026-12-01' in sent and '1 is the largest' in report and '680' not in report and books['client'] not in report
    assert report.strip().splitlines()[2].endswith('| 1') and 'Finance: open report' in out['sources']


def test_every_report_on_the_screen_can_be_asked_about(admin, books):
    from studioos.db import User
    from typing import get_args
    names = [n for n in get_args(get_args(OnScreen.model_fields['report'].annotation)[0])]
    assert set(names) == set(chat_context.REPORT_WORDS)
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.username == 'admin'))
        for name in names:
            row = chat_context.open_on_screen(db, owner, OnScreen(kind='report', report=name, entity_id=books['entity'], year_month='2026-11'))
            assert row and row['rows'], name


def test_a_long_report_keeps_its_totals_and_never_sends_tax_numbers():
    rows = [['Bill Date', 'Vendor', 'PAN', 'GSTIN', 'TDS Deducted (INR)'],
            *[['2026-11-01', f'Fictional supplier {n}', 'ABCDE1234F', '29ABCDE1234F1Z5', f'{n}.00'] for n in range(1, 200)], ['Total', '', '', '', '19900.00']]
    text = chat_context._report_rows('tds-register', rows)
    assert len(text) <= chat_context.MAX_REPORT_CHARS + 200 and 'rows left out' in text and text.endswith('₹19,900')
    assert 'ABCDE1234F' not in text and 'PAN' not in text


def test_what_is_open_is_refused_like_something_that_does_not_exist(admin, books, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        before = db.query(ChatMessage).count()
    invoice, report = {'kind': 'invoice', 'id': books['invoice']}, {'kind': 'report', 'report': 'pnl', 'entity_id': books['entity']}
    said = set()
    for who, asked in (('site.sc', [invoice, {'kind': 'bill', 'id': 1}, {'kind': 'party', 'id': books['client_id']}, report]),
                       ('manager.sc', [report]), ('accounts.sc', [{'kind': 'invoice', 'id': 999999}, {'kind': 'bill', 'id': 999999}])):
        with _login(who) as person:
            for screen in asked:
                r = write(person, 'post', '/api/chat', {'message': 'Tell me about this', 'on_screen': screen})
                assert r.status_code == 404, r.text
                said.add(r.text)
            if who == 'site.sc':
                assert write(person, 'post', '/api/chat', {'message': 'Tell me', 'mentions': [invoice]}).status_code == 404
    assert len(said) == 1
    with SessionLocal() as db:
        assert db.query(ChatMessage).count() == before


@pytest.mark.parametrize('bad', [{'kind': 'invoice'}, {'kind': 'report', 'report': 'pnl'}, {'kind': 'report', 'report': 'salaries', 'entity_id': 1},
                                 {'kind': 'report', 'report': 'pnl', 'entity_id': 1, 'date_from': 'last week'}, {'kind': 'payslip', 'id': 1}])
def test_only_known_things_can_be_open(admin, bad):
    assert write(admin, 'post', '/api/chat', {'message': 'Tell me about this', 'on_screen': bad}).status_code == 422


def test_what_is_open_is_part_of_the_stored_request_and_old_requests_stay_the_same():
    assert 'on_screen' not in _clean_request(ChatIn(message='Hi').model_dump())
    stored = _clean_request(ChatIn(message='Hi', on_screen={'kind': 'bill', 'id': 4}).model_dump())
    assert stored['on_screen'] == {'kind': 'bill', 'id': 4} and ChatIn(**stored).on_screen.id == 4


def _found(client, q, **more):
    groups = client.get('/api/search', params={'q': q, **more}).json()['groups']
    return [(h['type'], h['title']) for h in groups.get('invoices and bills', [])]


def test_an_invoice_is_found_with_at_by_number_word_or_client_and_ordinary_search_stays_the_same(admin, books):
    mine = ('invoice', 'Invoice INV-FIC-7')
    for typed in ('fic-7', 'invoice fic-7', 'invoice', books['client'], 'invoice ' + books['client']):
        assert mine in _found(admin, typed, mention='true'), typed
    assert _found(admin, 'bill fic-7', mention='true') == [] and _found(admin, books['client']) == []
    with _login('site.sc') as site:
        assert _found(site, 'fic-7', mention='true') == []


# ---- the label above the message box ------------------------------------------------------------------------------------

@pytest.mark.skipif(not shutil.which('node'), reason='needs node')
def test_the_page_says_what_is_open():
    js = (STATIC / 'chat.js').read_text()
    code = js[js.index('function cxOnScreen()'):js.index('function cxScreenChip()')]
    reports = (STATIC / 'reports.js').read_text()
    code += reports[reports.index('const RP_NAMES ='):reports.index('function rpDateRangePreset')]
    out = subprocess.run(['node', '-e', code + r"""
      const body = s => { state = s; const o = cxOnScreen(); return o && {...cxScreenBody(o), label: o.label}; };
      let state;
      const rp = {entityId: 3, opts: {}, tab: 'ar', dateFrom: '2026-04-01', dateTo: '2026-12-01', projectId: '9'};
      console.log(JSON.stringify([
        body({view: 'party', bk: {partyId: 5, party: {party: {id: 5, name: 'Fictional Client'}}}}),
        body({view: 'reports', rp}), body({view: 'reports', rp: {...rp, tab: 'pnl'}}),
        body({view: 'sales', cxAbout: {kind: 'invoice', id: 2, label: 'Invoice 1', view: 'sales'}}),
        body({view: 'tasks', cxAbout: {kind: 'invoice', id: 2, label: 'Invoice 1', view: 'sales'}}),
        body({view: 'reports', rp, cxScreenOff: 'report:ar-ageing'}), body({view: 'overview'})]));"""], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    party, ageing, pnl, invoice, *nothing = json.loads(out.stdout)
    assert party == {'kind': 'party', 'id': 5, 'label': 'Fictional Client'}
    assert ageing == {'kind': 'report', 'report': 'ar-ageing', 'entity_id': 3, 'as_of': '2026-12-01', 'label': 'Clients owe (ageing)'}
    assert pnl['project_id'] == 9 and pnl['date_from'] == '2026-04-01' and invoice == {'kind': 'invoice', 'id': 2, 'label': 'Invoice 1'}
    assert nothing == [None, None, None]
    for sent in (party, ageing, pnl, invoice):
        OnScreen(**{k: v for k, v in sent.items() if k != 'label'})
