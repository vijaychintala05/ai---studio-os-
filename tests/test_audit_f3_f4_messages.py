"""Phone audit F3 and F4: plain messages for people who cannot approve or send yet. Fictional data."""
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_manager_is_told_who_decides_when_they_cannot_approve(admin):
    add_user(admin, 'fictional.f3.manager', 'manager')
    with client_for('fictional.f3.manager') as manager:
        created = write(manager, 'post', '/api/projects', {'name': 'Fictional F3 Atrium'})
        assert created.status_code == 200, created.text
        ticket_id = created.json()['ticket_id']
        view = manager.get(f'/api/tickets/{ticket_id}').json()
        assert view['can_approve'] is False
        assert view['reason'] == (
            'Your role cannot approve this change. The owner decides who can approve each kind of change '
            'under Approval rules.'
        )


def test_owner_is_not_told_they_cannot_approve(admin):
    created = write(admin, 'post', '/api/projects', {'name': 'Fictional F3 Owner Atrium'})
    assert created.status_code == 200, created.text
    view = admin.get(f'/api/tickets/{created.json()["ticket_id"]}').json()
    assert view['can_approve'] is True
    assert view['reason'] == ''


def test_site_engineer_is_told_the_owner_must_set_up_books(admin):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F4 Unconfigured Site'}).json()['id']
    engineer_id = add_user(admin, 'fictional.f4.engineer', 'site_engineer')
    members = write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [engineer_id]})
    assert members.is_success
    with client_for('fictional.f4.engineer') as engineer:
        response = write(engineer, 'post', '/api/site-expenses', {
            'project_id': project, 'amount': '100', 'title': 'Fictional site tea', 'ledger': False,
            'request_key': 'fictional-f4-engineer',
        })
    assert response.status_code == 400
    assert response.json()['detail'] == (
        'The owner needs to set up the company in Books before site expenses can be sent. Ask them, then try again.'
    )


def test_expense_form_explains_a_project_with_no_vendors():
    # The form text is built in the page script; this pins the wording the engineer sees (F4).
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'app.js').read_text()
    assert 'No suppliers on this project yet. For a bus fare, tea or a small shop choose "No supplier" and say who was paid. For a supplier you will use again choose "Suggest a new supplier".' in js
