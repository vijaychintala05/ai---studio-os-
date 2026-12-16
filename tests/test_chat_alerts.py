"""Generated alerts are private, derived from real fixture data, and individually configurable."""
from datetime import timedelta

from sqlalchemy import create_engine, inspect, text

from studioos import chat_alerts
from studioos.chart_of_accounts import local_today
from studioos.db import ChatAlertPreference
from studioos.migrations import LATEST_VERSION, apply_migrations
from tests.conftest import approved_form, write
from tests.test_finance_expense import expense_data
from tests.test_people_leave import team  # noqa: F401
from tests.test_v0100_one_graph import add_user, client_for
from tests.test_v098_universal_accounting import finance_setup, propose, save

URL = '/api/chat/alerts'


def alerts(client):
    response = client.get(URL)
    assert response.status_code == 200, response.text
    return {row['key']: row for row in response.json()['alerts']}


def test_overdue_alerts_use_current_project_access_and_personal_snoozes(admin, monkeypatch):
    user_id = add_user(admin, 'fictional.architect', 'architect')
    for index, title in enumerate(('Fictional visible redesign', 'Fictional private renovation')):
        project = approved_form(admin, 'post', '/api/projects', {'name': f'Fictional project {index}'}).json()['id']
        if index == 0:
            members = f'/api/projects/{project}/members'
            assert write(admin, 'put', members, {'user_ids': [user_id]}).status_code == 200
        assert approved_form(admin, 'post', '/api/tasks', {
            'project_id': project, 'title': title, 'assignee': 'fictional.architect', 'due_date': '2000-01-01',
        }).status_code == 200
    with client_for('fictional.architect') as staff:
        first = alerts(staff)
        assert 'Fictional visible redesign' in first['overdue']['text']
        assert 'private renovation' not in str(first)
        clock = chat_alerts.now()
        monkeypatch.setattr(chat_alerts, 'now', lambda: clock)
        result = write(staff, 'post', URL, {'key': 'overdue', 'action': 'snooze'})
        assert result.status_code == 200 and 'overdue' not in alerts(staff)
        assert 'morning' in alerts(staff)
        monkeypatch.setattr(chat_alerts, 'now', lambda: clock + timedelta(days=1, seconds=1))
        assert 'overdue' in alerts(staff)
        assert write(staff, 'post', URL, {'key': 'overdue', 'action': 'off'}).status_code == 200
        assert 'overdue' not in alerts(staff)
        assert write(staff, 'post', URL, {'key': 'overdue', 'action': 'on'}).status_code == 200
        assert 'overdue' in alerts(staff)
        assert write(admin, 'put', members, {'user_ids': []}).status_code == 200
        assert 'visible redesign' not in str(alerts(staff))


def test_financial_alerts_only_use_posted_expenses_and_missing_receipts(admin):
    entity = finance_setup(admin)
    project = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Demonstration Studio', 'company_id': entity, 'budget': '10.00',
    }).json()['id']
    day = local_today().isoformat()
    data = expense_data(admin, entity, date=day, project_id=project, amount_paise=1001,
                        request_key='fictional-alert-expense')
    draft = propose(admin, 'finance_expense', data)
    assert 'spend' not in alerts(admin) and 'documents' not in alerts(admin)
    save(admin, draft)
    result = alerts(admin)
    assert 'Fictional Demonstration Studio' in result['spend']['text']
    assert '1 posted expense' in result['documents']['text']
    add_user(admin, 'fictional.viewer', 'viewer')
    with client_for('fictional.viewer') as viewer:
        assert not {'spend', 'documents'} & alerts(viewer).keys()
        assert write(viewer, 'post', URL, {'key': 'spend', 'action': 'on'}).status_code == 403


