import pytest
from sqlalchemy import select

from studioos.db import Base, SessionLocal, User, WriteJournal
from studioos.time_models import TimeEntry
from .test_v018_time_app import log
from .conftest import approved_form
from .test_v093_mcp_app import call, key, on


# These tables hold sign-in state, messages, the draft and intake workflow,
# service settings, and infrastructure logs. Their own lifecycle rules apply.
OPERATIONAL_TABLES = {
    'ai_call_log', 'ai_corrections', 'approval_ticket_items', 'approval_tickets',
    'asked_questions', 'audit_events', 'chat_alert_preferences', 'chat_feedback', 'chat_figure_snapshots', 'chat_block_snapshots',
    'chat_card_tokens', 'chat_messages', 'chat_revisions', 'chat_sessions',
    'connector_tokens', 'context_summaries', 'improve_suggestions', 'intake_items',
    'finance_saved_reports', 'finance_report_schedules', 'finance_journal_templates', 'finance_auto_reversals', 'finance_bank_import_mappings',   # a person's saved report and its delivery setting: preferences, like finance_account_watches
    'finance_account_watches', 'notification_events', 'notification_preferences', 'notification_reads', 'notification_pushes', 'push_subscriptions',   # v0.31 R1, phone alerts: system alerts, like summary_deliveries
    'notification_email_choices', 'notification_emails', 'calendar_feeds', 'google_connections', 'todoist_connections', 'user_profiles', 'invitations', 'password_resets', 'record_follows', 'private_record_notes',   # email notices and calendar links: delivery settings, like push_subscriptions
    'job_runs', 'login_attempts', 'login_sessions', 'mcp_calls', 'new_type_inbox',
    'schema_migrations', 'settings', 'summary_deliveries', 'time_timers', 'users',
    'write_journal', 'passkeys', 'passkey_challenges', 'enrolment_links',
    # AI chat V2 (schema v103): the chat's own working state. A draft is still an approval ticket item, so no business row is written here.
    'ai_turns', 'ai_turn_events', 'ai_drafts', 'ai_draft_versions', 'chat_message_sources',
}


def test_every_business_model_has_both_write_guards(admin):
    from studioos import db as models

    expected = set(Base.metadata.tables) - OPERATIONAL_TABLES
    assert OPERATIONAL_TABLES <= set(Base.metadata.tables)
    tracked = {entry if isinstance(entry, str) else entry.__tablename__ for entry in models._TRACKED}
    missing_orm = expected - tracked
    missing_sql = set()
    for table in sorted(expected):
        with SessionLocal() as db:
            db.info.update(write_source='ai:fictional-guard-check', ai_origin=True)
            # A zero-row write checks the connection guard without mutating a record.
            identifier = db.bind.dialect.identifier_preparer.quote(table)
            try:
                db.connection().exec_driver_sql(f'DELETE FROM {identifier} WHERE 1=0')
            except PermissionError:
                continue
            missing_sql.add(table)
    assert not (missing_orm or missing_sql), (
        f'Missing from ORM or journal: {sorted(missing_orm)}. Missing from SQL guard: {sorted(missing_sql)}.'
    )


def test_ai_time_write_requires_approval_and_approved_time_is_logged(admin):
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.username == 'admin'))
        db.info.update(write_source='ai:fictional-time', ai_origin=True)
        db.add(TimeEntry(user_id=user_id, activity='Fictional measuring', work_date='2026-01-05', minutes=25))
        with pytest.raises(PermissionError, match='approved ticket item'):
            db.flush()
        db.rollback()

    entry_id = log(admin, admin, minutes=25, activity='Fictional measuring')
    with SessionLocal() as db:
        event = db.scalar(select(WriteJournal).where(
            WriteJournal.entity_type == 'timeentry', WriteJournal.entity_id == entry_id,
            WriteJournal.operation == 'insert',
        ))
        assert event is not None and event.source == 'ai:ticket-commit' and event.original_chat_message_id


@pytest.mark.parametrize('tool', ['list_projects', 'get_project_status', 'get_budget_summary'])
def test_connector_summaries_display_1999_paise(admin, monkeypatch, tool):
    on(monkeypatch)
    name = 'Fictional Paise Site'
    approved = approved_form(admin, 'post', '/api/projects', {'name': name, 'budget': '19.99'})
    assert approved.status_code == 200, approved.text
    token = key(admin).json()['token']
    args = {} if tool == 'list_projects' else {'project': name}
    result = call(admin, token, tool, args)
    assert '₹19.99' in result['content'][0]['text']
    assert '₹19.98' not in result['content'][0]['text']
    structured = result['structuredContent']
    row = structured['budget'] if tool == 'get_project_status' else structured['projects'][0]
    assert row['approved_budget'] == 19.99
    assert row['approved_budget_paise'] == 1999


