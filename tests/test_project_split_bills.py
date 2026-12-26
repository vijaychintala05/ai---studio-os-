"""Supplier bills shared between projects, and what was paid on them, reach the right project on every screen.

The ledger keeps one line per account and posts payments without a project; project_split works the projects out from
the bill's own lines. Fictional data only."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos.db import FinanceDirectBill, FinanceDirectBillPayment, GLAccount, GLLine, Project, SessionLocal, User
from studioos.project_split import share

from .conftest import write
from .test_books_date_order import INVOICE_DATE, _approve, _propose, _receipt, sales  # noqa: F401  (sales is a fixture)
from .test_books_projects_one_truth import ok
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart

DAY = '2026-04-10'


@pytest.fixture
def site(admin):
    entity, first, vendor = _setup_with_chart(admin)
    r = write(admin, 'post', '/api/projects', {'name': 'Fictional Second Villa', 'budget': '500000', 'company_id': entity})
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        second = db.scalar(select(Project.id).where(Project.name == 'Fictional Second Villa'))
        bank = db.scalar(select(GLAccount.id).where(GLAccount.entity_id == entity, GLAccount.kind == 'bank'))
    return {'entity': entity, 'first': first, 'second': second, 'vendor': vendor, 'bank': bank,
            'cement': _acc_by_code(entity, 'CEMENT').id}


def bill(admin, s, number, *parts):
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': s['entity'], 'supplier_id': s['vendor'], 'invoice_number': number, 'bill_date': DAY,
        'due_date': '2026-05-10', 'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0,
        'amount_paise': sum(paise for _, paise in parts),
        'lines': [{'account_id': s['cement'], 'project_id': pid, 'description': 'Fictional cement', 'amount_paise': paise,
                   'tax_rate_bps': 0} for pid, paise in parts]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        return db.scalar(select(FinanceDirectBill.id).where(FinanceDirectBill.invoice_number == number))


def pay(admin, s, bill_id, paise, ref):
    return save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill_id, 'paid_through_id': s['bank'], 'amount_paise': paise, 'payment_reference': ref,
        'payment_date': DAY, 'idempotency_key': ref.lower()}))['id']


def view(admin, pid):
    return admin.get(f'/api/books/projects/{pid}/accounting').json()


def costs(admin, s):
    """Every reader of one project's cost, for both projects; each reader must agree."""
    out = []
    rows = {r['project_id']: r for r in admin.get(f"/api/books/reports/project-profitability?entity_id={s['entity']}").json()['rows']}
    budgets = {b['id']: b for b in admin.get('/api/budgets').json()}
    for pid in (s['first'], s['second']):
        register = admin.get(f'/api/finance-ledger/project-costs/{pid}').json()
        party = next((p for p in admin.get(f"/api/books/parties/{s['vendor']}").json()['projects'] if p['id'] == pid), {})
        row = rows.get(pid, {'cogs_paise': 0, 'operating_expense_paise': 0})
        from studioos.operating_totals import period_expense
        with SessionLocal() as db:
            month = period_expense(db, '2026-04-01', '2026-05-01', {pid})
        seen = {admin.get(f'/api/projects/{pid}/page').json()['data']['money']['cost_to_date_paise'],
                budgets[pid]['actual_paise'], view(admin, pid)['actual_cost_paise'],
                row['cogs_paise'] + row['operating_expense_paise'], register['posted_material_expense_net_paise'],
                sum(e['amount_paise'] * (1 if e['side'] == 'debit' else -1) for e in register['entries']),
                party.get('spending_paise', 0), month}
        assert len(seen) == 1, seen
        out.append(seen.pop())
    return out, sum(rows.get(None, {}).get(k, 0) for k in ('cogs_paise', 'operating_expense_paise'))


def test_a_share_never_loses_a_paisa():
    assert share(100, {1: 1, 2: 1, None: 1}) == {1: 33, 2: 33, None: 34}
    assert sum(share(39, {1: 50, 2: 37}).values()) == 39
    assert share(10, {}) == {}


