"""Projects round 1: the daily paths on the Projects side (fictional data only).

Each test names the problem it guards. The server tests start from a fresh database; the screen tests read the page
scripts, and run them under node where a small harness is enough."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.db import SessionLocal, Task
from tests.conftest import approved_form, write

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _project(admin, name='Fictional Round One Villa', **extra):
    r = approved_form(admin, 'post', '/api/projects', {'name': name, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _propose_update(admin, data):
    return write(admin, 'post', '/api/tickets/proposals', {'kind': 'update_project', 'data': data, 'evidence': 'Fictional edit typed on the project page'})


def _save(admin, ticket_id):
    saved = write(admin, 'post', f'/api/tickets/{ticket_id}/approve-and-save', {'confirmed': ['duplicate', 'amount']})
    assert saved.status_code == 200, saved.text


# --- Project details -----------------------------------------------------------------------------------------

def test_a_project_cannot_be_renamed_to_a_blank_name(admin):
    p = _project(admin)
    r = _propose_update(admin, {'id': p['id'], 'name': '   '})
    assert r.status_code == 422
    assert 'project name' in r.json()['detail']


def test_a_renamed_project_keeps_no_stray_spaces(admin):
    p = _project(admin)
    r = _propose_update(admin, {'id': p['id'], 'name': '  Fictional Lake House  '})
    assert r.status_code == 200, r.text
    _save(admin, r.json()['ticket_id'])
    row = next(x for x in admin.get('/api/projects').json() if x['id'] == p['id'])
    assert row['name'] == 'Fictional Lake House'


def test_an_edit_cannot_put_the_end_date_before_the_start_date(admin):
    p = _project(admin, start_date='2026-12-01')
    r = _propose_update(admin, {'id': p['id'], 'end_date': '2026-11-01'})
    assert r.status_code == 422
    assert r.json()['detail'] == 'The target end date cannot be before the start date.'
    assert _propose_update(admin, {'id': p['id'], 'end_date': 'next week'}).status_code == 422
    assert _propose_update(admin, {'id': p['id'], 'end_date': '2027-01-15'}).status_code == 200


def test_project_messages_are_plain(admin):
    _project(admin, name='Fictional Twin Name')
    r = write(admin, 'post', '/api/projects', {'name': 'Fictional Twin Name'})
    assert r.status_code in (400, 422)
    assert 'already exists. Choose another name.' in r.text


def test_a_new_project_uses_the_firm_default_stage(admin):
    r = write(admin, 'post', '/api/projects/controls', {'default_project_stage': 'Proposal'})
    assert r.status_code == 200, r.text
    _save(admin, r.json()['ticket_id'])
    p = _project(admin, name='Fictional Default Stage')
    assert p['stage'] == 'Proposal'
    chosen = _project(admin, name='Fictional Chosen Stage', stage='Enquiry')
    assert chosen['stage'] == 'Enquiry'


# --- Project page tasks --------------------------------------------------------------------------------------

def test_the_project_tasks_tab_lists_every_task_and_undated_ones_last(admin):
    p = _project(admin, name='Fictional Many Tasks')
    for n in range(12):
        due = {} if n == 0 else {'due_date': f'2027-01-{n:02d}'}
        approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': f'Fictional step {n}', **due})
    body = admin.get(f"/api/projects/{p['id']}/page").json()
    items = body['data']['tasks']['all_items']
    assert len(items) == 12
    assert items[-1]['title'] == 'Fictional step 0'
    assert [i['due_date'] for i in items[:-1]] == sorted(i['due_date'] for i in items[:-1])


def test_cancelled_tasks_are_marked_closed_for_the_screens(admin):
    p = _project(admin, name='Fictional Closed Marks')
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional cancelled step'}).json()
    with SessionLocal() as db:
        db.get(Task, t['id']).status = 'cancelled'
        db.commit()
    page = admin.get(f"/api/projects/{p['id']}/page").json()
    row = next(i for i in page['data']['tasks']['all_items'] if i['id'] == t['id'])
    assert row['is_closed'] is True
    listed = next(i for i in admin.get('/api/tasks').json() if i['id'] == t['id'])
    assert listed['is_closed'] is True


# --- Task status changes -------------------------------------------------------------------------------------

def test_a_review_decision_needs_a_task_that_is_in_review(admin):
    p = _project(admin, name='Fictional Review Guard')
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional open step'}).json()
    r = write(admin, 'post', f"/api/tasks/{t['id']}/review-decision", {'decision': 'approve'})
    assert r.status_code == 400
    assert 'not waiting for review' in r.json()['detail']
    assert admin.get(f"/api/tasks/{t['id']}").json()['status'] == 'open'


def test_moving_a_started_task_back_to_open_keeps_its_progress(admin):
    p = _project(admin, name='Fictional Progress Kept')
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional half done'}).json()
    with SessionLocal() as db:
        row = db.get(Task, t['id'])
        row.status, row.progress = 'in_progress', 60
        db.commit()
    assert write(admin, 'post', f"/api/tasks/{t['id']}/transition", {'status': 'open'}).json()['applied'] is True
    assert admin.get(f"/api/tasks/{t['id']}").json()['progress'] == 60
    # A finished task that is reopened starts again from zero.
    with SessionLocal() as db:
        row = db.get(Task, t['id'])
        row.status, row.progress = 'done', 100
        db.commit()
    assert write(admin, 'post', f"/api/tasks/{t['id']}/transition", {'status': 'open'}).json()['applied'] is True
    assert admin.get(f"/api/tasks/{t['id']}").json()['progress'] == 0


# --- Screens -------------------------------------------------------------------------------------------------

def test_project_screens_show_dates_people_read():
    assert "dayText(s.due_date)" in _js('projectpage.js') or 'dayText(' in _js('projectpage.js')
    for name in ('projectpage.js', 'newwork.js', 'work_mgmt.js', 'taskpanel.js'):
        assert 'dayText(' in _js(name), name
    assert '(stage ' not in _js('newwork.js')
    assert "'Task '+" not in _js('newwork.js').replace(' ', '')


def test_a_snag_search_result_opens_the_site_tab():
    text = _js('overlays.js')
    assert "openProject(x.project_id, 'snags')" not in text
    assert "if (x.type === 'snag') openProject(x.project_id, 'site')" in text


def test_closed_tasks_are_left_out_of_open_filters_and_the_timer():
    assert 't.is_closed ??' in _js('overlays.js')
    assert 'is_closed' in _js('taskpanel.js')
    assert 'is_closed' in _js('newwork.js')


def test_the_project_page_offers_a_site_expense_with_its_payment_choices():
    text = _js('projectpage.js')
    assert 'data-pp="add-expense"' in text
    assert "modal('siteexpense', {projectId: state.pp.id})" in text
    # The form itself loads the payment choices, so this caller and every other one gets them.
    assert "if(type==='siteexpense')await loadSiteExpenseOptions(true);" in _js('app.js')


def test_a_site_report_draft_for_another_project_is_not_poured_into_this_one():
    text = _js('app.js')
    assert 'String(draft.project_id)!==String(opts.projectId)' in text


def test_the_details_form_sends_only_what_changed():
    # The Edit project panel compares with the saved project (ppFormState.original); tests/test_create_edit_panels_match.py
    # runs ppBuildProjectUpdate and checks that an unchanged panel sends only the id.
    assert 'Nothing was changed, so nothing was sent.' in _js('app.js')
    assert 'ppFormState.original' in _js('projectpanel.js')


PANEL_HARNESS = """
const document = {addEventListener() {}};
const state = {};
const esc = v => String(v ?? '');
const $ = () => null;
const notify = () => {};
""" + _js('format.js') + _js('projectpanel.js') + """
const out = {};
const base = {name: 'Fictional Garden Flat', stage: '', project_type: '', service_type: '', location: '', description: '',
  manager: '', start_date: '', end_date: '', contract_status: 'not_decided', contract_value: '', company_id: '',
  project_code: '', cost_centre: '', client_id: '__new__', client_new: '', client_phone: '', milestones: []};