@pytest.mark.parametrize(('paise', 'display'), [
    (0, '₹0'), (1, '₹0.01'), (29, '₹0.29'), (57, '₹0.57'), (99, '₹0.99'),
    (100, '₹1'), (113, '₹1.13'), (1999, '₹19.99'), (2000, '₹20'),
    (1249999, '₹12,499.99'), (100000001, '₹10,00,000.01'),
])
def test_connector_formats_whole_paise(admin, monkeypatch, paise, display):
    on(monkeypatch)
    project = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Round Trip', 'budget': f'{paise // 100}.{paise % 100:02d}',
    })
    assert project.status_code == 200, project.text
    token = key(admin).json()['token']
    result = call(admin, token, 'get_budget_summary')
    assert f'budget {display},' in result['content'][0]['text']
    assert result['structuredContent']['totals']['approved_budget_paise'] == paise


def test_connector_finance_totals_use_exact_costs_and_payments(admin, monkeypatch):
    from .test_v098_universal_accounting import FICTIONAL_BILL_DATES, finance_setup, propose, save, vendor

    on(monkeypatch)
    entity_id = finance_setup(admin)
    save(admin, propose(admin, 'finance_install_chart', {'entity_id': entity_id, 'standard': 'india_interiors'}))
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Cost Site', 'budget': '19.99'}).json()
    supplier = vendor(admin)
    options = admin.get('/api/books/bill-options').json()
    expense_id, second_expense_id = [row['id'] for row in options['accounts'][:2]]
    source = next(row for row in admin.get(f'/api/finance-ledger/paid-through/{entity_id}').json() if row['kind'] == 'cash')
    bill = save(admin, propose(admin, 'finance_direct_bill', {
        **FICTIONAL_BILL_DATES, 'entity_id': entity_id, 'supplier_id': supplier,
        'invoice_number': 'FICT-CONNECTOR-57', 'amount_paise': 57,
        'lines': [{'account_id': expense_id, 'project_id': project['id'], 'amount_paise': 57}],
    }))
    payment = save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': bill['id'], 'paid_through_id': source['id'], 'amount_paise': 29,
        'payment_reference': 'FICT-CONNECTOR-29', 'payment_date': FICTIONAL_BILL_DATES['bill_date'],
        'idempotency_key': 'fictional-paise-payment',
    }))
    token = key(admin).json()['token']
    result = call(admin, token, 'get_budget_summary')
    assert 'known costs ₹0.57, paid ₹0.29, budget left ₹19.42' in result['content'][0]['text']
    totals = result['structuredContent']['totals']
    assert totals['known_costs_paise'] == 57
    assert totals['paid_to_vendors_paise'] == 29
    assert totals['still_payable_paise'] == 28
    assert totals['remaining_budget_paise'] == 1942
    save(admin, propose(admin, 'finance_reverse_direct_bill_payment', {
        'payment_id': payment['id'], 'reason': 'Fictional incorrect paying account',
    }))
    totals = call(admin, token, 'get_budget_summary')['structuredContent']['totals']
    assert (totals['paid_to_vendors_paise'], totals['still_payable_paise']) == (0, 57)

    other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Other Cost Site'}).json()
    shared = save(admin, propose(admin, 'finance_direct_bill', {
        **FICTIONAL_BILL_DATES, 'entity_id': entity_id, 'supplier_id': supplier,
        'invoice_number': 'FICT-CONNECTOR-SHARED', 'amount_paise': 87,
        'lines': [{'account_id': expense_id, 'project_id': project['id'], 'amount_paise': 50},
                  {'account_id': second_expense_id, 'project_id': other['id'], 'amount_paise': 37}],
    }))
    save(admin, propose(admin, 'finance_direct_bill_payment', {
        'bill_id': shared['id'], 'paid_through_id': source['id'], 'amount_paise': 39,
        'payment_reference': 'FICT-CONNECTOR-SHARED-39', 'payment_date': FICTIONAL_BILL_DATES['bill_date'],
        'idempotency_key': 'fictional-shared-paise-payment',
    }))
    result = call(admin, token, 'get_budget_summary')
    totals = result['structuredContent']['totals']
    assert (totals['known_costs_paise'], totals['paid_to_vendors_paise'], totals['still_payable_paise']) == (144, 39, 105)
    shares = {row['project']: (row['paid_to_vendors_paise'], row['still_payable_paise']) for row in result['structuredContent']['projects']}
    assert shares['Fictional Cost Site'] == (22, 84) and shares['Fictional Other Cost Site'] == (17, 21)
    assert 'bills shared across projects' in result['content'][0]['text']
    assert admin.get(f'/api/finance-ledger/payables/{entity_id}').json()['outstanding_total_paise'] == 105
