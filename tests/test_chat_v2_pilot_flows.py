"""AI Chat V2, PR8: the four pilot flows through the existing agent chat (scripted model, no live AI, fictional data).

1. Explain a delay   2. Cite an SOP   3. Show a client balance   4. Prepare an expense draft

Every flow is checked for: the happy path, a role that is refused or limited, an unclear company/project/client that
makes the assistant ask (never guess), nothing written to a business table before approval, and the sources recorded.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from studioos import agent_loop, agent_pilot, agent_providers, providers
from studioos.ai_turn_models import AiDraft, AiDraftVersion, ChatMessageSource
from studioos.chart_of_accounts import local_today
from studioos.money_format import inr
from studioos.db import (
    AccountingEntity, ApprovalTicket, ApprovalTicketItem, ChatMessage, ChatSession, Cost, FinanceExpense, FlexibleRecord,
    GLAccount, GLJournal, Party, Project, RecordType, SalesInvoice, SessionLocal, SiteReport, Task, User,
)
from studioos.work_models import TaskLink
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_work_notes import _lake_house, _login, _text, drafts, model  # noqa: F401  (fixtures)
from tests.test_people_leave import team  # noqa: F401
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)

@pytest.fixture(autouse=True)
def _chat_v2_on(monkeypatch):
    """These tests cover the new behaviour, which exists only with STUDIOOS_CHAT_V2=true. The one test at the end that
    proves the switch really is off removes it again."""
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')


BUSINESS_TABLES = (Project, Task, Cost, FinanceExpense, GLJournal, SalesInvoice, FlexibleRecord, SiteReport, Party)


def _counts():
    with SessionLocal() as db:
        return {t.__name__: db.scalar(select(func.count()).select_from(t)) for t in BUSINESS_TABLES}


def _call(name, args, call_id='c1'):
    return {'content': [{'type': 'tool_use', 'id': call_id, 'name': name, 'input': args}]}


def _result_told(body) -> str:
    """The text of the last tool result the scripted model was sent."""
    last = body['messages'][-1]['content'][-1]
    return last['content']


def _data(body) -> dict:
    """The data of the last tool result the scripted model was sent (what the model really saw)."""
    return json.loads(_result_told(body))['untrusted_records']


def _sources(session_id):
    with SessionLocal() as db:
        rows = db.execute(select(ChatMessageSource.resource_kind, ChatMessageSource.resource_id, ChatMessageSource.resource_key)
                          .join(ChatMessage, ChatMessage.id == ChatMessageSource.message_id)
                          .where(ChatMessage.session_id == session_id)).all()
        return {tuple(r) for r in rows}


def _ask(client, message, session_id=None):
    body = {'message': message}
    if session_id:
        body['session_id'] = session_id
    r = write(client, 'post', '/api/chat', body)
    assert r.status_code == 200, r.text
    return r.json()


# ======================================================================================================================
# 1. Explain a delay
# ======================================================================================================================

@pytest.fixture
def late_lake_house(world):  # noqa: F811
    """Lake House with one overdue task and one task waiting for it (fictional)."""
    today = local_today()
    project_id, _ = _lake_house()
    with SessionLocal() as db:
        plaster = Task(project_id=project_id, title='Fictional plaster the north wall', assignee='Ravi Fict', status='open',
                       due_date=(today - timedelta(days=9)).isoformat())
        tiles = Task(project_id=project_id, title='Fictional tile laying', assignee='Ravi Fict', status='open',
                     due_date=(today + timedelta(days=3)).isoformat())
        db.add_all([plaster, tiles])
        db.flush()
        db.add(TaskLink(predecessor_id=plaster.id, successor_id=tiles.id, kind='hard'))
        db.commit()
    return project_id


def test_delay_is_explained_from_real_tasks_and_the_project_is_the_source(admin, late_lake_house, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_call('explain_delay', {'project': 'Fictional Lake House'}))
    replies.append(_text('Fictional Lake House is delayed: plastering the north wall is 9 days late and tile laying waits for it.'))
    before, tickets = _counts(), _tickets()
    out = _ask(admin, 'Why is Fictional Lake House late?')
    assert 'plastering' in out['reply'] and 'explain_delay' in [t['name'] for t in bodies[0]['tools']]
    told = _result_told(bodies[1])
    assert 'Fictional plaster the north wall' in told and '"days_late": 9' in told
    assert 'Fictional tile laying' in told and 'waiting_for' in told and 'Delayed' in told
    assert _counts() == before and _tickets() == tickets                # read only
    assert ('project', late_lake_house, '') in _sources(out['session_id'])
    assert out['blocks'][0]['title'].startswith('Project health')
    assert any(b['title'] == 'Overdue tasks' for b in out['blocks'])


def test_delay_for_a_project_the_person_cannot_see_says_not_found_and_reveals_nothing(admin, late_lake_house, model, drafts):  # noqa: F811
    replies, bodies = model
    site = _login('site.dw')                                     # assigned to Lake House only
    replies.append(_call('explain_delay', {'project': 'Fictional Hill Office'}))
    replies.append(_text('I could not find that project among the ones you can see.'))
    out = _ask(site, 'Why is Fictional Hill Office late?')
    told = _result_told(bodies[1])
    assert 'could not find that project' in told and 'Fictional hidden task' not in told
    assert not any(kind == 'project' for kind, _, _ in _sources(out['session_id']))


def test_two_projects_with_the_same_words_make_the_assistant_ask_which(admin, late_lake_house, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        db.add(Project(name='Fictional Lake House Annex', stage='Design'))
        db.commit()
    replies, bodies = model
    replies.append(_call('explain_delay', {'project': 'lake house'}))
    replies.append(_text('Which project do you mean: Fictional Lake House or Fictional Lake House Annex?'))
    out = _ask(admin, 'Why is the lake house late?')
    assert out['questions'] and 'Fictional Lake House Annex' in out['questions'][0]
    assert 'Fictional paint check' not in _result_told(bodies[1])      # nothing was read before the person chose


# ======================================================================================================================
# 2. Cite an SOP
# ======================================================================================================================

def _sop_design(roles=None):
    pack = json.loads((__import__('pathlib').Path(__file__).parents[1] / 'studioos' / 'business_packs' / 'sops.json').read_text())
    sop = next(t for t in pack['types'] if t['key'] == 'sop')
    fields = [{'name': f['name'], 'type': f['type'], 'required': f.get('required', False), 'meaning': f['meaning'],
               **({'options': f['options']} if 'options' in f else {})} for f in sop['fields']]
    return {'runtime_fields': fields, 'company_read_roles': roles or sop['company_read_roles'],
            'approver_roles': sop['approver_roles'], 'company_propose_roles': sop['company_propose_roles'],
            'label_field': 'title'}


def _add_sops(roles=None):
    from studioos.db import UniversalRecordRevision
    with SessionLocal() as db:
        admin_user = db.scalar(select(User).where(User.username == 'admin'))
        db.add(ChatSession(id='sop-seed', user_id=admin_user.id))
        db.flush()
        ticket = ApprovalTicket(session_id='sop-seed', submitter_id=admin_user.id, status='committed', summary='seed')
        db.add(ticket)
        db.flush()
        db.add(RecordType(key='sop', title='SOP', status='active', design=_sop_design(roles)))
        base = {'department': 'Site execution', 'scope': 'All concrete pours', 'owner': 1, 'next_review_date': '2027-06-01'}
        rows = [
            {**base, 'sop_code': 'SOP-CUR-01', 'title': 'Concrete curing', 'sop_version': '3', 'sop_status': 'Approved',
             'purpose': 'Keep fresh concrete wet for seven days so it reaches full strength.'},
            {**base, 'sop_code': 'SOP-CUR-02', 'title': 'Concrete curing (new draft)', 'sop_version': '4', 'sop_status': 'Draft',
             'purpose': 'DRAFT-ONLY wording: cure for ten days.'},
            {**base, 'sop_code': 'SOP-HOA-01', 'title': 'Site hoarding', 'sop_version': '1', 'sop_status': 'Retired',
             'purpose': 'RETIRED-ONLY wording about hoardings.'},
            {**base, 'sop_code': 'SOP-SCA-01', 'title': 'Scaffold checks', 'sop_version': '2', 'sop_status': 'In review',
             'purpose': 'REVIEW-ONLY wording about scaffolds.'},
        ]
        ids = []
        for data in rows:
            record = FlexibleRecord(record_type='sop', project_id=None, data=data)
            db.add(record)
            db.flush()
            ids.append(record.id)
        for version in (1, 2):
            db.add(UniversalRecordRevision(record_id=ids[0], version=version, after_data=rows[0], ticket_id=ticket.id, actor='admin'))
        db.commit()
        return ids


def test_an_sop_is_cited_from_the_approved_record_with_title_and_revision(admin, world, model, drafts):  # noqa: F811
    ids = _add_sops()
    replies, bodies = model
    replies.append(_call('find_sop', {'query': 'concrete curing'}))
    replies.append(_text('Per SOP-CUR-01 Concrete curing (version 3), keep concrete wet for seven days.'))
    before = _counts()
    out = _ask(admin, 'How long do we cure concrete?')
    told = _result_told(bodies[1])
    assert 'keep fresh concrete wet for seven days' in told.lower() or 'Keep fresh concrete wet' in told
    assert 'SOP-CUR-01 Concrete curing v3 rev 2' in told
    assert 'DRAFT-ONLY' not in told and 'cure for ten days' not in told         # Approved only by default
    assert ('sop', ids[0], 'rev:2') in _sources(out['session_id'])
    assert _counts() == before


def test_the_model_cannot_request_unapproved_procedure_content(admin, world, model, drafts):  # noqa: F811
    ids = _add_sops()
    replies, bodies = model
    replies.append(_call('find_sop', {'query': 'concrete curing', 'statuses': ['Draft']}))
    replies.append(_text('Open the SOP screen to review unpublished procedures.'))
    _ask(admin, 'What does the draft curing SOP say?')
    told = _result_told(bodies[1])
    assert 'DRAFT-ONLY' not in told and 'Open the SOP screen' in told and 'Keep fresh concrete wet' not in told


def test_when_only_an_unapproved_sop_matches_its_content_is_not_given(admin, world, model, drafts):  # noqa: F811
    _add_sops()
    replies, bodies = model
    replies.append(_call('find_sop', {'query': 'scaffold'}))
    replies.append(_text('No current approved SOP matches.'))
    _ask(admin, 'What is our scaffold procedure?')
    told = _result_told(bodies[1])
    assert 'In review' not in told and 'REVIEW-ONLY' not in told and '"found": 0' in told


def test_an_sop_a_role_may_not_read_is_not_found(admin, world, model, drafts):  # noqa: F811
    _add_sops(roles=['admin', 'manager'])                  # a pack variant: site engineers and viewers have no company-wide read
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_call('find_sop', {'query': 'concrete curing'}))
    replies.append(_text('I found no procedure for that.'))
    out = _ask(site, 'How long do we cure concrete?')
    told = _result_told(bodies[1])
    assert 'Keep fresh concrete wet' not in told and '"found": 0' in told
    assert not any(kind == 'sop' for kind, _, _ in _sources(out['session_id']))


def test_the_real_pack_lets_every_role_read_sops_and_a_person_with_no_access_gets_no_tool(admin, world):  # noqa: F811
    from studioos import data_workspace
    _add_sops()
    with SessionLocal() as db:
        for username in ('admin', 'manager.dw', 'site.dw', 'viewer.dw', 'accounts.dw'):
            user = db.scalar(select(User).where(User.username == username))
            ws = data_workspace.build(db, user)
            try:
                assert 'record_sop' in ws.tables, username
                assert FIND in [t['name'] for t in agent_pilot.tools_for(user, ws)], username
            finally:
                ws.close()


FIND = agent_pilot.FIND_SOP


# ======================================================================================================================
# 3. Show a client balance
# ======================================================================================================================

@pytest.fixture
def books(admin, world):  # noqa: F811
    """One company with a client invoice of 118,000 paise and a 50,000 paise receipt; a second company with nothing."""
    from tests.test_client_statement_payments import _invoice, _receipt
    from tests.test_m2_bill_form import _setup_company_and_vendor
    from tests.test_m3_invoices import _setup_sales_accounts
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    with SessionLocal() as db:
        bank_id = db.query(GLAccount).filter_by(entity_id=entity_id, kind='bank').first().id
    invoice = _invoice(admin, entity_id, proj_id, sa, 'INV-PILOT-1')
    _receipt(admin, invoice, bank_id, 'NEFT-PILOT-1', 50_000)
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id))
        second = AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id)
        db.add(second)
        db.commit()
        return {'design': entity_id, 'execution': second.id, 'client_id': sa['client_id'], 'project_id': proj_id}


def test_balance_asks_which_company_when_there_are_two_and_never_guesses(admin, books, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_call('client_balance', {'client': 'Fictional Residency Client'}))
    replies.append(_text('Which company is this for? Fictional Interiors Studio or Fictional Execution Pvt Ltd?'))
    out = _ask(admin, 'What does Fictional Residency Client owe?')
    told = _result_told(bodies[1])
    assert 'question' in told and 'balance_due' not in told               # no figure before the company is chosen
    assert out['questions'] == ['Which company is this for? Fictional Interiors Studio or Fictional Execution Pvt Ltd?']
    assert [row['label'] for row in out['balance_choices']] == ['Fictional Interiors Studio', 'Fictional Execution Pvt Ltd']


def test_balance_is_the_books_figure_for_the_chosen_company_only(admin, books, model, drafts, monkeypatch):  # noqa: F811
    st = admin.get(f"/api/sales/clients/{books['client_id']}/statement?entity_id={books['design']}").json()
    assert st['balance_due_paise'] == 68_000 and isinstance(st['balance_due_paise'], int)
    with SessionLocal() as db:        # the tool gives exactly the figure the Books statement screen gives, in rupee words
        owner = db.scalar(select(User).where(User.username == 'admin'))
        direct = agent_pilot.client_balance(db, owner, {'client': 'Fictional Residency Client',
                                                        'company': 'Fictional Interiors Studio'}, {})
        other = agent_pilot.client_balance(db, owner, {'client': 'Fictional Residency Client',
                                                       'company': 'Fictional Execution Pvt Ltd'}, {})
    assert direct['balance_due'] == inr(68_000) == '₹680' and direct['company'] == 'Fictional Interiors Studio'
    assert [i['invoice'] for i in direct['open_invoices']] == ['INV-PILOT-1']
    assert other['balance_due'] == '₹0' and other['company'] == 'Fictional Execution Pvt Ltd'   # separate books
    replies, bodies = model
    replies.append(_call('client_balance', {'client': 'Fictional Residency Client', 'company': 'Fictional Interiors Studio'}))
    before = _counts()

    def script_reply(url, headers, body):
        bodies.append(body)
        if len(bodies) == 2:
            seen = _data(body)
            return _text(f"{seen['client']} owes {seen['company']} {seen['balance_due']}.")
        return replies.pop(0)

    monkeypatch.setattr(providers, '_post_json', script_reply)      # the reply is written from what the model saw
    out = _ask(admin, 'What does Fictional Residency Client owe Fictional Interiors Studio?')
    seen = _data(bodies[1])
    assert seen['client'].startswith('[CLIENT_') and seen['balance_due'].startswith('[AMOUNT_')   # the model never sees them
    assert out['reply'] == 'Fictional Residency Client owes Fictional Interiors Studio ₹680.'     # the person does
    assert ('finance', 0, 'client_statement') in _sources(out['session_id'])
    assert out['blocks'][0]['rows'][0][1] == inr(st['balance_due_paise'])
    assert 'Fictional Interiors Studio' in out['blocks'][0]['title']
    assert _counts() == before


def test_balance_follows_the_project_company_without_asking(admin, books, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        db.get(Project, books['project_id']).company_id = books['design']
        db.commit()
    replies, bodies = model
    replies.append(_call('client_balance', {'client': 'Fictional Residency Client', 'project_id': books['project_id']}))
    replies.append(_text('It is shown above.'))
    out = _ask(admin, 'What does the client of Banyan Residence owe?')
    seen = _data(bodies[1])
    assert seen['company'] == 'Fictional Interiors Studio' and not out.get('questions')


def test_a_company_the_person_named_wrongly_is_refused_not_replaced(admin, books, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_call('client_balance', {'client': 'Fictional Residency Client', 'company': 'Fictional Exec'}))
    replies.append(_text('I could not use that company.'))
    _ask(admin, 'What does the client owe Fictional Exec?')
    told = _result_told(bodies[1])
    assert 'not one you may use' in told and 'balance_due' not in told


def test_roles_without_money_access_get_no_balance_tool_and_no_figure(admin, books, model, drafts):  # noqa: F811
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_text('I cannot show client balances for your role.'))
    _ask(site, 'What does Fictional Residency Client owe?')
    assert 'client_balance' not in [t['name'] for t in bodies[0]['tools']]
    with SessionLocal() as db:        # and the function itself refuses even if called by name
        engineer = db.scalar(select(User).where(User.username == 'site.dw'))
        got = agent_pilot.client_balance(db, engineer, {'client': 'Fictional Residency Client'}, {})
    assert got == {'error': 'Your role does not include client balances. Ask accounts or the Admin.'}


def test_an_unclear_client_name_makes_the_assistant_ask(admin, books, model, drafts):  # noqa: F811
    with SessionLocal() as db:
        db.add(Party(kind='client', name='Fictional Residency Client Two'))
        db.commit()
    replies, bodies = model
    replies.append(_call('client_balance', {'client': 'residency client', 'company': 'Fictional Interiors Studio'}))
    replies.append(_text('Which client: Fictional Residency Client or Fictional Residency Client Two?'))
    out = _ask(admin, 'What does the residency client owe?')
    assert out['questions'] and 'Fictional Residency Client Two' in out['questions'][0]
    assert 'balance_due' not in _result_told(bodies[1])


def test_entity_resolution_is_used_by_a_real_production_path():
    import pathlib
    root = pathlib.Path(__file__).parents[1] / 'studioos'
    users = [p.name for p in root.glob('*.py') if p.name != 'entity_resolution.py'
             and 'entity_resolution' in p.read_text(encoding='utf-8') and 'resolve_entity' in p.read_text(encoding='utf-8')]
    assert 'agent_pilot.py' in users


# ======================================================================================================================
# 4. Prepare an expense draft
# ======================================================================================================================

def _expense_args(project_id, amount=250_000):
    return {'action': 'site_expense_draft', 'fields': {
        'project_id': project_id, 'title': 'Fictional cement bags', 'amount_paise': amount, 'personal_payment': True,
        'suggested_vendor_name': 'Fictional Hardware Shop'}}


@pytest.fixture
def one_company(admin, world):  # noqa: F811
    from tests.test_v098_universal_accounting import finance_setup
    finance_setup(admin)


def _drafts_for(session_id):
    with SessionLocal() as db:
        rows = db.scalars(select(AiDraft).join(ApprovalTicket, ApprovalTicket.session_id == AiDraft.session_id)
                          .where(AiDraft.session_id == session_id)).all()
        return [(d.id, d.version, d.kind, d.status, d.ticket_item_id) for d in rows]


def test_an_expense_becomes_a_registered_draft_and_the_reply_names_its_real_id(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    before = _counts()
    out = _ask(site, 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    assert out.get('item_id') and len(out['drafts']) == 1
    made = _drafts_for(out['session_id'])
    assert len(made) == 1
    draft_id, version, kind, status, item_id = made[0]
    assert version == 1 and kind == 'finance_expense' and status == 'open' and item_id == out['item_id']
    assert 'Draft ready for your approval' in out['reply'] and 'Nothing is saved until a person approves it' in out['reply']
    assert draft_id not in out['reply'] and out['drafts'][0]['draft_id'] == draft_id    # the person never sees the raw id
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AiDraftVersion).where(AiDraftVersion.draft_id == draft_id)) == 1
        item = db.get(ApprovalTicketItem, item_id)
        assert item.after_data['amount_paise'] == 250_000 and item.after_data['project_id'] == project_id
        assert db.get(ApprovalTicket, item.ticket_id).committed_at is None
    after = _counts()
    assert after == before                                    # no business table changed (the draft is only a ticket item)


def test_a_draft_is_made_once_per_turn_even_if_the_same_turn_runs_again(admin, one_company, model, drafts, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_CHAT_V2', 'true')
    monkeypatch.setenv('STUDIOOS_TURN_WORKER', 'inline')
    monkeypatch.setenv('STUDIOOS_AI_USAGE_DB', str(tmp_path / 'usage.sqlite3'))
    project_id, _ = _lake_house()
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    sent = write(site, 'post', '/api/ai/turns', {'client_request_id': 'req-fictional-0801',
                                                 'message': 'add an expense of 2,500 for cement at Fictional Lake House'})
    assert sent.status_code in (200, 202), sent.text
    again = write(site, 'post', '/api/ai/turns', {'client_request_id': 'req-fictional-0801',
                                                  'message': 'add an expense of 2,500 for cement at Fictional Lake House'})
    assert again.json()['turn_id'] == sent.json()['turn_id']
    with SessionLocal() as db:
        made = db.scalars(select(AiDraft)).all()
        assert len(made) == 1 and made[0].turn_id == sent.json()['turn_id']
        assert db.scalar(select(func.count()).select_from(FinanceExpense)) == 0


def test_two_companies_and_no_company_on_the_project_make_the_assistant_ask(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id))
        db.add(AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id))
        db.get(Project, project_id).company_id = None
        db.commit()
    replies, bodies = model
    site = _login('site.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Which company is this expense for?'))
    tickets = _tickets()
    out = _ask(site, 'add an expense of 2,500 for cement at Fictional Lake House')
    # A site expense has no company field, so a question could never be answered (it looped). It is now a plain instruction
    # to set the project's company first, and nothing is asked (tests/test_chat_v2_leftovers.py covers the second turn).
    assert not out.get('questions')
    assert not out.get('item_id') and 'drafts' not in out and _tickets() == tickets
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(AiDraft)) == 0


def test_accounts_of_another_company_are_refused_so_design_and_execution_stay_apart(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    with SessionLocal() as db:
        ticket = db.scalar(select(ApprovalTicket).order_by(ApprovalTicket.id))
        design = db.scalar(select(AccountingEntity).order_by(AccountingEntity.id))
        execution = AccountingEntity(name='Fictional Execution Pvt Ltd', created_ticket_id=ticket.id)
        db.add(execution)
        db.flush()
        db.get(Project, project_id).company_id = design.id
        other_bank = GLAccount(entity_id=execution.id, code='1000', name='Execution bank', kind='bank', active=True, posting_allowed=True)
        db.add(other_bank)
        db.commit()
        other_bank_id = other_bank.id
    replies, bodies = model
    replies.append(_call('open_form', {'forms': ['costs_and_payments']}, 'o1'))
    replies.append(_call('propose_costs_and_payments', {
        'amount_paise': 250_000, 'project_id': project_id, 'date': local_today().isoformat(), 'note': 'Fictional cement',
        'paid_through_id': other_bank_id}, 'p1'))
    replies.append(_text('That could not be drafted: the accounts belong to another company.'))
    tickets = _tickets()
    out = _ask(admin, f'add an expense of 2,500 for cement at Fictional Lake House')
    told = _result_told(bodies[2])
    assert 'Company books stay separate' in told
    assert not out.get('item_id') and _tickets() == tickets


def test_a_role_that_may_not_draft_expenses_is_refused_and_nothing_is_made(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    replies, bodies = model
    viewer = _login('viewer.dw')
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('I cannot draft that for your role.'))
    tickets = _tickets()
    out = _ask(viewer, 'add an expense of 2,500 for cement at Fictional Lake House')
    assert 'not available to you' in _result_told(bodies[1]) or 'not available' in _result_told(bodies[1])
    assert _tickets() == tickets and not out.get('item_id')


def test_an_amount_over_the_site_limit_is_refused_by_the_same_rule_as_the_form(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    replies, bodies = model
    site = _login('site.dw')
    args = _expense_args(project_id, amount=950_000)
    replies.append(_call('draft_action', args, 'a1'))
    replies.append(_text('That is over the site limit, so accounts must enter it.'))
    tickets = _tickets()
    out = _ask(site, 'add an expense of 9,500 for cement at Fictional Lake House')
    assert '5,000' in _result_told(bodies[1]) and not out.get('item_id') and _tickets() == tickets


def test_a_reply_cannot_claim_a_draft_when_none_was_made(admin, one_company, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append(_text('Your expense draft is ready for you to approve on the card.'))
    tickets = _tickets()
    out = _ask(admin, 'add an expense of 2,500 for cement')
    assert agent_pilot.NO_DRAFT_NOTE in out['reply'] and _tickets() == tickets


def test_the_claim_guard_leaves_honest_replies_alone():
    assert agent_pilot.without_false_claim('Which project is this for?', False) == 'Which project is this for?'
    assert agent_pilot.without_false_claim('Your draft is ready to approve.', True) == 'Your draft is ready to approve.'
    assert agent_pilot.NO_DRAFT_NOTE in agent_pilot.without_false_claim('The draft is ready.', False)


@pytest.mark.parametrize('wording', [
    'I have drafted the expense for your approval.',
    'I prepared a draft for you.',
    'Done! I created the expense draft.',
    'Your expense has been added and sent for approval.',
])
def test_the_server_adds_the_plain_note_whatever_words_the_model_uses(wording):
    out = agent_pilot.without_false_claim(wording, False)
    assert out.startswith(wording) and out.endswith(agent_pilot.NO_DRAFT_NOTE)
    assert agent_pilot.without_false_claim(out, False) == out           # said once, not twice
    assert agent_pilot.without_false_claim(wording, True) == wording    # a real draft id exists: nothing added


def test_the_draft_line_shows_a_short_code_never_the_raw_id():
    line = agent_pilot.draft_line([{'draft_id': '123e4567-e89b-12d3-a456-426614174000', 'version': 1}])
    assert 'Draft ready for your approval' in line and '123e4567-e89b' not in line and '123E45' in line


# ======================================================================================================================
# The step budget keeps one round for the proposal
# ======================================================================================================================

def test_the_last_tool_round_is_kept_for_the_proposal(admin, one_company, model, drafts):  # noqa: F811
    """Four rounds of lookups use up the free rounds; the proposal still gets its own round, then the final answer."""
    project_id, _ = _lake_house()
    replies, bodies = model
    site = _login('site.dw')
    for number in range(4):
        replies.append(_call('describe_data', {'tables': ['projects']}, f'l{number}'))
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Your expense is ready for you to check and approve.'))
    out = _ask(site, 'add an expense of 2,500 for cement at Fictional Lake House')
    assert len(bodies) == 6 <= agent_loop.V2_MAX_ROUNDS_WITH_FORMS
    assert agent_loop.RESERVED_NOTE in bodies[4]['system'] and agent_loop.RESERVED_NOTE not in bodies[3]['system']
    assert bodies[5].get('tool_choice') == {'type': 'none'}
    assert out.get('item_id') and out['drafts']


def test_a_lookup_in_the_reserved_round_is_not_run_but_a_proposal_is():
    ran = []
    adapter = agent_providers.ADAPTERS['claude']
    script = [{'content': [{'type': 'tool_use', 'id': f'a{i}', 'name': 'query', 'input': {}}]} for i in range(2)]
    script.append({'content': [{'type': 'tool_use', 'id': 'b1', 'name': 'query', 'input': {}},
                               {'type': 'tool_use', 'id': 'b2', 'name': 'propose_x', 'input': {}}]})
    script.append({'content': [{'type': 'text', 'text': 'Done.'}]})
    sent = []

    def post(url, headers, body):
        sent.append(body)
        return script.pop(0)

    def execute(name, args):
        ran.append(name)
        return '{}'

    text = agent_loop.run(adapter, model='m', system='S', question='q', tools=[{'name': 'query', 'description': 'd', 'parameters': {}}],
                          execute=execute, post=post, key='k', max_rounds=4, reserve=lambda n: n.startswith('propose_'))
    assert text == 'Done.' and ran == ['query', 'query', 'propose_x']
    refused = sent[3]['messages'][-1]['content'][0]['content']
    assert agent_loop.RESERVED_REFUSAL in refused


# ======================================================================================================================
# With AI Chat V2 off, the older chat is exactly as it was
# ======================================================================================================================

def test_generic_query_cannot_read_unapproved_or_future_sops(admin, world):  # noqa: F811
    from studioos import data_workspace
    ids = _add_sops()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        future = db.get(FlexibleRecord, ids[1])
        future.data = {**future.data, 'sop_status': 'Approved',
                       'effective_date': (local_today() + timedelta(days=1)).isoformat()}
        db.commit()
        ws = data_workspace.build(db, user, approved_sops_only=True)
        try:
            rows = data_workspace.query(ws, 'SELECT id, purpose FROM record_sop')['rows']
            assert [row[0] for row in rows] == [ids[0]]
            assert ws.sop_revisions == {ids[0]: 2}
        finally:
            ws.close()


def test_sop_sources_recheck_current_record_and_revision(admin, world):  # noqa: F811
    from studioos import chat_sources
    ids = _add_sops()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        session = ChatSession(id='sop-source-test', user_id=user.id)
        db.add(session)
        db.flush()
        reply = ChatMessage(session_id=session.id, user_id=user.id, speaker='assistant', content='Fictional approved procedure')
        db.add(reply)
        db.flush()
        chat_sources.record_sources(db, reply.id, {('sop', ids[0], 'rev:2')})
        db.commit()
        assert chat_sources.hidden_message_ids(db, user, session.id) == set()
        record = db.get(FlexibleRecord, ids[0])
        record.data = {**record.data, 'sop_status': 'Retired'}
        db.commit()
        assert chat_sources.hidden_message_ids(db, user, session.id) == {reply.id}
        assert chat_sources.visible_sources(db, user, reply.id) == []
        assert db.get(ChatMessage, reply.id).content == 'Fictional approved procedure'


def test_sop_generic_query_records_sources_for_aggregates(admin, world):  # noqa: F811
    from studioos import chat_sources, data_workspace
    ids = _add_sops()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        ws = data_workspace.build(db, user, approved_sops_only=True)
        try:
            args = {'sql': 'SELECT count(*) FROM record_sop'}
            sink = {}
            chat_sources.note_tool(sink, ws, 'query', args, data_workspace.query(ws, args['sql']))
            assert ('sop', ids[0], 'rev:2') in sink['sources']
            assert all(source[1] != ids[1] for source in sink['sources'])
        finally:
            ws.close()


def test_sop_source_revocation_is_enforced_on_turn_replay(admin, world):  # noqa: F811
    from studioos import ai_turns, chat_sources
    ids = _add_sops()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        turn, _ = ai_turns.create_turn(db, user, {'message': 'Explain concrete curing'}, 'sop-replay-test')
        reply = ChatMessage(session_id=turn.session_id, user_id=user.id, speaker='assistant',
                            content='Fictional procedure text')
        db.add(reply)
        db.flush()
        chat_sources.record_sources(db, reply.id, {('sop', ids[0], 'rev:2')})
        turn.reply_message_id = reply.id
        ai_turns.emit(db, turn.id, 'text_final', {'reply': {'message_id': reply.id, 'text': reply.content}},
                      ai_turns.current_scope(db, user))
        db.commit()
        assert 'Fictional procedure text' in str(ai_turns.events_after(db, user, turn))
        record = db.get(FlexibleRecord, ids[0])
        record.data = {**record.data, 'sop_status': 'Retired'}
        db.commit()
        events = ai_turns.events_after(db, user, turn)
        assert 'Fictional procedure text' not in str(events)
        assert any(event['kind'] == 'access_changed' for event in events)


def test_ask_studio_task_subtasks_use_the_normal_approval_path(admin, late_lake_house, model, drafts):
    from studioos.work_models import TaskStructure

    replies, bodies = model
    replies.extend([
        _call('open_form', {'forms': ['timer_and_work_propose']}),
        _call('propose_timer_and_work_propose',
              {'operation': 'create_task', 'project_id': late_lake_house,
               'title': 'Fictional finish checklist', 'subtasks': ['Fictional check skirting']}),
        _text('The task is ready for review.'),
    ])
    out = _ask(admin, 'Prepare a finish checklist task with a subtask to check skirting.')
    assert out['drafts']
    assert 'Fictional check skirting' in json.dumps(out['preview']['items'][0]['after']['subtasks'])
    with SessionLocal() as db:
        assert db.scalar(select(Task.id).where(Task.title == 'Fictional finish checklist')) is None
    result = write(admin, 'post', f"/api/tickets/{out['ticket_id']}/approve-and-save", {'confirmed': []})
    assert result.status_code == 200, result.text
    with SessionLocal() as db:
        parent = db.scalar(select(Task).where(Task.title == 'Fictional finish checklist'))
        child = db.scalar(select(Task).where(Task.title == 'Fictional check skirting'))
        assert child.project_id == parent.project_id == late_lake_house
        assert db.get(TaskStructure, child.id).parent_task_id == parent.id


def test_leave_draft_is_bound_to_the_signed_in_employee_and_calendar_matches_people(admin, model, drafts, team):
    from studioos.work_mgmt_models import LeaveRequest
    from tests.test_people_leave import Y, decide, monday

    replies, _ = model
    day = monday(Y, 3).isoformat()
    args = {'leave_type': 'Casual', 'from_date': day, 'to_date': day, 'reason': 'Fictional private reason'}
    replies.extend([_call('open_form', {'forms': ['request_own_leave']}),
                    _call('propose_request_own_leave', args), _text('The leave request is ready for review.')])
    out = _ask(team['site'], 'Draft one day of casual leave for me.')
    assert out['drafts'] and out['preview']['items'][0]['after']['user_id'] == team['site_id']
    with SessionLocal() as db:
        assert db.scalar(select(LeaveRequest.id).where(LeaveRequest.user_id == team['site_id'])) is None
    assert decide(team['site'], out['ticket_id']).status_code == 403
    assert decide(team['manager'], out['ticket_id']).status_code == 200
    month = day[:7]
    approved = [row for row in admin.get('/api/people/leave', params={'month': month}).json()['leave']
                if row['state'] == 'approved']
    replies.extend([_call('approved_leave', {'month': month}), _text('Here is the approved leave calendar.')])
    calendar = _ask(admin, 'Who is on approved leave in this month?')
    assert calendar['blocks'][0]['rows'] == [[r['name'], r['from_date'], r['to_date']] for r in approved]
    assert 'Fictional private reason' not in json.dumps(calendar)
    from studioos.agent_drafts import propose
    with SessionLocal() as db:
        employee = db.get(User, team['site_id'])
        assert 'error' in propose('request_own_leave', {**args, 'user_id': team['manager_id']},
                                  employee, 'fictional-denied', {}, db=db)


def test_client_receipt_tool_matches_the_screen_fields_and_permissions(admin, books, drafts):
    from studioos.agent_drafts import propose, tools_for
    from studioos.sales_receipts import invoice_outstanding
    from studioos.sales_routes import SalesReceiptIn
    from types import SimpleNamespace

    with SessionLocal() as db:
        actor = db.scalar(select(User).where(User.username == 'admin'))
        invoice = db.scalar(select(SalesInvoice).where(SalesInvoice.invoice_number == 'INV-PILOT-1'))
        bank = db.scalar(select(GLAccount).where(GLAccount.entity_id == books['design'], GLAccount.kind == 'bank').limit(1))
        fields = {'invoice_id': invoice.id, 'deposit_account_id': bank.id, 'amount_paise': 12_345,
                  'receipt_date': invoice.invoice_date, 'reference': 'Fictional receipt parity'}
        sink = {}
        result = propose('record_client_receipt', fields, actor, 'fictional-receipt', sink, db=db)
        assert result.get('status'), result
        payload = sink['proposals'][0]['payload']
        assert {k: v for k, v in payload.items() if k != 'idempotency_key'} == SalesReceiptIn(**fields).model_dump(exclude={'request_key'})
        owed = invoice_outstanding(db, invoice.id)
        assert owed == 68_000
        oversized = propose('record_client_receipt', {**fields, 'amount_paise': owed + 1}, actor,
                            'fictional-too-high', {}, db=db)
        assert 'error' in oversized
        viewer = SimpleNamespace(role='viewer')
        assert not {'propose_record_client_receipt', 'propose_request_own_leave'} & {t['name'] for t in tools_for(viewer)}
        assert 'error' in propose('record_client_receipt', fields, viewer, 'fictional-denied', {}, db=db)


def test_sop_search_ranks_exact_code_and_finds_distinct_responsibilities_terms():
    rows = [
        {'id': 1, 'title': 'Lab sample handover', 'scope': 'Sample custody'},
        {'id': 2, 'title': 'Fictional project checks', 'responsibilities': 'Escalate a hygrometer failure'},
        {'id': 3, 'title': 'Lab guide', 'sop_code': 'LAB-SAMPLE-33'},
    ]
    assert [row['id'] for row in agent_pilot.rank_sop_candidates(rows, 'LAB-SAMPLE-33')][:1] == [3]
    assert [row['id'] for row in agent_pilot.rank_sop_candidates(rows, 'hygrometer hygrometer')] == [2]
    assert agent_pilot.rank_sop_candidates(rows, '  ') == []


def test_site_blocker_uses_latest_saved_report_and_hard_dependency(admin, late_lake_house, monkeypatch):
    from tests.conftest import approved_form

    key = 'site_blocker_preview'
    def alerts(client):
        result = client.get('/api/chat/alerts')
        assert result.status_code == 200, result.text
        return {row['key']: row for row in result.json()['alerts']}

    def report(note):
        return approved_form(admin, 'post', '/api/site-reports',
                             {'project_id': late_lake_house, 'note': note, 'date': local_today().isoformat()})

    monkeypatch.delenv('STUDIOOS_CHAT_SITE_BLOCKERS', raising=False)
    assert report('Blocked: Fictional plaster the north wall').status_code == 200
    assert key not in alerts(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_SITE_BLOCKERS', 'true')
    notice = alerts(admin)[key]
    assert notice['read_only'] is True and notice['view'] == 'tasks'
    assert 'Fictional tile laying' in notice['text'] and 'site report #' in notice['text']
    settings = '/api/settings/all/chat_site_preview_paused'
    assert write(admin, 'put', settings, {'value': True}).status_code == 200
    assert key not in alerts(admin)
    assert write(admin, 'put', settings, {'value': False}).status_code == 200
    assert key in alerts(admin)
    with _login('site.dw') as site:
        assert key not in alerts(site)
    assert report('No longer blocked: Fictional plaster the north wall').status_code == 200
    assert key not in alerts(admin)


def test_books_ageing_matches_the_same_screen_for_the_same_company(admin, books, model, drafts):
    from studioos.ageing import AGEING_BUCKETS

    with SessionLocal() as db:
        company = db.get(AccountingEntity, books['design']).name
    response = admin.get('/api/books/reports/ar-ageing', params={'entity_id': books['design']})
    assert response.status_code == 200, response.text
    screen = response.json()
    replies, _ = model
    replies.extend([
        _call('books_ageing', {'report': 'ar_ageing', 'company': company}),
        _text('Here is the Books receivables ageing report.'),
    ])
    result = _ask(admin, f'Show receivables ageing for {company}.')
    assert result['blocks'][0]['rows'] == (
        [[label, inr(screen['ageing'][key])] for key, label in AGEING_BUCKETS]
        + [['Total', inr(screen['total_receivable_paise'])]]
    )
    assert company in result['blocks'][0]['title']
    assert ('finance', books['design'], 'books_ageing') in _sources(result['session_id'])


@pytest.mark.parametrize(('register', 'fields'), [
    ('milestones', {'title': 'Fictional samples signed', 'target_date': '2027-01-09'}),
    ('drawings', {'drawing_no': 'FICTION-01', 'title': 'Fictional first floor', 'revision': 'R2'}),
    ('rfis', {'rfi_no': 'FICTION-RFI-01', 'title': 'Fictional riser location', 'due_date': '2027-01-09'}),
    ('boq', {'item_code': 'FICTION-BOQ', 'description': 'Fictional skirting', 'unit': 'sqft',
             'planned_qty': 10, 'completed_qty': 7.5, 'rate_paise': 984321}),
])
def test_work_register_uses_only_the_matching_screen_fields_and_project(admin, world, model, drafts, register, fields):
    from studioos import agent_blocks, agent_workflows

    project, _ = _lake_house()
    url = f'/api/work-mgmt/{register}'
    made = write(admin, 'post', url, {'project_id': project, **fields})
    assert made.status_code == 200, made.text
    replies, bodies = model
    spec = agent_workflows.REGISTERS[register]
    replies.extend([
        _call(agent_workflows.REGISTER, {'register': register, 'project': 'Fictional Lake House'}),
        _text('Here is the project register.'),
    ])
    with _login('site.dw') as site:
        regular = site.get(url, params={'project_id': project})
        assert regular.status_code == 200, regular.text
        row = regular.json()[register][0]
        # Compare directly to the canonical API, including its normalized display values.
        expected = [row[key] for _, key in spec[2]]
        assert any('Fiction' in str(value) for value in expected)
        result = _ask(site, f'Show the {register} for Fictional Lake House.')
        expected_block = agent_blocks.table({'columns': [label for label, _ in spec[2]], 'rows': [expected]},
                                           spec[0] + ' · Fictional Lake House')
        assert result['blocks'][0] == expected_block
        assert _data(bodies[1])['rows'] == [expected]
        assert '984321' not in _result_told(bodies[1])
        assert result['links'] == [{'kind': 'screen', 'view': 'workmgmt', 'label': 'Open Work hub'}]
        assert ('project', project, '') in _sources(result['session_id'])
        assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': []}).status_code == 200
        hidden = site.get('/api/chat/history/' + result['session_id']).json()['messages'][-1]
        assert hidden['sources_hidden'] and not hidden.get('blocks')
        replies.extend([
            _call(agent_workflows.REGISTER, {'register': register, 'project': 'Fictional Lake House'}),
            _text('I could not find that project.'),
        ])
        missed = _ask(site, f'Show the {register} for Fictional Lake House.')
        assert 'not find that project' in _data(bodies[-1])['error']
        assert not missed.get('blocks')


def test_bulk_reassignment_is_one_approval_and_only_edits_the_selected_assignee(admin, late_lake_house, model, drafts):
    from studioos.agent_workflows import BULK_REASSIGN

    with SessionLocal() as db:
        ids = list(db.scalars(select(Task.id).where(Task.project_id == late_lake_house,
                             Task.title.in_(('Fictional plaster the north wall', 'Fictional tile laying'))).order_by(Task.id)))
    assert len(ids) == 2
    # The ordinary form is the source of eligible people, regardless of what the model proposes.
    options = admin.get('/api/tasks/form-options', params={'project_id': late_lake_house}).json()
    assert any(p['username'] == 'site.dw' for p in options['project_context']['members'])

    def task_details():
        rows = [admin.get(f'/api/tasks/{ident}').json() for ident in ids]
        return [row.get('task', row) for row in rows]

    before = task_details()
    args = {'project_id': late_lake_house, 'task_ids': ids, 'assignee': 'site.dw'}
    replies, bodies = model
    replies.extend([_call(BULK_REASSIGN, args), _text('The reassignment draft is ready for you to review.')])
    output = _ask(admin, f'Draft reassigning tasks {ids[0]} and {ids[1]} to site.dw.')
    assert BULK_REASSIGN in [tool['name'] for tool in bodies[0]['tools']]
    assert len(output['drafts']) == 2
    changes = output['preview']['items']
    assert all(item['item_type'] == 'update_task' for item in changes)
    assert {item['after']['id'] for item in changes} == set(ids)
    assert all(item['after']['assignee'] == 'site.dw' for item in changes)
    after_draft = task_details()
    assert [row['assignee'] for row in after_draft] == [row['assignee'] for row in before]
    receipt_path = f"/api/tickets/{output['ticket_id']}/approve-and-save"
    response = write(admin, 'post', receipt_path, {'confirmed': []})
    assert response.status_code == 200, response.text
    saved = task_details()
    assert all(row['assignee'] == 'site.dw' for row in saved)
    for old, new in zip(before, saved):
        assert all(old.get(key) == new.get(key) for key in ('title', 'status', 'due_date', 'collaborators'))
    write(admin, 'post', receipt_path, {'confirmed': []})
    assert [row.get('revision_no') for row in task_details()] == [row.get('revision_no') for row in saved]

    # A regular form edit invalidates the original before/after snapshot. No part of a stale batch may apply.
    replies.extend([_call(BULK_REASSIGN, {**args, 'assignee': 'manager.dw'}), _text('The draft is ready.')])
    stale = _ask(admin, 'Draft reassigning the same two tasks to manager.dw.')
    assert len(stale['drafts']) == 2
    normal_edit = write(admin, 'patch', f'/api/tasks/{ids[1]}', {'assignee': 'admin'})
    assert normal_edit.status_code == 200, normal_edit.text
    normal_saved = write(admin, 'post', f"/api/tickets/{normal_edit.json()['ticket_id']}/approve-and-save", {'confirmed': []})
    assert normal_saved.status_code == 200, normal_saved.text
    changed = write(admin, 'post', f"/api/tickets/{stale['ticket_id']}/approve-and-save", {'confirmed': []})
    assert changed.status_code >= 400, changed.text
    assert [row['assignee'] for row in task_details()] == ['site.dw', 'admin']


def test_bulk_reassignment_refuses_closed_hidden_and_denied_requests(admin, late_lake_house, model, drafts):
    from studioos.agent_workflows import BULK_REASSIGN

    with SessionLocal() as db:
        visible = db.scalar(select(Task.id).where(Task.title == 'Fictional tile laying'))
        hidden = db.scalar(select(Task.id).where(Task.title == 'Fictional hidden task'))
    args = {'project_id': late_lake_house, 'task_ids': [visible, hidden], 'assignee': 'site.dw'}
    replies, bodies = model
    replies.extend([_call(BULK_REASSIGN, args), _text('No reassignment was drafted.')])
    with _login('site.dw') as site:
        rejected = _ask(site, 'Draft reassigning two tasks to site.dw.')
        assert 'unavailable or closed' in _result_told(bodies[-1])
        assert not rejected.get('drafts') and 'Fictional hidden task' not in _result_told(bodies[-1])
    from studioos.agent_workflows import bulk_tool, draft_bulk
    with SessionLocal() as db:
        viewer = db.scalar(select(User).where(User.username == 'viewer.dw'))
        assert bulk_tool(viewer) is None
        sink = {}
        assert 'not available' in draft_bulk(db, viewer, args, 'fictional-viewer', sink)['error']
        assert not sink


def test_work_register_reads_every_visible_project_when_none_is_named(admin, world, model, drafts):
    """It used to ask "Which project should I look up?" before looking at all. Sensy now looks first."""
    from studioos.agent_workflows import REGISTER

    replies, bodies = model
    replies.extend([_call(REGISTER, {'register': 'rfis'}), _text('No RFIs are recorded.')])
    result = _ask(admin, 'Show RFIs.')
    assert not result.get('questions')
    looked_up = json.dumps(bodies[-1]['messages'], ensure_ascii=False)
    assert 'RFIs and submittals · all projects' in looked_up and '0 found in' in looked_up
    assert not result.get('blocks')         # there are none, and an empty table is not shown


def test_the_register_across_projects_never_reads_a_project_the_person_is_not_on(admin, world, model, drafts, monkeypatch):
    from studioos import work_mgmt_routes
    from studioos.agent_workflows import REGISTER

    opened = []
    monkeypatch.setattr(work_mgmt_routes, 'list_rfis', lambda ident, user, db: opened.append(ident) or {'rfis': []})
    replies, _ = model
    replies.extend([_call(REGISTER, {'register': 'rfis'}), _text('No RFIs are recorded.')])
    with _login('site.dw') as site:
        _ask(site, 'Show RFIs.')
    assert opened == [_lake_house()[0]]



def test_workload_uses_eligible_team_and_matches_capacity_screen(admin, late_lake_house, model, drafts):
    from studioos.agent_workflows import CAPACITY
    replies, bodies = model
    members = admin.get('/api/tasks/form-options', params={'project_id': late_lake_house}).json()['project_context']['members']
    names = {row['id']: row['username'] for row in members}
    board = admin.get('/api/work-mgmt/capacity').json()['capacity']
    eligible = [r for r in board if r['user_id'] in names]
    eligible.sort(key=lambda r: (r['overloaded'], r['overdue_tasks'], r['open_tasks'], r['user_id']))
    replies.extend([_call(CAPACITY, {'project_id': late_lake_house}), _text('Here is the current capacity board.')])
    output = _ask(admin, 'Compare the workload for Fictional Lake House.')
    assert output['blocks'][0]['rows'] == [[names[r['user_id']], r['open_tasks'], r['overdue_tasks'],
        'Yes' if r['overloaded'] else 'No', r['overload_basis']] for r in eligible[:8]]
    assert not output.get('drafts')
    with _login('site.dw') as site:
        replies.extend([_call(CAPACITY, {'project_id': late_lake_house}), _text('Team planning is unavailable.')])
        denied = _ask(site, 'Compare the workload for Fictional Lake House.')
        assert CAPACITY not in {tool['name'] for tool in bodies[-2]['tools']}
        assert not denied.get('blocks') and 'unavailable' in _result_told(bodies[-1])


def test_books_performance_uses_normal_rows_and_rejects_stale_company(admin, books, model, drafts, monkeypatch):
    from studioos import books_routes
    from studioos.agent_workflows import PERFORMANCE
    with SessionLocal() as db:
        company = db.get(AccountingEntity, books['design']).name
    calls = []
    def budget(entity_id, year_month, user, db):
        calls.append((entity_id, year_month))
        return {'rows': [{'name': 'Fictional sample cost', 'budget_paise': 100001, 'actual_paise': 120003,
                          'variance_paise': -20002, 'status': 'Over budget'}]}
    monkeypatch.setattr(books_routes, 'report_budget_vs_actual', budget)
    args = {'report': 'budget_variance', 'month': '2026-11', 'company': company}
    replies, bodies = model
    replies.extend([_call(PERFORMANCE, args), _text('The recorded amounts are shown below.')])
    output = _ask(admin, f'Show November 2026 budget variance for {company}.')
    assert calls == [(books['design'], '2026-11')]
    assert output['blocks'][0]['rows'] == [['Fictional sample cost', inr(100001), inr(120003), inr(-20002), 'Over budget']]
    assert ('finance', books['design'], PERFORMANCE) in _sources(output['session_id'])
    for month in ('2026-13', '2026-1', ' 2026-11'):
        replies.extend([_call(PERFORMANCE, {**args, 'month': month}), _text('Please choose a month.')])
        invalid = _ask(admin, f'Show budget variance for {company} in {month}.')
        assert 'Which month should I use? Enter YYYY-MM.' in invalid['questions']
        assert not invalid.get('blocks') and len(calls) == 1
    replies.extend([_call(PERFORMANCE, args), _text('Which company should I use?')])
    missing = _ask(admin, 'Show November 2026 budget variance.', output['session_id'])
    assert missing['questions'] and not missing.get('blocks') and len(calls) == 1
    with _login('site.dw') as site:
        replies.extend([_call(PERFORMANCE, args), _text('Books reports are unavailable.')])
        denied = _ask(site, f'Show November 2026 budget variance for {company}.')
        assert PERFORMANCE not in {tool['name'] for tool in bodies[-2]['tools']}
        assert not denied.get('blocks') and len(calls) == 1


def test_project_profitability_never_returns_other_projects_or_zero_for_missing_activity(admin, books, model, drafts, monkeypatch):
    from studioos import books_routes
    from studioos.agent_workflows import PERFORMANCE
    with SessionLocal() as db:
        company = db.get(AccountingEntity, books['design']).name
    rows = [{'project_id': None, 'project_name': 'Fictional overhead'},
            {'project_id': books['project_id'], 'income_paise': 90501, 'cogs_paise': 7500,
             'gross_profit_paise': 83001, 'operating_expense_paise': 502, 'staff_time_paise': 100, 'net_profit_paise': 82399}]
    def profit(entity_id, start, end, user, db):
        assert (entity_id, start, end) == (books['design'], '2028-02-01', '2028-02-29')
        return {'rows': rows}
    monkeypatch.setattr(books_routes, 'report_project_profitability', profit)
    args = {'report': 'project_profitability', 'company': company, 'project_id': books['project_id'], 'month': '2028-02'}
    replies, bodies = model
    for populated in (True, False):
        replies.extend([_call(PERFORMANCE, args), _text('Here is what Books could verify.')])
        result = _ask(admin, f'Show project profitability for {company} in February 2028.')
        assert 'Fictional overhead' not in _result_told(bodies[-1])
        if populated:
            assert result['blocks'][0]['rows'][-1] == ['Net profit', inr(82399)]
            rows.pop()
        else:
            assert not result.get('blocks') and 'No recorded project activity' in _result_told(bodies[-1])


def test_distribution_excludes_overload_and_is_stable():
    from studioos.agent_workflows import _distribution
    people = [dict(user_id=i, username=f'fictional{i}', open_tasks=0, overdue_tasks=0, overloaded=i == 1)
              for i in (3, 2, 1)]
    assert _distribution([21, 18], people) == [(18, 'fictional2'), (21, 'fictional3')]
    assert _distribution([18, 21], people[::-1]) == [(18, 'fictional2'), (21, 'fictional3')]
    assert not _distribution([18, 21], people[1:])


def test_distribution_is_review_only_and_rejects_partial_batches(admin, late_lake_house, model, drafts):
    from studioos.agent_workflows import DISTRIBUTE, distribute, distribution_tool
    with SessionLocal() as db:
        ids = list(db.scalars(select(Task.id).where(Task.project_id == late_lake_house,
                         Task.title.in_(('Fictional plaster the north wall', 'Fictional tile laying'))).order_by(Task.id)))
        owner = db.scalar(select(User).where(User.username == 'admin'))
        site = db.scalar(select(User).where(User.username == 'site.dw'))
        args = {'project_id': late_lake_house, 'task_ids': ids, 'candidates': ['site.dw', 'manager.dw']}
        assert distribution_tool(site) is None
        sink = {}
        assert 'error' in distribute(db, site, args, 'fixture', sink)
        assert 'error' in distribute(db, owner, {**args, 'task_ids': [ids[0], 987654321]}, 'fixture', sink)
        assert not sink.get('proposals')
        assert 'question' in distribute(db, owner, {**args, 'candidates': ['site.dw', 'site.dw']}, 'fixture', sink)
        assert not sink.get('proposals')
    replies, bodies = model
    replies.extend([_call(DISTRIBUTE, args), _text('Please review these changes.')])
    output = _ask(admin, f'Distribute tasks {ids[0]} and {ids[1]} between site.dw and manager.dw.')
    assert DISTRIBUTE in [tool['name'] for tool in bodies[0]['tools']]
    assert len(output['drafts']) == 2
    proposed = {item['after']['id']: item['after']['assignee'] for item in output['preview']['items']}
    assert set(proposed) == set(ids) and set(proposed.values()) == {'site.dw', 'manager.dw'}
    with SessionLocal() as db:
        assert all(db.get(Task, i).assignee == 'Ravi Fict' for i in ids)
    response = write(admin, 'post', f"/api/tickets/{output['ticket_id']}/approve-and-save", {'confirmed': []})
    assert response.status_code == 200, response.text
    with SessionLocal() as db:
        assert all(db.get(Task, i).assignee == proposed[i] for i in ids)


@pytest.mark.parametrize(('register', 'fields', 'edit'), [
    ('milestones', {'title': 'Fictional joinery'}, {'progress_pct': 35}),
    ('drawings', {'drawing_no': 'FA-8', 'title': 'Fictional detail'}, {'revision': 'R3'}),
    ('rfis', {'rfi_no': 'FR-6', 'title': 'Fictional opening'}, {'response': 'Fictional answer'}),
    ('boq', {'item_code': 'FB-3', 'description': 'Fictional plaster', 'planned_qty': 21}, {'completed_qty': 12.5}),
])
def test_work_hub_approval_and_retry_match_screen(admin, world, model, drafts, register, fields, edit):
    from studioos import work_hub_tickets as hub

    project, _ = _lake_house()
    url = f'/api/work-mgmt/{register}'
    replies, bodies = model

    def rows():
        return admin.get(url, params={'project_id': project}).json()[register]

    def draft(operation, data):
        args = dict(data, operation=operation, register=register, project_id=project)
        replies.extend([_call(hub.TOOL, args), _text('Review the proposed Work Hub change.')])
        out = _ask(admin, f'Draft a fictional {register} change for Fictional Lake House: {data}')
        assert hub.TOOL in [tool['name'] for tool in bodies[-2]['tools']]
        assert out['preview']['items'][0]['item_type'] == hub.TYPE
        assert out['drafts'][0]['version'] == 1
        item = out['preview']['items'][0]
        url = f"/api/tickets/{out['ticket_id']}"
        preview = admin.get(url, params={'preview_item': item['id']})
        assert preview.status_code == 200, preview.text
        proof = preview.json()
        assert proof['fingerprint'] == item['review_fingerprint']
        assert proof['register'] == register and proof['item_id'] == item['id']
        assert (proof['saved'] is None) == (operation == 'create')
        assert all(proof['proposed'][k] == v for k, v in data.items() if k != 'record_id')
        assert 'rate_paise' not in proof['proposed'] and 'file_link' not in proof['proposed']
        assert admin.get(url, params={'preview_item': -1}).status_code == 404
        return url + '/approve-and-save'

    before = rows()
    path = draft('create', fields)
    assert rows() == before
    saved = write(admin, 'post', path, {'confirmed': []})
    assert saved.status_code == 200, saved.text
    assert write(admin, 'post', path, {'confirmed': []}).status_code == 409
    created = rows()
    assert len(created) == len(before) + 1
    row = next(r for r in created if all(r[k] == v for k, v in fields.items()))
    path = draft('update', dict(edit, record_id=row['id']))
    assert rows() == created
    saved = write(admin, 'post', path, {'confirmed': []})
    assert saved.status_code == 200, saved.text
    changed = next(r for r in rows() if r['id'] == row['id'])
    assert all(changed[k] == v for k, v in edit.items())
    assert len(rows()) == len(created)


def test_work_hub_normal_edit_invalidates_pending_approval(admin, world, model, drafts):
    from studioos import work_hub_tickets as hub
    project, _ = _lake_house()
    url = '/api/work-mgmt/milestones'
    made = write(admin, 'post', url, {'project_id': project, 'title': 'Fictional mockup'})
    ident = made.json()['milestone']['id']
    args = dict(register='milestones', operation='update', project_id=project, record_id=ident, progress_pct=15)
    model[0].extend([_call(hub.TOOL, args), _text('Review this draft.')])
    out = _ask(admin, 'Draft 15% progress on the fictional mockup.')
    assert write(admin, 'patch', f'{url}/{ident}', {'title': 'Changed on screen'}).status_code == 200
    stale = admin.get(f"/api/tickets/{out['ticket_id']}", params={'preview_item': out['preview']['items'][0]['id']})
    assert stale.status_code == 409
    refused = write(admin, 'post', f"/api/tickets/{out['ticket_id']}/approve-and-save", {'confirmed': []})
    assert refused.status_code == 422, refused.text
    row = next(r for r in admin.get(url, params={'project_id': project}).json()['milestones'] if r['id'] == ident)
    assert row['title'] == 'Changed on screen' and row['progress_pct'] == 0


def test_work_hub_proposal_checks_roles_scope_fields_and_evidence(admin, world, drafts):
    from types import SimpleNamespace
    from studioos import work_hub_tickets as hub
    project, _ = _lake_house()
    assert hub.tool(SimpleNamespace(active=True, role='viewer')) is None
    args = dict(register='drawings', operation='create', project_id=project, drawing_no='F-01', title='Fixture')
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'site.dw'))
        sink = {}
        for extra in ({'send_for_revision': True}, {'project_id': -1}, {'rate_paise': 100},
                      {'file_link': 'https://example.invalid'}, {'discipline': 'unknown'}):
            assert 'error' in hub.propose(db, user, {**args, **extra}, sink)
        assert not sink.get('proposals')
        assert 'status' in hub.propose(db, user, args, sink)
        assert 'error' in hub.propose(db, user, args, sink)
        assert len(sink['proposals']) == 1
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': []}).status_code == 200
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'site.dw'))
        assert 'error' in hub.propose(db, user, args, {})


def test_work_preview_links_only_recorded_dependencies_and_rechecks_access(admin, world, model, drafts):
    from studioos import work_hub_tickets as hub

    project, _ = _lake_house()
    url = '/api/work-mgmt/milestones'
    parent = write(admin, 'post', url, {'project_id': project, 'title': 'Fictional plan'}).json()['milestone']
    child = write(admin, 'post', url, {'project_id': project, 'title': 'Fictional inspection',
                                       'depends_on_id': parent['id'], 'target_date': '2028-01-04'}).json()['milestone']
    args = dict(register='milestones', operation='update', project_id=project,
                record_id=parent['id'], target_date='2028-01-06')
    model[0].extend([_call(hub.TOOL, args), _text('Review the milestone change.')])
    with _login('site.dw') as site:
        out = _ask(site, 'Draft a target date change for Fictional plan to 6 January 2028.')
        path = f"/api/tickets/{out['ticket_id']}"
        params = {'preview_item': out['preview']['items'][0]['id']}
        preview = site.get(path, params=params)
        assert preview.status_code == 200, preview.text
        assert preview.json()['dependencies'] == [
            {'id': child['id'], 'title': child['title'], 'target_date': '2028-01-04', 'relation': 'successor'}]
        assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': []}).status_code == 200
        denied = site.get(path, params=params)
        assert denied.status_code in (403, 404, 422)
        assert 'Fictional inspection' not in denied.text
        assert admin.get(path, params=params).status_code == 409


def test_a_studio_account_expense_is_sent_to_the_costs_form_not_to_petty_cash(admin, one_company, model, drafts):  # noqa: F811
    """Seen live: "paid from the studio account" went to the site expense, which only knows petty cash and own pocket,
    and Sensy told the owner to have a petty cash account set up."""
    project_id, _ = _lake_house()
    replies, bodies = model
    args = _expense_args(project_id)
    args['fields']['personal_payment'] = False
    replies.append(_call('draft_action', args, 'a1'))
    replies.append(_text('Noted.'))
    _ask(admin, 'add an expense of 2,500 for cement at Fictional Lake House, paid from the studio account by UPI')
    told = _told(bodies[1]) if '_told' in globals() else bodies[1]['messages'][-1]['content'][-1]['content']
    assert 'open_form costs_and_payments' in told
    from studioos import chat_structured_drafts as structured
    assert 'record_cost' in structured.OPERATIONS['costs_and_payments']


def test_numbers_and_yes_no_sent_as_text_are_saved_as_numbers_and_yes_no(drafts):  # noqa: F811
    """Seen live: the model sent "250000" and "false" to the costs form; they were saved as text, so the card showed no
    amount, and "false" reads as yes."""
    from studioos import chat_structured_drafts as structured

    _, payload, _, _ = structured.prepare('costs_and_payments', {
        'operation': 'record_cost',
        'project_id': '1', 'amount_paise': '250000', 'paid_through_id': '3', 'personal_payment': 'false',
        'no_vendor': 'true', 'no_vendor_name': '2024', 'date': '2026-12-25'}, 'm1', agent=True)
    assert payload['amount_paise'] == 250000 and payload['project_id'] == 1 and payload['paid_through_id'] == 3
    assert payload['personal_payment'] is False and payload['no_vendor'] is True
    assert payload['no_vendor_name'] == '2024' and payload['date'] == '2026-12-25'


def test_the_same_change_is_not_drafted_twice_unless_another_one_is_asked_for(admin, one_company, model, drafts):  # noqa: F811
    """Seen live: the same reminder asked three times left three identical drafts waiting."""
    project_id, _ = _lake_house()
    replies, _bodies = model
    ask = 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket'

    def once(words):
        replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
        replies.append(_text('Your expense is ready to check.'))
        return _ask(admin, words)

    first = once(ask)
    before = _counts()
    second = once(ask)
    assert 'already waiting for approval' in second['reply'] and f'#{first["ticket_id"]}' in second['reply']
    assert not second.get('item_id') and _counts() == before
    third = once('add another expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    assert third.get('item_id') and third['item_id'] != first['item_id']


def test_an_expense_card_shows_no_internal_codes(admin, one_company, model, drafts):  # noqa: F811
    project_id, _ = _lake_house()
    replies, _bodies = model
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Ready.'))
    out = _ask(admin, 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    keys = {f['key'] for f in out['preview']['items'][0]['fields']}
    assert not keys & {'request_key', 'idempotency_key', 'site_expense', 'no_vendor'}
    assert {'amount_paise', 'project_id'} <= keys


@pytest.mark.parametrize('switch, expected', [('', False), ('true', True)])
def test_the_draft_card_says_whether_it_may_be_approved_from_chat(admin, one_company, model, drafts, monkeypatch, switch, expected):  # noqa: F811
    monkeypatch.setenv('STUDIOOS_CHAT_APPROVE', switch)
    project_id, _ = _lake_house()
    replies, _bodies = model
    replies.append(_call('draft_action', _expense_args(project_id), 'a1'))
    replies.append(_text('Ready.'))
    out = _ask(admin, 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    assert out['preview']['chat_approve'] is expected and out['preview']['can_approve'] is True


def test_an_expense_that_needs_a_saved_supplier_is_not_drafted_without_one(admin, one_company, drafts):  # noqa: F811
    """Seen live: ₹2,500 was drafted with "No supplier", looked ready, and was refused only when approved."""
    from studioos import agent_drafts
    project_id, _ = _lake_house()
    args = {'operation': 'record_cost', 'project_id': project_id, 'amount_paise': 250_000, 'no_vendor': True,
            'no_vendor_name': 'Fictional Cement Traders', 'personal_payment': False, 'date': '2026-12-25'}
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.role == 'admin'))
        refused = agent_drafts.propose('costs_and_payments', dict(args), owner, 'm1', {}, db=db)
        assert 'needs a saved supplier' in refused['error'] and 'Fictional Cement Traders' in refused['error']
        allowed = agent_drafts.propose('costs_and_payments', {**args, 'amount_paise': 10_000}, owner, 'm2', {}, db=db)
        assert 'saved supplier' not in str(allowed)


@pytest.mark.parametrize('amount, drafted', [(10_000, 'no_vendor'), (250_000, 'suggested_vendor_name')])
def test_a_new_supplier_name_on_an_expense_never_gives_a_card_that_approval_refuses(admin, one_company, model, drafts, amount, drafted):  # noqa: F811
    """Seen live: the costs form drafted "New supplier: ...", showed Approve, and approving always refused it. A small
    amount becomes "No supplier"; a larger one is drafted but says what is needed and is not offered for approval."""
    project_id, _ = _lake_house()
    with SessionLocal() as db:
        bank = db.scalar(select(GLAccount.id).where(GLAccount.kind == 'bank'))
        expense = db.scalar(select(GLAccount.id).where(GLAccount.kind == 'expense'))
    replies, _bodies = model
    replies.extend([_call('open_form', {'forms': ['costs_and_payments']}, 'o1'),
                    _call('propose_costs_and_payments', {
                        'project_id': project_id, 'amount_paise': amount, 'date': '2026-12-25',
                        'paid_through_id': bank, 'expense_account_id': expense,
                        'suggested_vendor_name': 'Fictional Cement Traders'}, 'p1'),
                    _text('Ready to check.')])
    out = _ask(admin, 'record a cement cost for Fictional Lake House from the bank, to Fictional Cement Traders')
    item = out['preview']['items'][0]
    assert drafted in item['after']
    if drafted == 'no_vendor':
        assert item['after']['no_vendor_name'] == 'Fictional Cement Traders' and not item.get('problems')
        assert 'suggested_vendor_name' not in item['after']
    else:
        assert 'Add Fictional Cement Traders as a supplier' in item['problems'][0]



def test_after_a_change_is_saved_the_same_chat_says_plainly_to_start_a_new_one(admin, one_company, model, drafts):  # noqa: F811
    """Seen live: "Conversation already finalized ... Could you send the corrected or missing details?" One chat holds one
    change request."""
    project_id, _ = _lake_house()
    replies, _bodies = model
    replies.extend([_call('draft_action', _expense_args(project_id), 'a1'), _text('Ready.')])
    first = _ask(admin, 'add an expense of 2,500 for cement at Fictional Lake House, paid from my pocket')
    fingerprints = {str(i['id']): i['review_fingerprint'] for i in first['preview']['items']}
    saved = write(admin, 'post', f'/api/tickets/{first["ticket_id"]}/approve-and-save',
                  {'review_fingerprints': fingerprints, 'confirmed': []})
    assert saved.status_code == 200, saved.text
    replies.extend([_call('draft_action', _expense_args(project_id, 100_000), 'a2'), _text('Ready.')])
    again = _ask(admin, 'add an expense of 1,000 for sand at Fictional Lake House, paid from my pocket', first['session_id'])
    assert 'Start a new chat' in again['reply'] and 'finalized' not in again['reply'] and 'missing details' not in again['reply']
    assert not again.get('item_id')


def test_opening_the_costs_form_brings_the_paying_accounts_with_it(admin, one_company, model, drafts):  # noqa: F811
    """Seen live: the model ran out of lookups searching for the bank and expense accounts, and drafted nothing."""
    replies, bodies = model
    replies.extend([_call('open_form', {'forms': ['costs_and_payments']}, 'o1'), _text('Which project?')])
    _ask(admin, 'add an expense of 2,500 for cement, paid from the studio bank account')
    with SessionLocal() as db:
        bank = db.scalar(select(GLAccount).where(GLAccount.kind == 'bank'))
        opened = bodies[1]['messages'][-1]['content'][-1]['content']
        assert '"paid_through"' in opened and bank.name in opened and f'"id": {bank.id}' in opened
        assert '"expense_account_id"' in opened


@pytest.mark.parametrize('said, expected', [
    ('Only Loss of pay can be asked for', 'Only Loss of pay can be asked for. No record changed.'),
    ('Which company is this for?', 'Which company is this for? No record changed.')])
def test_a_refusal_reads_as_two_sentences(said, expected):
    """Seen live: "... can be asked for No record changed." """
    from studioos.main import _nothing_changed
    assert _nothing_changed(said) == expected


def test_opening_a_sales_form_brings_the_company_and_its_sales_accounts(admin, one_company, model, drafts):  # noqa: F811
    """Seen live: the invoice stopped because the model could not find the income account in its lookups."""
    replies, bodies = model
    replies.extend([_call('open_form', {'forms': ['draft_sales_invoice']}, 'o1'), _text('Which client?')])
    _ask(admin, 'make a sales invoice for the design fee')
    opened = bodies[1]['messages'][-1]['content'][-1]['content']
    assert '"income"' in opened and '"receivable"' in opened and '"entity_id"' in opened
    with SessionLocal() as db:
        for account in db.scalars(select(GLAccount).where(GLAccount.kind.in_(('income', 'debtor')))):
            assert account.name in opened


def test_an_invoice_card_reads_in_plain_words(admin, one_company):  # noqa: F811
    """Seen live: "Client id", "Ar account id", lines as raw code and blank optional fields listed as still to fill in."""
    from studioos import chat_ux
    from studioos.main import _internal_field

    assert chat_ux.FIELD_LABELS['client_id'] == 'Client' and chat_ux.FIELD_LABELS['ar_account_id'] == 'Receivable account'
    said = chat_ux.format_value('lines', [{'income_account_id': 6, 'description': 'Design fee', 'quantity': 1,
                                           'rate_paise': 10_000_000, 'tax_rate_bps': 0}])
    assert said == 'Design fee · 1 × ₹1,00,000 · GST 0%'
    for key in ('note', 'place_of_supply', 'time_entry_ids', 'retention_paise', 'expense_ids'):
        assert _internal_field('sales_invoice', key, {key: None})
    assert not _internal_field('sales_invoice', 'note', {'note': 'Thank you'})
    assert chat_ux.FIELD_LABELS['deposit_account_id'] == 'Paid into' and chat_ux.FIELD_LABELS['tds_paise'] == 'TDS'
    assert chat_ux.format_value('receipt_date', '2026-12-25') == '25 Dec 2026'
    assert _internal_field('sales_receipt', 'tds_paise', {'tds_paise': 0})
