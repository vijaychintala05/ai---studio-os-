"""Sensy reads a screen only as the person may, hides pay and account numbers, and saves nothing. Fictional data only."""
from __future__ import annotations

import inspect

import pytest
from fastapi.params import Depends as DependsParam, Param
from sqlalchemy import func, select

from studioos import agent_screens as screens, data_workspace as dw
from studioos.db import ApprovalTicket, Audit, SessionLocal, User
from tests.test_data_workspace import _workspace, world  # noqa: F401  (world is a fixture)
from tests.test_v0914_chart_of_accounts import books


def _user(username):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        db.expunge(user)
        return user


def _admin():
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == 'admin'))
        db.expunge(user)
        return user


def _projects(ws):
    return {r[1]: r[0] for r in ws.conn.execute('SELECT * FROM "projects"')}


@pytest.mark.parametrize('name', sorted(screens.SCREENS))
def test_every_listed_screen_exists_and_can_be_filled_in(name):
    path, _, takes, kind, words = screens.SCREENS[name]
    route, _inherited = screens._route(path)
    given = screens.id_param(takes) if takes else None
    for param_name, param in inspect.signature(route.endpoint).parameters.items():
        if isinstance(param.default, DependsParam) or param_name == given:
            continue
        optional = not param.default.is_required() if isinstance(param.default, Param) else param.default is not param.empty
        assert optional, f'{name}: nothing to give {param_name}'
    assert kind in ('', 'all', 'project', 'money', 'party') and words


def test_the_owner_can_read_every_screen(admin, world):  # noqa: F811
    project_id, _entity = books(admin)
    owner = _admin()
    for name, spec in screens.SCREENS.items():
        args = {'screen': name}
        record = spec[2] not in ('', 'entity', 'project')      # no such record here: it must still be able to run
        if spec[2] == 'project':
            args['id'] = project_id
        if record:
            args['id'] = 999999
        out = screens.read_screen(owner, args, {})
        if record:
            assert out.get('error') != 'That screen cannot be read from the chat.', name
        else:
            assert 'error' not in out, (name, out)


def test_a_screen_refuses_whoever_the_screen_refuses_and_saves_nothing(admin, world):  # noqa: F811
    project_id, _entity = books(admin)
    with SessionLocal() as db:
        before = (db.scalar(select(func.count()).select_from(ApprovalTicket)), db.scalar(select(func.count()).select_from(Audit)))
    site = _user('site.dw')
    for name in ('banks', 'bills', 'trial_balance', 'purchase_orders', 'items'):
        sink: dict = {}
        out = screens.read_screen(site, {'screen': name}, sink)
        assert 'not allowed' in out['error'], (name, out)
        assert not sink
    # A project the engineer is not on stays closed, through the screen's own check.
    ws = _workspace('site.dw')
    mine = _projects(ws)
    ws.close()
    other = screens.read_screen(site, {'screen': 'project_updates', 'id': project_id}, {})
    assert project_id not in mine.values() and 'error' in other
    sink = {}
    ok = screens.read_screen(site, {'screen': 'site', 'id': mine['Fictional Lake House']}, sink)
    assert ok['data']['project']['name'] == 'Fictional Lake House'
    assert ('project', mine['Fictional Lake House'], '') in sink['sources']
    with SessionLocal() as db:
        after = (db.scalar(select(func.count()).select_from(ApprovalTicket)), db.scalar(select(func.count()).select_from(Audit)))
    assert after == before


def test_money_screens_are_marked_so_old_answers_are_rechecked(admin, world):  # noqa: F811
    books(admin)
    sink: dict = {}
    assert 'error' not in screens.read_screen(_admin(), {'screen': 'banks'}, sink)
    assert ('finance', 0, 'banks') in sink['sources']


def test_pay_and_account_numbers_never_leave():
    cleaned = screens._clean({'name': 'Fictional Ravi', 'salary': 1, 'pay_history': [1], 'account_number': '1', 'ifsc': 'x',
                              'bank': [{'password_hash': 'x', 'masked_identifier': '**12', 'company_pan': 'x'}]})
    assert cleaned == {'name': 'Fictional Ravi', 'bank': [{}]}


def test_a_long_list_comes_a_page_at_a_time():
    left: dict = {}
    rows = [{'n': i, 'name': f'Fictional item {i}'} for i in range(50)]
    page = screens._shorten({'items': rows}, [], 2, 20, left)
    assert [r['n'] for r in page['items']] == list(range(20, 40))
    assert left == {'items': {'total': 50, 'shown': 20}}
    assert [r['n'] for r in screens._shorten(rows, ['item', '49'], 1, 20, {})] == [49]


def test_screens_are_offered_only_when_the_words_fit():
    assert screens.screen_names('Which tasks are open?') == []
    assert 'stock' in screens.screen_names('How much stock do we have?')
    assert 'site' in screens.screen_names('What did the site check say for the lake house?')
    assert screens.asks_to_find('Search for teak railing') and not screens.asks_to_find('Which tasks are open?')


def test_the_word_search_stays_inside_the_persons_copy(admin, world):  # noqa: F811
    for username, sees_hidden in (('manager.dw', True), ('site.dw', False)):
        ws = _workspace(username)
        try:
            out = screens.find_words(ws, {'words': 'hidden'}, {})
            assert ('tasks' in out['found']) is sees_hidden
            assert screens.find_words(ws, {'words': "no'such;word%"}, {})['found'] == {}
        finally:
            ws.close()


# Questions as people ask them, in English and mixed with Hindi: each must offer the screen that holds the answer.
QUESTIONS = [
    ('Who reports to the manager?', 'people'), ('Design team mein kaun hai?', 'people'),
    ('Any leave request pending?', 'leave_inbox'), ('Who is on leave this month?', 'team_leave'),
    ('Kal holiday hai kya?', 'work_calendar'), ('What was the last announcement?', 'announcements'),
    ('What is waiting for approval?', 'approvals'), ('Lake House ka latest update kya hai?', 'project_updates'),
    ('What are we waiting on the client for?', 'waiting_on_client'), ('How many workers were on site?', 'site'),
    ('Site check mein kya likha hai?', 'site'), ('Stock kitna hai?', 'stock'), ('Show the purchase orders', 'purchase_orders'),
    ('Petty cash kitna bacha?', 'petty_cash'), ('Any advance given to the carpenter?', 'supplier_advances'),
    ('What does the balance sheet say?', 'balance_sheet'), ('Which stage is the villa in?', 'stages'),
]


@pytest.mark.parametrize('question, screen', QUESTIONS)
def test_everyday_questions_offer_the_right_screen(question, screen):
    assert screen in screens.screen_names(question)


def test_a_new_screen_is_listed_as_read_or_skipped():
    from fastapi.routing import APIRoute
    from studioos.main import app
    from tests.agent_screens_skipped import SKIPPED
    routes = {path for path, route, _ in screens._routes(app.routes)
              if isinstance(route, APIRoute) and 'GET' in (route.methods or ()) and path.startswith('/api/')}
    listed = {spec[0] for spec in screens.SCREENS.values()}
    assert not listed & set(SKIPPED)
    assert sorted(routes - listed - set(SKIPPED)) == [], 'add to agent_screens.SCREENS or tests/agent_screens_skipped.py'


def test_a_screen_about_one_record_asks_which_one():
    out = screens.read_screen(_admin(), {'screen': 'contact'}, {})
    assert out['error'].startswith('Give the party id')
