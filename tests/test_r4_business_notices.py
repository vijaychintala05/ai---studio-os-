"""Business notices (work, approvals, money, system). Fictional data only."""
import datetime as dt

from sqlalchemy import select

from studioos import business_notices as B
from studioos.db import (ApprovalTicketItem, JobRun, NotificationEvent, SessionLocal, Task, TaskComment, User, now)
from studioos.security import hash_password
from tests.conftest import approved_form, write
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts

TODAY = dt.date(2026, 12, 20)


def person(db, username, role='staff'):
    u = User(username=username, display_name=username.title(), role=role, password_hash=hash_password('CobaltTest-Strong92!'), active=True)
    db.add(u)
    db.flush()
    return u


def sent():
    with SessionLocal() as db:
        return [(e.kind.split(':')[0], e.urgency, e.title, e.body) for e in db.scalars(select(NotificationEvent).order_by(NotificationEvent.id))]


def titles_are_safe():
    for _, _, title, _ in sent():
        assert not any(c.isdigit() for c in title) and '₹' not in title, title


def test_a_task_given_to_someone_else_notifies_them_once(admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Villa N', 'budget': '10000'}).json()
    with SessionLocal() as db:
        ana = person(db, 'fictional_ana', 'manager')
        db.commit()
    approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Order tiles', 'assignee': 'Fictional_Ana'})
    with SessionLocal() as db:
        assert B.task_assigned(db, TODAY) == 1
        db.commit()
        assert B.task_assigned(db, TODAY) == 0
    assert [(k, t) for k, _, t, _ in sent()] == [('task_new', 'A task was given to you')]
    titles_are_safe()


def test_a_mention_notifies_only_the_person_named(admin):
    p = approved_form(admin, 'post', '/api/projects', {'name': 'Villa M', 'budget': '10000'}).json()
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Check plan'}).json()
    with SessionLocal() as db:
        ben = person(db, 'fictional_ben', 'manager')
        person(db, 'fictional_cy', 'manager')
        db.add(TaskComment(task_id=t['id'], author_id=None, author_name='Admin', body='please look @fictional_ben', mentions=['fictional_ben']))
        db.commit()
        assert B.mentions(db, TODAY) == 1
        db.commit()
        assert db.scalars(select(NotificationEvent.recipient_id)).all() == [ben.id]


def test_job_failure_goes_to_admin_only(admin):
    with SessionLocal() as db:
        person(db, 'fictional_staff', 'staff')
        db.add(JobRun(job='rhythm_morning', outcome='failed', detail='boom', started_at=now()))
        db.commit()
        assert B.job_failures(db, TODAY) == 1
        db.commit()
        who = {db.get(User, e.recipient_id).role for e in db.scalars(select(NotificationEvent))}
        assert who == {'admin'}
    assert sent()[0][1] == 'urgent'


def test_waiting_drafts_go_to_approvers_once_a_day(admin):
    approved_form(admin, 'post', '/api/projects', {'name': 'Villa W', 'budget': '10000'})
    with SessionLocal() as db:
        item = db.scalars(select(ApprovalTicketItem)).first()
        assert item is not None
        item.status = 'pending'
        db.commit()
        assert B.approvals(db, TODAY) >= 1
        db.commit()
        assert B.approvals(db, TODAY) == 0


def test_overdue_invoice_and_month_close_reminders_go_to_money_roles(admin):
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity_id)
    r = write(admin, 'post', '/api/sales/invoices', {
        'entity_id': entity_id, 'client_id': sa['client_id'], 'project_id': proj_id, 'invoice_number': 'INV-N-001',
        'invoice_date': '2026-11-10', 'due_date': '2026-12-10', 'supply_type': 'intra', 'ar_account_id': sa['ar_id'],
        'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Design milestone', 'sac_hsn': '998391',
                   'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]})
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200
    with SessionLocal() as db:
        person(db, 'fictional_site', 'site_engineer')
        db.commit()
        assert B.invoices_overdue(db, TODAY) >= 1
        assert B.invoices_overdue(db, TODAY) == 0
        B.month_not_closed(db, dt.date(2026, 12, 3))
        assert B.month_not_closed(db, dt.date(2026, 12, 20)) == 0      # only in the first days of a month
        db.commit()
        for e in db.scalars(select(NotificationEvent)):
            assert db.get(User, e.recipient_id).role in ('admin', 'accounts', 'manager')   # never the site engineer
    kinds = {k for k, *_ in sent()}
    assert {'inv_late', 'month'} <= kinds
    titles_are_safe()


def test_one_failing_check_does_not_stop_the_rest(admin, monkeypatch):
    def boom(db, today):
        raise RuntimeError('fictional failure')
    monkeypatch.setattr(B, 'QUICK', (boom, B.job_failures))
    with SessionLocal() as db:
        db.add(JobRun(job='rhythm_owner', outcome='failed', detail='x', started_at=now()))
        db.commit()
        assert B.send_all(db, TODAY, 3) == 1


def test_bills_bank_lines_and_budgets(admin):
    from studioos.budget_models import BudgetBreach
    entity_id, _, _, _, proj_id = _setup_company_and_vendor(admin)
    with SessionLocal() as db:
        from studioos.budget_models import WorkBudget
        budget = WorkBudget(project_id=proj_id, scope='project', amount_paise=1_000_000)
        db.add(budget)
        db.flush()
        assert B.bills_due(db, TODAY) == 0 and B.bank_lines_unmatched(db, TODAY) == 0   # nothing owed, nothing unmatched
        db.add(BudgetBreach(budget_id=budget.id, project_id=proj_id, actual_paise=1_200_000, budget_paise=1_000_000))
        db.commit()
        assert B.budgets_passed(db, TODAY) >= 1
        db.commit()
        assert B.budgets_passed(db, TODAY) == 0
    assert 'budget' in {k for k, *_ in sent()}
    titles_are_safe()


def test_approved_notice_text_has_no_raw_field_dump():
    from studioos.business_notices import plain_summary
    raw = 'New vendor Test Interiors drafted in Books\n{"account_name": "", "bank_ifsc": "", "email": ""}'
    assert plain_summary(raw) == 'New vendor Test Interiors drafted in Books'
    assert plain_summary('Vendor X "bank_ifsc": "", "email": ""') == 'Vendor X'
    assert plain_summary(None) == ''
    assert len(plain_summary('word ' * 100)) <= 120


def test_whats_pending_falls_back_when_the_agent_fails(monkeypatch):
    from studioos import agent_chat, main, providers
    from studioos.agent_loop import AgentError
    from studioos.providers import offline_parse
    monkeypatch.setattr(providers, 'resolve_credentials', lambda provider: ('fake-key', 'fake-model', None))
    def boom(*args, **kwargs):
        raise AgentError('The AI did not return an answer.')
    monkeypatch.setattr(agent_chat, 'answer', boom)
    # No error text is shown: the caller gets None and uses the built-in readers.
    assert main._agent_reply(None, None, "What's pending?", 'openai', None, 1) is None
    parsed = offline_parse("What's pending?", [])
    assert parsed['intent'] == 'query_tasks' and parsed['data']['with_approvals'] is True