def test_one_account_shared_by_two_projects_and_the_office_costs_each_its_own_part(admin, site):
    number = bill(admin, site, 'SPLIT-1', (site['first'], 600_001), (site['second'], 300_000), (None, 99_999))
    assert costs(admin, site) == ([600_001, 300_000], 99_999)
    pnl = admin.get(f"/api/books/reports/pnl?entity_id={site['entity']}").json()
    assert pnl['total_expense_paise'] == 1_000_000                 # the company total does not change

    save(admin, propose(admin, 'finance_reverse_direct_bill', {'bill_id': number, 'reason': 'Fictional duplicate bill'}))
    assert costs(admin, site) == ([0, 0], 0)
    assert view(admin, site['first'])['cash']['owed_to_suppliers_paise'] == 0


def test_moving_a_shared_line_to_another_account_keeps_each_projects_cost(admin, site):
    bill(admin, site, 'SPLIT-MOVE', (site['first'], 600_000), (site['second'], 400_000))
    with SessionLocal() as db:
        line = db.scalar(select(GLLine.id).where(GLLine.account_id == site['cement'], GLLine.side == 'debit'))
        other = db.scalar(select(GLAccount.id).where(
            GLAccount.entity_id == site['entity'], GLAccount.kind == 'expense', GLAccount.posting_allowed.is_(True),
            GLAccount.active.is_(True), GLAccount.id != site['cement']))
    r = write(admin, 'post', '/api/books/accounts/move-entries', {
        'entity_id': site['entity'], 'from_account_id': site['cement'], 'to_account_id': other, 'line_ids': [line],
        'reason': 'Fictional wrong account chosen'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    pnl = admin.get(f"/api/books/reports/pnl?entity_id={site['entity']}&project_id={site['first']}").json()
    by_account = {row['account_id']: row['amount_paise'] for row in pnl['expenses']}
    assert (by_account.get(site['cement'], 0), by_account[other]) == (0, 600_000)


def test_paying_a_bill_shows_as_paid_out_on_its_projects(admin, site):
    alone = bill(admin, site, 'ALONE-1', (site['first'], 500_000))
    pay(admin, site, alone, 200_000, 'FICT-PAY-1')
    cash = view(admin, site['first'])['cash']
    assert (cash['paid_out_paise'], cash['cash_position_paise'], cash['owed_to_suppliers_paise']) == (200_000, -200_000, 300_000)

    shared = bill(admin, site, 'SHARED-1', (site['first'], 600_000), (site['second'], 400_000))
    second_payment = pay(admin, site, shared, 500_000, 'FICT-PAY-2')
    first, second = view(admin, site['first']), view(admin, site['second'])
    assert (first['cash']['paid_out_paise'], second['cash']['paid_out_paise']) == (500_000, 200_000)
    assert (first['cash']['owed_to_suppliers_paise'], second['cash']['owed_to_suppliers_paise']) == (600_000, 200_000)
    for data in (first, second):
        assert data['bills_owed_paise'] == data['cash']['owed_to_suppliers_paise']
    company = admin.get(f"/api/books/reports/cash-flow?entity_id={site['entity']}").json()
    assert company['outflow_paise'] == 700_000                      # both projects together, and still one payment each
    april = admin.get(f"/api/books/reports/cash-flow?entity_id={site['entity']}&project_id={site['first']}&date_from=2026-05-01").json()
    assert (april['opening_cash_paise'], april['outflow_paise']) == (-500_000, 0)

    save(admin, propose(admin, 'finance_reverse_direct_bill_payment', {
        'payment_id': second_payment, 'reason': 'Fictional payment entered twice'}))
    first = view(admin, site['first'])['cash']
    assert (first['paid_out_paise'], first['owed_to_suppliers_paise']) == (200_000, 900_000)
    with SessionLocal() as db:                                       # nothing posted was changed to get here
        journals = select(FinanceDirectBillPayment.journal_id)
        assert set(db.scalars(select(GLLine.project_id).where(GLLine.journal_id.in_(journals)))) == {None}


def test_an_advance_used_on_a_bill_is_taken_off_what_the_project_owes(admin):
    from .test_undo_bill_advance import _advance_on_bill

    _, pid, *_ = _advance_on_bill(admin)
    data = view(admin, pid)
    assert data['cash']['owed_to_suppliers_paise'] == data['bills_owed_paise'] == 1_740_000


def test_a_supplier_credit_on_a_bill_is_taken_off_once(admin, site):
    from .test_books_balance_consistency import _vendor_credit

    number = bill(admin, site, 'CREDITED-1', (site['first'], 500_000))
    save(admin, _vendor_credit(admin, site['entity'], site['vendor'], site['first'], _acc_by_code(site['entity'], '2100'),
                               _acc_by_code(site['entity'], 'CEMENT'), 'FICT-DN-1', 100_000, bill=number).json())
    data = view(admin, site['first'])
    assert data['cash']['owed_to_suppliers_paise'] == data['bills_owed_paise'] < 500_000


def test_asking_what_a_material_cost_counts_each_projects_part(admin, site):
    from studioos.cost_question import spent

    bill(admin, site, 'ASK-1', (site['first'], 600_000), (site['second'], 400_000))
    with SessionLocal() as db:
        assert spent(db, 'cement', {site['second']})['by_company'] == {site['entity']: 400_000}
        assert spent(db, 'cement')['by_company'] == {site['entity']: 1_000_000}


# Budget alerts at approval -----------------------------------------------------------------------------------------
def alerts(pid):
    from studioos.budget_models import BudgetBreach
    with SessionLocal() as db:
        return list(db.scalars(select(BudgetBreach.actual_paise).where(BudgetBreach.project_id == pid, BudgetBreach.acknowledged_at.is_(None))))


def test_approving_a_bill_over_budget_logs_the_alert_and_undoing_it_closes_it(admin, site):
    number = bill(admin, site, 'OVER-1', (site['second'], 50_000_001))        # budget ₹5,00,000
    assert alerts(site['second']) == [50_000_001] and alerts(site['first']) == []
    save(admin, propose(admin, 'finance_reverse_direct_bill', {'bill_id': number, 'reason': 'Fictional duplicate bill'}))
    assert alerts(site['second']) == []


def test_a_shared_bill_logs_the_alert_only_for_the_project_it_takes_over_budget(admin, site):
    bill(admin, site, 'OVER-2', (site['first'], 1_000), (site['second'], 60_000_000))
    assert alerts(site['second']) == [60_000_000] and alerts(site['first']) == []


def test_approving_an_order_over_budget_logs_the_alert(admin, site):
    save(admin, propose(admin, 'finance_po', {'entity_id': site['entity'], 'supplier_id': site['vendor'],
                                              'project_id': site['second'], 'po_number': 'OVER-PO', 'amount_paise': 60_000_000}))
    assert alerts(site['second']) == [60_000_000]


# The chat summary --------------------------------------------------------------------------------------------------
def test_the_chat_summary_shows_the_project_pages_figures(admin, sales):
    from studioos.money_format import inr_with_paise as rs

    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, INVOICE_DATE, 'fict-chat-rcpt')))
    pid = sales['project_id']
    name = next(p['name'] for p in admin.get('/api/projects').json() if p['id'] == pid)
    data = view(admin, pid)
    r = write(admin, 'post', '/api/chat', {'message': f'show project accounting for {name}'})
    text = r.json()['reply']
    for words in (f"Approved budget: {rs(data['budget_paise'])}", f"Invoiced to the client: {rs(data['invoiced_paise'])}",
                  f"received {rs(data['received_paise'])}", f"owed by the client {rs(data['receivable_paise'])}",
                  f"owed to suppliers {rs(data['cash']['owed_to_suppliers_paise'])}",
                  f"Net profit in Books (invoiced less costs): {rs(data['pnl']['net_profit_paise'])}",
                  f"Cash position: {rs(data['cash']['cash_position_paise'])}"):
        assert words in text, (words, text)