def test_whatsapp_is_off_until_opt_in_and_sends_at_most_one_generic_ping(admin, monkeypatch):
    user_id = admin.get('/api/auth/me').json()['user']['id']
    monkeypatch.setattr('studioos.improve_wiring._contacts', lambda db: {user_id: {'whatsapp': '9999999999'}})
    sent = []

    def sender(phone, _destination):
        sent.append(phone)
        return True

    today = local_today()
    assert chat_alerts.deliver_whatsapp(today, sender=sender) == 0
    assert write(admin, 'post', URL, {'key': 'whatsapp', 'action': 'on'}).status_code == 200
    assert chat_alerts.deliver_whatsapp(today, sender=sender) == 1
    assert chat_alerts.deliver_whatsapp(today, sender=sender) == 0
    assert sent == ['9999999999']
    assert write(admin, 'post', URL, {'key': 'whatsapp', 'action': 'off'}).status_code == 200
    assert chat_alerts.deliver_whatsapp(today + timedelta(days=1), sender=sender) == 0


def test_alert_preferences_migrate_as_an_additive_table(tmp_path):
    old = create_engine(f'sqlite:///{tmp_path / "old-alerts.db"}')
    fresh = create_engine(f'sqlite:///{tmp_path / "fresh-alerts.db"}')
    try:
        apply_migrations(old)
        with old.begin() as connection:
            ChatAlertPreference.__table__.drop(connection)
            connection.execute(text('DELETE FROM schema_migrations WHERE version >= 77'))
        apply_migrations(old)
        apply_migrations(fresh)
        table = ChatAlertPreference.__tablename__
        assert inspect(old).get_pk_constraint(table) == inspect(fresh).get_pk_constraint(table)
        assert inspect(old).get_foreign_keys(table) == inspect(fresh).get_foreign_keys(table)
        assert [(row['name'], str(row['type']), row['nullable']) for row in inspect(old).get_columns(table)] == [
            (row['name'], str(row['type']), row['nullable']) for row in inspect(fresh).get_columns(table)]
        with old.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
    finally:
        old.dispose()
        fresh.dispose()


def test_approved_leave_overlap_is_an_opt_in_owner_preview_and_clears_after_cancellation(admin, team, monkeypatch):
    from sqlalchemy import select
    from studioos.db import SessionLocal
    from studioos.work_mgmt_models import LeaveRequest
    from tests.test_people_leave import Y, ask, decide, monday

    day = monday(Y, 5)
    monkeypatch.setattr(chat_alerts, 'local_today', lambda: day)
    monkeypatch.delenv('STUDIOOS_CHAT_LEAVE_CONFLICTS', raising=False)
    site, manager = team['site'], team['manager']
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional leave project'}).json()['id']
    assert approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional drawing deadline', 'assignee': 'site.leave',
        'due_date': day.isoformat(),
    }).status_code == 200
    request = ask(site, 'Casual', day, day, reason='Fictional private reason')
    assert request.status_code == 200
    key = 'approved_leave_conflicts'
    assert key not in alerts(admin)
    monkeypatch.setenv('STUDIOOS_CHAT_LEAVE_CONFLICTS', 'true')
    assert key not in alerts(admin)  # Pending is not approved.
    assert decide(manager, request.json()['ticket_id']).status_code == 200
    monkeypatch.setenv('STUDIOOS_CHAT_LEAVE_CONFLICTS', 'false')
    assert key not in alerts(admin)  # Even approved leave is gated.
    monkeypatch.setenv('STUDIOOS_CHAT_LEAVE_CONFLICTS', 'true')
    shown = alerts(admin)[key]
    assert shown['read_only'] and shown['view'] == 'tasks'
    assert 'Fictional drawing deadline' in shown['text'] and day.isoformat() in shown['text']
    assert 'Fictional private reason' not in shown['text']
    assert key not in alerts(site) and key not in alerts(manager)
    with SessionLocal() as db:
        leave_id = db.scalar(select(LeaveRequest.id).where(LeaveRequest.user_id == team['site_id']))
    cancel = write(site, 'post', f'/api/people/leave/{leave_id}/cancel')
    assert cancel.status_code == 200
    assert decide(admin, cancel.json()['ticket_id']).status_code == 200
    assert key not in alerts(admin)


def test_site_blocker_preview_requires_an_explicit_current_callout():
    note = (
        'The previous visit was blocked: False ceiling.\n'
        'No longer blocked: Moving furniture\n'
        'Blocked: Flooring delivery\n'
        'Blocked:  Cable   delivery\n'
        'Blocked: '
    )
    assert chat_alerts._declared_blocker_names(note) == {'flooring delivery', 'cable delivery'}
