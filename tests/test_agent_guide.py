"""Sensy's app guide is read from the menu and follows the person's role."""
from __future__ import annotations

from studioos import agent_guide
from studioos.roles import ALL_ROLES


def _paths(role, query):
    return [s['path'] for s in agent_guide.lookup(role, query)['screens']]


def test_every_menu_screen_is_read():
    views = {s['view'] for s in agent_guide.screens()}
    assert {'tasks', 'sales', 'attendance', 'recycle', 'settings', 'books'} <= views and len(views) > 40
    assert all(s['label'] and s['section'] for s in agent_guide.screens())


def test_where_something_is():
    assert _paths('admin', 'quotes')[0] == 'Money > Sales and receipts'
    assert _paths('admin', 'recycle bin')[0].endswith('Templates and recycle bin')
    assert any('Attendance' in p for p in _paths('site_engineer', 'mark attendance check in'))


def test_a_role_is_only_told_its_own_screens():
    for role in ALL_ROLES:
        for screen in agent_guide.allowed(role):
            assert not screen['need'] or role in agent_guide.NEEDS[screen['need']]
    assert not _paths('site_engineer', 'quotes invoices')
    assert 'Books and cash' not in agent_guide.lookup('viewer', 'bank')['every_screen_this_person_has']


def test_an_unknown_thing_is_not_guessed():
    assert agent_guide.lookup('admin', 'zzz')['screens'] == []


def test_the_guide_is_sent_only_for_questions_about_the_app():
    for message in ('How do I add a quotation?', 'Where is the recycle bin?', 'attendance kaise lagaye'):
        assert agent_guide.asks_about_the_app(message)
    for message in ('Which tasks are open?', 'Add a task for the fictional gate', 'Client wants a fictional teak railing.',
                    'Can you show me the overdue tasks?'):
        assert not agent_guide.asks_about_the_app(message)
