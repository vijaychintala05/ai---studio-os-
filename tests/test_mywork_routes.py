"""API integration tests for /api/my-work (access, roles, two-person rule, blocking, filters, read-only).
All names, projects and figures are fictional."""
import datetime as dt

from sqlalchemy import func, select

from studioos import mywork_routes
from studioos.db import ApprovalTicket, Cost, Project, SessionLocal, Task
from studioos.work_models import TaskLink
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def _counts():
    with SessionLocal() as db:
        return {
            'projects': db.scalar(select(func.count()).select_from(Project)),
            'tasks': db.scalar(select(func.count()).select_from(Task)),
            'tickets': db.scalar(select(func.count()).select_from(ApprovalTicket)),
            'costs': db.scalar(select(func.count()).select_from(Cost)),
        }


def test_viewer_is_denied_my_work_and_brief(admin):
    add_user(admin, 'fictional.viewer.mw', 'viewer')
    with client_for('fictional.viewer.mw') as viewer:
        assert viewer.get('/api/my-work').status_code == 403
        assert viewer.get('/api/my-work/brief').status_code == 403
        assert viewer.get('/api/my-work/item/task/1').status_code == 403


def test_access_isolation_case_insensitive_assignee_and_404_detail(admin):
    arch_id = add_user(admin, 'fictional.arch.mw', 'architect')
    p_vis = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Visible Villa'}).json()['id']
    p_hid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Secret Villa'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{p_vis}/members', {'user_ids': [arch_id]}).status_code == 200

    # Assign with DIFFERENT case to verify case-insensitive matching
    t_vis = approved_form(admin, 'post', '/api/tasks', {
        'project_id': p_vis, 'title': 'Fictional visible drawing', 'assignee': 'FICTIONAL.ARCH.MW', 'due_date': '2026-01-01',
    }).json()['id']
    # Assign hidden project task to same architect by name — MUST NOT LEAK
    t_hid = approved_form(admin, 'post', '/api/tasks', {
        'project_id': p_hid, 'title': 'Fictional hidden drawing', 'assignee': 'fictional.arch.mw', 'due_date': '2026-01-01',
    }).json()['id']
    # Admin's private personal task — MUST NOT LEAK
    with SessionLocal() as db:
        priv = Task(project_id=None, title='Admin private note', assignee='admin', visibility='private', created_by_id=1)
        db.add(priv)
        db.commit()
        priv_id = priv.id

    with client_for('fictional.arch.mw') as arch:
        res = arch.get('/api/my-work?section=assigned&period=all')
        assert res.status_code == 200
        body = res.json()
        ids = {i['id'] for i in body['items']}
        assert f'task:{t_vis}' in ids
        assert f'task:{t_hid}' not in ids
        assert f'task:{priv_id}' not in ids
        assert 'Fictional Secret Villa' not in str(body)

        # Detail endpoint returns 200 for visible and 404 for hidden/private
        assert arch.get(f'/api/my-work/item/task/{t_vis}').status_code == 200
        assert arch.get(f'/api/my-work/item/task/{t_hid}').status_code == 404
        assert arch.get(f'/api/my-work/item/task/{priv_id}').status_code == 404


def test_role_and_two_person_money_rule(admin):
    from .test_finance_expense import expense_data
    from .test_v098_universal_accounting import finance_setup, propose

    arch_id = add_user(admin, 'fictional.arch.money', 'architect')
    add_user(admin, 'fictional.acc.money', 'accounts')
    company = finance_setup(admin)
    pid = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Money Villa', 'company_id': company, 'budget': '500000',
    }).json()['id']
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [arch_id]}).status_code == 200

    with client_for('fictional.acc.money') as acc:
        draft = propose(acc, 'finance_expense', expense_data(
            admin, company, project_id=pid, note='Fictional marble slab', amount_paise=25000000,
            request_key='fictional-mw-two-person',
        ))
        tid = draft['ticket_id']

        # Accountant who submitted the Books entry sees it under Waiting & blocked, NOT Approvals
        app_items = acc.get('/api/my-work?section=approvals').json()['items']
        assert f'money_ticket:{tid}' not in {i['id'] for i in app_items}
        wait_items = acc.get('/api/my-work?section=waiting_blocked').json()['items']
        mine = next(i for i in wait_items if i['id'] == f'money_ticket:{tid}')
        assert mine['can_decide'] is False
        assert mine['next_action'] == 'Needs another approver'

    # Architect never sees money approvals
    with client_for('fictional.arch.money') as arch:
        r = arch.get('/api/my-work?section=approvals').json()
        assert not any(i['work_type'] == 'money_approval' for i in r['items'])

    # Admin can decide on it under Approvals
    adm_items = admin.get('/api/my-work?section=approvals').json()['items']
    found = next(i for i in adm_items if i['id'] == f'money_ticket:{tid}')
    assert found['can_decide'] is True
    assert '₹2,50,000' in found['impact']