def test_the_chat_summary_asks_which_project_and_takes_the_answer(admin, site):
    first = write(admin, 'post', '/api/chat', {'message': 'show project accounting'}).json()
    assert 'which project' in first['reply'].lower()
    second = write(admin, 'post', '/api/chat', {'session_id': first['session_id'], 'message': 'Fictional Second Villa'}).json()
    assert 'Money summary for Fictional Second Villa' in second['reply']


def test_roles_without_money_never_get_the_chat_summary(admin, site):
    from types import SimpleNamespace

    from studioos.chat_actions import run_ai_action
    for role in ('site_engineer', 'architect', 'viewer'):
        reply = run_ai_action(None, SimpleNamespace(role=role, id=1), 'books_project_accounting', {'project': 'Fictional Second Villa'}, 1)
        assert '₹' not in reply['text'] and 'role' in reply['text'].lower()


@pytest.mark.parametrize(('question', 'topic'), [
    ('What is the profit of {p}?', 'profit'), ("What's {p}'s profit?", 'profit'), ('are we making money on {p}', 'profit'),
    ('cash position of {p}', 'cash'), ('How much has the client paid on {p}?', 'received'),
    ('How much has the client paid us for {p} so far?', 'received'), ('how much have we received for {p}', 'received'),
    ('How much does the client owe us on {p}?', 'receivable'), ('How much is owed to suppliers on {p}?', 'payable'),
    ('how much do we owe vendors for {p}', 'payable'), ('How much have we invoiced for {p}?', 'invoiced'),
    ('How much have we paid out on {p}?', 'paid_out'), ('show the money summary for {p}', 'summary'),
    # Not plain questions about one whole project: the rest of chat answers.
    ('What is the profit of {p} last month?', None), ('What is the profit?', None), ('The client paid 50000 on {p}', None),
    ('Client paid 50000 for {p}, record it', None), ('What is the profit of {p} and Fictional Other House?', None),
    ('How much did we spend on cement at {p}?', None), ('create a task to check the profit of {p}', None),
])
def test_which_questions_are_about_one_projects_money(question, topic):
    from studioos.project_question import read

    got = read(question.replace('{p}', 'Fictional Villa'), ['Fictional Villa', 'Fictional Other House'])
    assert (got and got[0]) == topic