ppFormState.draft = {...base};
try { ppBuildProjectPayload(); out.blank = 'no error'; } catch (e) { out.blank = e.message; }
ppFormState.draft = {...base, client_new: 'Fictional Meera', client_phone: '12345'};
try { ppBuildProjectPayload(); out.phone = 'no error'; } catch (e) { out.phone = e.message; }
ppFormState.draft = {...base, client_new: ' Fictional Meera ', client_phone: '9876500000'};
out.payload = ppBuildProjectPayload();
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_a_new_project_can_add_a_new_client_with_a_phone():
    text = _js('projectpanel.js')
    assert '<option value="__new__" selected>' in text      # a manager's new client, sent with the project
    quick = _js('quickadd.js')
    assert "client: ['name', 'phone'" in quick and 'client_details: details' in quick   # filled in on the client form itself
    result = subprocess.run(['node', '-'], input=PANEL_HARNESS, capture_output=True, text=True, encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out['blank'] == "Enter the new client's name, or choose Assign later."
    assert 'mobile number' in out['phone']
    assert out['payload']['client'] == 'Fictional Meera' and out['payload']['client_phone'] == '9876500000'
    assert 'client_id' not in out['payload']


def test_a_new_project_with_a_new_client_saves_the_client(admin):
    r = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional New Client Home', 'client': 'Fictional Kiran Das',
                                                        'client_phone': '9876511111'})
    assert r.status_code == 200, r.text
    assert r.json()['client'] == 'Fictional Kiran Das'
