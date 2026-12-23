"""Saves that used to crash or to accept nonsense now give a plain answer (fictional names only)."""
import base64
import datetime as dt

import pytest
from sqlalchemy.exc import DataError, IntegrityError

from studioos.save_errors import plain_answer
from .conftest import write

HUGE = 10 ** 12 * 10 ** 9


def _approve(client, ticket_id):
    r = write(client, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount'], 'note': 'Fictional test approval'})
    assert r.status_code == 200, r.text
    return r.json()


def _project(admin, name='Fictional Lotus Villa', **more):
    r = write(admin, 'post', '/api/projects', {'name': name, **more})
    assert r.status_code == 200, r.text
    _approve(admin, r.json()['ticket_id'])
    return next(p['id'] for p in admin.get('/api/projects').json() if p['name'] == name)


def test_a_record_number_that_is_too_big_is_refused_plainly(admin):
    r = write(admin, 'post', '/api/time/timer/start', {'task_id': HUGE})
    assert r.status_code == 422 and 'cannot be saved' in r.json()['detail']


def test_hidden_nul_characters_are_dropped(admin):
    pid = _project(admin)
    r = write(admin, 'post', '/api/work-mgmt/rfis', {'project_id': pid, 'rfi_no': 'R\u00001', 'title': 'Tile\u0000 size', 'response': 'a \\u0000 b'})
    assert r.status_code == 200, r.text
    assert r.json()['rfi']['rfi_no'] == 'R1' and r.json()['rfi']['title'] == 'Tile size'
    assert r.json()['rfi']['response'] == 'a \\u0000 b'      # typed out as words, so kept


def test_database_refusals_become_plain_answers():
    assert plain_answer(DataError('x', {}, Exception('integer out of range')))[0] == 422
    assert plain_answer(IntegrityError('x', {}, Exception('UNIQUE constraint failed: settings.key')))[0] == 409
    assert plain_answer(IntegrityError('x', {}, Exception('NOT NULL constraint failed: a.b'))) is None
    assert plain_answer(KeyError('x')) is None


def test_bank_dashboard_for_a_bank_that_does_not_exist(admin):
    assert admin.get('/api/books/bank-dashboard/999').status_code == 404


def test_bulk_expenses_with_a_list_as_the_project(admin):
    r = write(admin, 'post', '/api/books/expenses/bulk', {'batch_key': 'fictional-batch-1', 'expenses': [{'project_id': []}]})
    assert r.status_code == 422, r.text


def test_importing_a_table_without_choosing_a_kind_of_record(admin):
    body = base64.b64encode(b'Name,Notes\nAsha,ok\nRavi,ok\n').decode()
    item = write(admin, 'post', '/api/intake/upload', {'filename': 'rows.csv', 'base64': body}).json()
    r = write(admin, 'post', f'/api/intake/items/{item["id"]}/import', {'type_key': '', 'mapping': {}})
    assert r.status_code == 422 and 'kind of record' in r.json()['detail']


@pytest.mark.parametrize('stage', ['Enquiry', 'Design and planning', 'Execution', 'Handover and closure'])
def test_the_starter_stage_tasks_can_be_approved(admin, stage):
    pid = _project(admin, stage=stage)
    r = write(admin, 'post', f'/api/projects/{pid}/apply-stage-templates', {})
    assert r.status_code == 200, r.text
    _approve(admin, r.json()['ticket_id'])
    assert len([t for t in admin.get('/api/tasks').json() if t['project_id'] == pid]) == r.json()['count']


def test_a_site_report_needs_a_real_year(admin):
    pid = _project(admin)
    r = write(admin, 'post', '/api/site-reports', {'project_id': pid, 'note': 'Fictional note', 'date': '0001-01-01'})
    assert r.status_code == 422 and 'year' in r.json()['detail']


def test_a_project_needs_a_stage_that_exists(admin):
    r = write(admin, 'post', '/api/projects', {'name': 'Fictional Oak Villa', 'stage': 'nonsense'})
    assert r.status_code == 400 and 'Choose a project stage' in r.json()['detail']


@pytest.mark.parametrize('bad', [{'priority': 'zzz'}, {'stage': 'nonsense'}, {'task_type': 'nonsense'}, {'review_requirement': 'zzz'}])
def test_a_task_template_needs_real_choices(admin, bad):
    r = write(admin, 'post', '/api/tasks/templates', {'name': 'Fictional template', 'title': 'Fictional task', **bad})
    assert r.status_code == 400, r.text


def test_deleting_a_template_that_is_not_there(admin):
    headers = {'X-CSRF-Token': admin.cookies.get('studioos_csrf', '')}
    assert admin.delete('/api/tasks/templates/99999', headers=headers).status_code == 404
    assert admin.delete('/api/tasks/templates/-1', headers=headers).status_code == 400


@pytest.mark.parametrize('bad,word', [({'email': 'not an email'}, 'email'), ({'state_code': '88'}, 'state code')])
@pytest.mark.parametrize('kind', ['clients', 'vendors'])
def test_contacts_need_a_real_email_and_state(admin, kind, bad, word):
    r = write(admin, 'post', f'/api/books/{kind}', {'name': 'Fictional Contact', **bad})
    assert r.status_code == 422 and word in r.json()['detail']


@pytest.mark.parametrize('bad', [{'planned_qty': 1e300}, {'completed_qty': 1e300}, {'rate_paise': 10 ** 19}])
def test_boq_refuses_impossible_numbers(admin, bad):
    pid = _project(admin)
    r = write(admin, 'post', '/api/work-mgmt/boq', {'project_id': pid, 'item_code': 'B1', 'description': 'Tiles', 'planned_qty': 10, **bad})
    assert r.status_code == 422


def test_due_this_week_keeps_overdue_tasks_apart_and_bills_are_not_tasks(admin):
    from studioos.chart_of_accounts import local_today
    pid = _project(admin)
    for title, days in (('Fictional late job', -400), ('Fictional coming job', 2)):
        due = (local_today() + dt.timedelta(days=days)).isoformat()
        _approve(admin, write(admin, 'post', '/api/tasks', {'project_id': pid, 'title': title, 'due_date': due}).json()['ticket_id'])
    said = write(admin, 'post', '/api/chat', {'message': 'Which tasks are due this week?'}).json()['reply']
    assert '1 task due in the next 7 days' in said and 'Fictional coming job' in said
    assert 'Fictional late job' not in said and '1 more is already overdue' in said
    bills = write(admin, 'post', '/api/chat', {'message': 'Which bills are due this week?'}).json()['reply']
    assert 'task' not in bills and 'Fictional coming job' not in bills


def test_a_short_stage_name_is_saved_as_the_real_stage(admin):
    pid = _project(admin, 'Fictional Neem Villa', stage='design')
    assert next(p for p in admin.get('/api/projects').json() if p['id'] == pid)['stage'] == 'Design and planning'


def test_the_default_stage_must_be_a_real_open_stage(admin):
    for bad in ('nonsense', 'Closed', ''):
        assert write(admin, 'post', '/api/projects/controls', {'default_project_stage': bad}).status_code in (400, 422)
    assert write(admin, 'post', '/api/projects/controls', {'default_project_stage': 'Proposal'}).status_code == 200


def test_leave_and_milestones_need_a_sensible_year(admin):
    pid = _project(admin, 'Fictional Fig Villa')
    for url, body in (('/api/work-mgmt/leave', {'from_date': '0001-01-01', 'to_date': '2026-12-01'}),
                      ('/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Fictional start', 'start_date': '0001-01-01'})):
        r = write(admin, 'post', url, body)
        assert r.status_code == 422 and 'Check the year' in r.json()['detail'], r.text