def test_chat_answers_project_money_questions_with_the_pages_figures(admin, sales):
    from studioos.money_format import inr

    _approve(admin, _propose(admin, 'sales_receipt', _receipt(sales, INVOICE_DATE, 'fict-ask-rcpt')))
    pid = sales['project_id']
    name = next(p['name'] for p in admin.get('/api/projects').json() if p['id'] == pid)
    data = view(admin, pid)
    tickets = len(admin.get('/api/tickets').json())
    for question, figure in ((f'What is the profit of {name}?', data['pnl']['net_profit_paise']),
                             (f'How much has the client paid on {name}?', data['received_paise']),
                             (f'How much does the client owe us on {name}?', data['receivable_paise']),
                             (f'How much have we invoiced for {name}?', data['invoiced_paise']),
                             (f'What is the cash position of {name}?', data['cash']['cash_position_paise'])):
        body = write(admin, 'post', '/api/chat', {'message': question}).json()
        assert figure and inr(figure) in body['reply'], (question, body['reply'])
    assert len(admin.get('/api/tickets').json()) == tickets          # a question never drafts an entry


def test_a_hidden_project_and_a_role_without_money_get_no_figures(admin, site):
    from types import SimpleNamespace

    from studioos.project_question import answer
    question = 'What is the profit of Fictional Second Villa?'
    with SessionLocal() as db:
        hidden = answer(db, SimpleNamespace(role='site_engineer', id=999), question)               # not on the project: the same words, and no name
        assert 'role' in hidden['text'] and '₹' not in hidden['text'] and 'Second Villa' not in hidden['text']
        from studioos.db import ProjectMember
        member = db.scalar(select(User.id))
        db.add(ProjectMember(project_id=site['second'], user_id=member))
        db.flush()
        reply = answer(db, SimpleNamespace(role='site_engineer', id=member), question)
        assert '₹' not in reply['text'] and 'role' in reply['text']
        db.rollback()