def test_hard_link_blocking_both_ways_and_filters_and_readonly(admin):
    u1_id = add_user(admin, 'fictional.asha', 'architect')
    u2_id = add_user(admin, 'fictional.ravi', 'site_engineer')
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Link Site'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [u1_id, u2_id]}).status_code == 200

    t_a = approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional kitchen drawings', 'assignee': 'fictional.asha', 'due_date': '2026-12-03',
    }).json()['id']
    t_b = approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional cabinet install', 'assignee': 'fictional.ravi', 'due_date': '2026-12-05',
    }).json()['id']

    with SessionLocal() as db:
        db.add(TaskLink(predecessor_id=t_a, successor_id=t_b, kind='hard', created_by='admin'))
        db.commit()

    before = _counts()
    with client_for('fictional.asha') as asha:
        data = asha.get(f'/api/my-work?section=assigned&project_id={pid}&work_type=task&view=plan&since=2020-01-01T00:00:00Z').json()
        item_a = next(i for i in data['items'] if i['id'] == f'task:{t_a}')
        assert t_b in item_a['dependency']['blocking']
        assert 'Blocking 1' in item_a['impact']
        assert data['changed_count'] >= 1
        assert 'plan' in data and any(g['key'] == 'do_first' and g['items'] for g in data['plan'])

    with client_for('fictional.ravi') as ravi:
        wait = ravi.get('/api/my-work?section=waiting_blocked').json()
        item_b = next(i for i in wait['items'] if i['id'] == f'task:{t_b}')
        assert t_a in item_b['dependency']['blocked_by']
        assert item_b['status'] == 'blocked'

    assert _counts() == before


def test_next_item_timer_and_waiting_completion(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Focus House'}).json()['id']
    first = approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional late drawing', 'assignee': 'admin', 'due_date': '2026-01-01'}).json()['id']
    second = approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional later drawing', 'assignee': 'admin', 'due_date': '2099-01-01'}).json()['id']

    data = admin.get('/api/my-work').json()
    assert data['next_item']['id'] == f'task:{first}'
    assert data['next_item']['can_complete'] is True and data['next_item']['can_time'] is True
    assert data['next_item']['pending_done'] is False
    assert data['timer'] is None

    assert write(admin, 'post', '/api/time/timer/start', {'task_id': second}).status_code == 200
    running = admin.get('/api/my-work').json()['timer']
    assert running['task_id'] == second and running['title'] == 'Fictional later drawing'
    assert running['item']['id'] == f'task:{second}' and running['started_at']

    # a completion that is waiting for approval is shown as such, and is no longer offered as the next thing to do
    assert write(admin, 'patch', f'/api/tasks/{first}/complete').status_code == 200
    data = admin.get('/api/my-work').json()
    item = next(i for i in data['items'] if i['id'] == f'task:{first}')
    assert item['pending_done'] is True and item['next_action'] == 'Waiting for approval'
    assert data['next_item']['id'].startswith('ticket:')   # the admin now has that request to decide, ahead of far-off work


def test_accounts_staff_are_not_offered_a_timer_or_completion_on_project_tasks(admin):
    acc_id = add_user(admin, 'fictional.acc.focus', 'accounts')
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Accounts House'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [acc_id]}).status_code == 200
    approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional file bills', 'assignee': 'fictional.acc.focus'})
    with client_for('fictional.acc.focus') as acc:
        item = acc.get('/api/my-work?section=assigned').json()['items'][0]
        assert item['can_time'] is False and item['can_complete'] is False


def test_change_request_names_never_show_the_raw_form_data(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Naming House'}).json()['id']
    tid = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Fictional drawing', 'assignee': 'admin'}).json()['id']
    assert write(admin, 'patch', f'/api/tasks/{tid}/complete').status_code == 200
    data = admin.get('/api/my-work?section=approvals').json()
    titles = [i['title'] for i in data['items'] if i['id'].startswith('ticket:')]
    assert titles and all('{' not in t and 'Typed form' not in t for t in titles)
    assert '{"' not in str(data['brief'])


def test_accounts_is_only_offered_money_requests_it_may_decide(admin):
    """Finding 19 (owner decision: hide what Accounts cannot review)."""
    from .test_finance_expense import expense_data
    from .test_v098_universal_accounting import finance_setup, propose

    add_user(admin, 'fictional.acc.hidden', 'accounts')
    company = finance_setup(admin)
    pid = approved_form(admin, 'post', '/api/projects', {
        'name': 'Fictional Hidden Villa', 'company_id': company, 'budget': '500000'}).json()['id']
    tid = propose(admin, 'finance_expense', expense_data(
        admin, company, project_id=pid, note='Fictional tile order', amount_paise=1200000,
        request_key='fictional-mw-hidden-1'))['ticket_id']
    with client_for('fictional.acc.hidden') as acc:
        denied = write(acc, 'post', f'/api/tickets/{tid}/approve-and-save', {})
        offered = {i['id'] for section in ('approvals', 'waiting_blocked', 'all')
                   for i in acc.get(f'/api/my-work?section={section}').json()['items']}
        if denied.status_code in (401, 403):
            assert f'money_ticket:{tid}' not in offered     # never offered what the server will refuse
        else:
            assert f'money_ticket:{tid}' in offered         # allowed, so it is offered
