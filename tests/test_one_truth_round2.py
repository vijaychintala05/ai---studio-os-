"""Single source of truth, round 2 (Dec 2026 report): each test makes something in one place and reads it back in the
other, so two screens, or a screen and a rule, can never tell two stories about the same figure. Fictional data only."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import select

from studioos.db import (ClosedAccountingPeriod, FinancePurchaseOrder, Party, Project, SalesInvoice, SessionLocal,
                         Task)

from .conftest import approved_form, write
from .test_books_ageing_due_date import _invoice
from .test_books_balance_consistency import _vendor_credit
from .test_books_projects_one_truth import _new_project, _salary, money, ok, propose
from .test_integrity_direct_bills import _bill
from .test_v018_time_app import save as time_save, staff, team, workday  # noqa: F401  (team is a fixture)
from .test_v098_universal_accounting import FICTIONAL_BILL_DATES, propose as books_propose, save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def _task(admin, pid, title='Fictional drawings', **extra):
    return approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': title, **extra}).json()


def _approved_time(admin, team, task_id, minutes=180, day=None):
    time_save(admin, team['manager'], 'time_log', {'task_id': task_id, 'work_date': day or workday(), 'minutes': minutes})
    eid = team['manager'].get('/api/time/entries').json()[0]['id']
    time_save(admin, team['manager'], 'time_submit', {'entry_id': eid})
    return eid


def _project_with_client(admin, name='Fictional One Truth Villa'):
    entity, _, vid = _setup_with_chart(admin)
    cid = _client(admin, 'Fictional Truth Client')
    pid = _new_project(admin, name, company_id=entity, client_id=cid)
    return entity, pid, cid, vid


def _invoice_id(number):
    with SessionLocal() as db:
        return db.scalar(select(SalesInvoice.id).where(SalesInvoice.invoice_number == number))


# 1. The Dashboard's cost total is the ledger -------------------------------------------------------------------
def test_approved_staff_time_does_not_add_to_the_firm_cost_total_a_second_time(admin, team):
    _, pid, _ = _setup_with_chart(admin)
    task = _task(admin, pid)
    ok(admin, _salary(admin, admin, team['manager_id'], 20_800_000).json()['ticket_id'])     # ₹1,000 an hour
    before = admin.get('/api/summary').json()['costs']
    time_save(admin, admin, 'time_approve', {'entry_id': _approved_time(admin, team, task['id'])})
    after = admin.get('/api/summary').json()['costs']
    # The salary behind the time is booked in Books when it is paid; the project carries the time, and the firm total
    # stays the ledger, as on the profitability report (Office / Overhead gives it back).
    assert after['actual_paise'] == before['actual_paise'] and after['staff_time_paise'] == 0
    row = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    assert row['staff_time_paise'] == 300_000 and row['actual_paise'] == money(admin, pid)['cost_to_date_paise']


# 2, 11. Contract value and budget from an invoice ---------------------------------------------------------------
def test_contract_value_from_an_invoice_is_before_gst_and_the_invoice_cannot_be_reversed_under_its_budget(admin):
    entity, pid, cid, _ = _project_with_client(admin)
    _invoice(admin, entity, cid, pid, 'TRUTH-INV-1', invoice_days_ago=0, due_in=30)          # ₹10,000 + 18% GST
    iid = _invoice_id('TRUTH-INV-1')
    made = write(admin, 'post', f'/api/projects/{pid}/budget-from-invoice',
                 {'invoice_id': iid, 'basis': 'full_invoice', 'reason': 'Fictional budget from the first invoice'})
    assert made.status_code == 200, made.text
    ok(admin, made.json()['ticket_id'])
    with SessionLocal() as db:
        p = db.get(Project, pid)
        assert (p.contract_value_paise, p.approved_budget_paise, p.budget_source_invoice_id) == (1_000_000, 1_000_000, iid)

    refused = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_reverse_invoice', 'evidence': 'Fictional',
                                                               'data': {'invoice_id': iid, 'reason': 'Fictional wrong invoice'}})
    assert refused.status_code in (400, 422) and 'sets the approved budget' in refused.text

    ok(admin, propose(admin, 'update_project', {'id': pid, 'amount_paise': 900_000})['ticket_id'])   # set by hand
    with SessionLocal() as db:
        assert db.get(Project, pid).budget_source_invoice_id is None
    save(admin, books_propose(admin, 'sales_reverse_invoice', {'invoice_id': iid, 'reason': 'Fictional wrong invoice'}))


# 3. A project's client after sales -------------------------------------------------------------------------------
def test_a_project_with_invoices_keeps_its_client(admin):
    entity, pid, cid, _ = _project_with_client(admin)
    other = _client(admin, 'Zeta Banyan Homes')
    _invoice(admin, entity, cid, pid, 'TRUTH-INV-2', invoice_days_ago=0, due_in=30)
    r = write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'evidence': 'Fictional',
                                                       'data': {'id': pid, 'client_id': other}})
    assert r.status_code in (400, 422) and "client can't change" in r.text
    with SessionLocal() as db:
        assert db.get(Project, pid).client_id == cid


# 12. A supplier credit follows its bill's project ------------------------------------------------------------------
def test_a_supplier_credit_on_a_bill_must_name_the_bills_project(admin):
    entity, pid, vid = _setup_with_chart(admin)
    other = _new_project(admin, 'Fictional Second Site', company_id=entity)
    cement, ap = _acc_by_code(entity, 'CEMENT'), _acc_by_code(entity, '2100')
    bill = _bill(admin, entity, vid, pid, cement)
    wrong = _vendor_credit(admin, entity, vid, other, ap, cement, 'TRUTH-DN-1', 100_000, bill=bill)
    assert wrong.status_code in (400, 422) and 'Choose that project' in wrong.text
    save(admin, _vendor_credit(admin, entity, vid, pid, ap, cement, 'TRUTH-DN-2', 100_000, bill=bill).json())


# 13, 14. Older bills against a whole order, and bills split across projects ---------------------------------------
def _po_bill(admin, entity, vid, pid, number, amount, dates=None):
    po = save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                                         'po_number': f'PO-{number}', 'amount_paise': amount}))
    return save(admin, books_propose(admin, 'finance_bill', {**(dates or FICTIONAL_BILL_DATES), 'po_id': po['id'],
                                                             'invoice_number': number, 'amount_paise': amount}))


def test_the_project_accounting_view_counts_older_order_bills_and_only_its_share_of_split_bills(admin):
    entity, pid, vid = _setup_with_chart(admin)
    assert write(admin, 'put', f'/api/finance-ledger/purchase-path/{entity}', {'path': 'bills'}).status_code == 200
    _po_bill(admin, entity, vid, pid, 'TRUTH-PO-BILL', 200_000)
    other = _new_project(admin, 'Fictional Split Site', company_id=entity)
    cement = _acc_by_code(entity, 'CEMENT')
    r = write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vid, 'invoice_number': 'TRUTH-SPLIT', 'bill_date': '2026-04-10',
        'due_date': '2026-05-10', 'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0,
        'amount_paise': 400_000,
        'lines': [{'account_id': cement.id, 'project_id': pid, 'description': 'Fictional cement', 'amount_paise': 100_000, 'tax_rate_bps': 0},
                  {'account_id': cement.id, 'project_id': other, 'description': 'Fictional cement', 'amount_paise': 300_000, 'tax_rate_bps': 0}]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    mine = admin.get(f'/api/books/projects/{pid}/accounting').json()
    theirs = admin.get(f'/api/books/projects/{other}/accounting').json()
    assert (mine['bills_total_paise'], mine['bills_owed_paise']) == (300_000, 300_000)      # ₹2,000 order bill + ₹1,000 share
    assert (theirs['bills_total_paise'], theirs['bills_owed_paise']) == (300_000, 300_000)


def test_month_end_counts_overdue_older_order_bills_like_the_bills_list(admin):
    entity, pid, vid = _setup_with_chart(admin)
    assert write(admin, 'put', f'/api/finance-ledger/purchase-path/{entity}', {'path': 'bills'}).status_code == 200
    _po_bill(admin, entity, vid, pid, 'TRUTH-LATE', 150_000)                    # due 2026-02-14, unpaid
    month = admin.get(f'/api/books/month-end?entity_id={entity}&year_month=2026-02').json()
    late = next(i for i in month['items'] if i['key'] == 'overdue_bills')
    assert late['status'] == 'attention' and late['detail'].startswith('1 overdue')


# 15. The company's GSTIN and its state code ------------------------------------------------------------------------
def test_the_company_state_code_must_be_the_state_its_gstin_starts_with(admin):
    entity, _, _ = _setup_with_chart(admin)
    bad = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_tax_setting', 'evidence': 'Fictional',
                                                           'data': {'entity_id': entity, 'gstin': '29ABCDE1234F1ZW', 'state_code': '27'}})
    assert bad.status_code in (400, 422) and 'registered in state 29' in bad.text
    save(admin, books_propose(admin, 'finance_tax_setting', {'entity_id': entity, 'gstin': '29ABCDE1234F1ZW', 'state_code': '29'}))


# 17. Leave goes through the balance once a policy exists -----------------------------------------------------------
def test_calendar_leave_is_refused_once_the_leave_policy_is_set_so_it_always_comes_off_a_balance(admin, team):
    from .test_people_phase1 import save as people_save
    from .test_v018_time_app import propose as time_propose

    day = workday(3)
    year = int(day[:4])
    people_save(admin, admin, 'people_leave_policy_set', {'year': year, 'monthly_limit': 2, 'types': [
        {'name': 'Casual', 'yearly_days': 8, 'carry_forward_max': 0}]})
    r = time_propose(team['site'], 'leave_record', {'user_id': team['site_id'], 'start_date': day, 'end_date': day})
    assert r.status_code == 400 and 'People > Leave' in r.text


# 18. Time on a finished project -------------------------------------------------------------------------------------
def test_time_on_a_finished_project_gets_the_same_warning_as_a_cost(admin):
    from studioos.ticket_intelligence import finished_project_flags

    _, pid, _ = _setup_with_chart(admin)
    task = _task(admin, pid)
    ok(admin, propose(admin, 'update_project', {'id': pid, 'stage': 'Completed'})['ticket_id'])
    with SessionLocal() as db:
        flags = finished_project_flags(db, 'time_log', {'task_id': task['id'], 'minutes': 60})
    assert flags and 'This project is finished' in flags[0] and 'time' in flags[0]


# 19. Staff time in a closed month --------------------------------------------------------------------------------
def test_time_cannot_be_approved_into_a_month_the_books_have_closed(admin, team):
    from .test_v018_time_app import propose as time_propose

    entity, pid, _ = _setup_with_chart(admin)
    task = _task(admin, pid)
    day = workday()
    eid = _approved_time(admin, team, task['id'], day=day)
    with SessionLocal() as db:
        db.add(ClosedAccountingPeriod(entity_id=entity, year_month=day[:7], ticket_id=1))
        db.commit()
    r = time_propose(admin, 'time_approve', {'entry_id': eid})
    assert r.status_code == 400 and 'closed in the books' in r.text


# 20, 21. One start date and one estimate per task -------------------------------------------------------------------
def test_a_task_has_one_start_date_and_one_estimate_whichever_screen_set_them(admin):
    from studioos.time_models import TaskEstimate
    from studioos.work_models import TaskStructure
    from .test_v017_work_rules_app import save as work_save
    from .test_v018_time_app import save as t_save

    _, pid, _ = _setup_with_chart(admin)
    task = _task(admin, pid, due_date='2026-12-31')
    work_save(admin, 'work_task_structure', {'task_id': task['id'], 'start_date': '2026-12-20'})
    t_save(admin, admin, 'task_estimate', {'task_id': task['id'], 'minutes': 240})
    with SessionLocal() as db:
        t = db.get(Task, task['id'])
        assert (t.start_date, db.get(TaskStructure, t.id).start_date) == ('2026-12-20', '2026-12-20')
        assert (t.estimated_minutes, db.get(TaskEstimate, t.id).minutes) == (240, 240)
    ok(admin, propose(admin, 'update_task', {'id': task['id'], 'start_date': '', 'estimated_minutes': None})['ticket_id'])
    with SessionLocal() as db:
        t = db.get(Task, task['id'])
        assert not t.start_date and not db.get(TaskStructure, t.id).start_date
        assert t.estimated_minutes is None and db.get(TaskEstimate, t.id) is None


# 24. A done task is 100% ------------------------------------------------------------------------------------------
def test_a_task_marked_done_from_any_screen_is_100_percent(admin):
    _, pid, _ = _setup_with_chart(admin)
    task = _task(admin, pid)
    ok(admin, propose(admin, 'update_task', {'id': task['id'], 'status': 'done'})['ticket_id'])
    with SessionLocal() as db:
        assert db.get(Task, task['id']).progress == 100


# 22. The hours shown beside the hourly cost --------------------------------------------------------------------------
def test_people_shows_the_hours_the_hourly_cost_was_worked_out_from(admin, team):
    from studioos.db import User
    from studioos.people_rules import productive_figures

    ok(admin, _salary(admin, admin, team['site_id'], 20_800_000).json()['ticket_id'])     # 208 hours -> ₹1,000
    time_save(admin, admin, 'time_setting', {'key': 'work_monthly_hours', 'value': 160})
    with SessionLocal() as db:
        fig = productive_figures(db, db.get(User, team['site_id']))
    assert (fig['monthly_hours'], fig['hourly_cost_paise']) == (208, 100_000)


# 8. Workload uses the person's own working day -----------------------------------------------------------------------
def test_the_workload_check_uses_the_persons_own_working_day_from_people(admin, team):
    from .test_people_phase1 import save as people_save

    _, pid, _ = _setup_with_chart(admin)
    people_save(admin, admin, 'person_job_change', {'user_id': team['site_id'], 'effective_from': '2020-01-01',
                                                   'daily_minutes': 240, 'reason': 'Fictional half days'})
    due_day = dt.date.today() + dt.timedelta(days=14)
    while due_day.weekday() == 6:
        due_day += dt.timedelta(days=1)
    due = due_day.isoformat()
    name = 'Site.Fict'
    r = admin.get('/api/time/workload', params={'assignee': name, 'due_date': due, 'start_date': due, 'estimate_minutes': 300})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['person_known'] is True
    assert body['overloaded_days'] == [due]          # 5 hours against the person's 4, not the firm's 8


# 9, 25. One over-budget rule, and no stale alerts ------------------------------------------------------------------
def test_an_order_that_takes_known_costs_past_the_budget_logs_the_alert_the_screens_show(admin):
    from studioos.budget_models import BudgetBreach
    from studioos.budget_rules import log_breaches

    entity, pid, vid = _setup_with_chart(admin)       # budget ₹10,00,000
    save(admin, books_propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': vid, 'project_id': pid,
                                                    'po_number': 'TRUTH-OVER', 'amount_paise': 150_000_000}))
    with SessionLocal() as db:
        log_breaches(db, pid)
        db.commit()
    row = next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)
    assert row['over_budget'] is True
    with SessionLocal() as db:
        open_rows = db.scalars(select(BudgetBreach).where(BudgetBreach.project_id == pid,
                                                          BudgetBreach.acknowledged_at.is_(None))).all()
        assert [b.actual_paise for b in open_rows] == [150_000_000]

    ok(admin, propose(admin, 'update_project', {'id': pid, 'amount_paise': 200_000_000})['ticket_id'])   # budget raised
    assert next(b for b in admin.get('/api/budgets').json() if b['id'] == pid)['over_budget'] is False
    with SessionLocal() as db:
        assert db.scalar(select(BudgetBreach.id).where(BudgetBreach.project_id == pid,
                                                       BudgetBreach.acknowledged_at.is_(None))) is None


# 10d. One firm day ---------------------------------------------------------------------------------------------------
def test_the_time_screens_and_books_use_the_same_firm_day(monkeypatch):
    from studioos import runtime_clock
    from studioos.chart_of_accounts import local_today
    from studioos.time_rules import studio_today

    monkeypatch.setattr(runtime_clock, 'utc_now', lambda: dt.datetime(2026, 3, 31, 19, 0, tzinfo=dt.timezone.utc))
    assert studio_today() == local_today() == dt.date(2026, 4, 1)          # 00:30 in India
    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Europe/London')
    assert studio_today() == local_today() == dt.date(2026, 3, 31)


def test_a_bill_line_keeps_its_quantity_and_rate_and_the_form_asks_for_them(admin):
    """The bill form asks for quantity and rate per line, the line amount is their product, and copying the bill keeps both."""
    from pathlib import Path
    from studioos.db import FinanceDirectBill
    js = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'books.js').read_text()
    assert 'name="line_qty"' in js and 'name="line_rate"' in js and 'unit_rate_paise' in js
    entity, pid, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    line = {'account_id': cement.id, 'project_id': pid, 'description': 'Fictional 18mm ply', 'tax_rate_bps': 0}
    body = {'entity_id': entity, 'supplier_id': vid, 'invoice_number': 'TRUTH-QTY', 'bill_date': '2026-04-10',
            'due_date': '2026-05-10', 'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0,
            'amount_paise': 450_000}
    wrong = write(admin, 'post', '/api/books/bills', {**body, 'lines': [{**line, 'amount_paise': 450_000, 'quantity': 10,
                                                                          'unit_rate_paise': 40_000}]})
    assert wrong.status_code in (400, 422) and 'quantity times unit rate' in wrong.text
    r = write(admin, 'post', '/api/books/bills', {**body, 'lines': [{**line, 'amount_paise': 450_000, 'quantity': 10,
                                                                      'unit_rate_paise': 45_000}]})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        bill_id = db.scalar(select(FinanceDirectBill.id).where(FinanceDirectBill.invoice_number == 'TRUTH-QTY'))
    tpl = admin.get(f'/api/books/bills/{bill_id}/copy-template').json()
    assert (tpl['lines'][0]['quantity'], tpl['lines'][0]['unit_rate_paise'], tpl['lines'][0]['amount_paise']) == (10, 45_000, 450_000)
