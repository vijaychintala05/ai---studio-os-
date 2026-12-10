"""Tables and bar charts in chat: built on the server from a checked query result. Fictional data only."""
from __future__ import annotations

import json

import pytest

from studioos import agent_blocks, agent_tools, data_workspace
from studioos.db import SessionLocal, User
from studioos.privacy_mask import Masker
from sqlalchemy import select
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


RESULT = {'columns': ['name', 'tasks', 'hours'], 'rows': [['Fictional A', 3, 2.5], ['Fictional B', 1, 0.5]],
          'truncated': False}


def test_a_table_is_built_from_a_query_result():
    block = agent_blocks.check(agent_blocks.table(RESULT, 'Tasks by person'))
    assert block['kind'] == 'table' and block['columns'] == ['name', 'tasks', 'hours']
    assert block['rows'][0] == ['Fictional A', 3, 2.5] and block['truncated'] is False


def test_a_table_caps_rows_and_columns_and_says_so():
    wide = {'columns': [f'c{i}' for i in range(20)], 'rows': [[1] * 20 for _ in range(80)]}
    block = agent_blocks.table(wide, 'Big')
    assert len(block['columns']) == agent_blocks.MAX_COLUMNS
    assert len(block['rows']) == agent_blocks.MAX_ROWS and block['truncated'] is True


def test_text_values_are_cut_and_nulls_become_blank():
    block = agent_blocks.table({'columns': ['note'], 'rows': [['x' * 1000], [None], [True]]}, 'Notes')
    assert len(block['rows'][0][0]) == agent_blocks.MAX_TEXT
    assert block['rows'][1][0] == '' and block['rows'][2][0] == 'Yes'


def test_a_bar_chart_needs_real_columns_and_numbers():
    block = agent_blocks.bar(RESULT, 'Hours', 'name', 'hours')
    assert [b['label'] for b in block['bars']] == ['Fictional A', 'Fictional B']
    assert block['max'] == 2.5
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.bar(RESULT, 'Hours', 'name', 'missing')
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.bar(RESULT, 'Hours', 'name', 'name')          # text is not a number


def test_an_untitled_or_empty_block_is_refused():
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.table(RESULT, '   ')
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.table({'columns': [], 'rows': []}, 'Nothing')
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.bar({'columns': ['a', 'b'], 'rows': []}, 'Empty', 'a', 'b')


def test_check_refuses_a_block_with_extra_fields_or_ragged_rows():
    good = agent_blocks.table(RESULT, 'Ok')
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.check({**good, 'html': '<script>x</script>'})
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.check({**good, 'rows': [['only one']]})
    with pytest.raises(agent_blocks.BlockError):
        agent_blocks.check({'kind': 'iframe'})


def test_show_tool_needs_a_query_first_and_is_capped(world):  # noqa: F811
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        ws = data_workspace.build(db, user)
    try:
        sink = {}
        run = agent_tools.executor(ws, Masker([]), sink)
        assert 'error' in json.loads(run('show', {'kind': 'table', 'title': 'Too early'}))
        run('query', {'sql': 'SELECT id, title FROM tasks'})
        assert json.loads(run('show', {'kind': 'table', 'title': 'Tasks'})) == {'shown': True}
        assert sink['blocks'][0]['kind'] == 'table'
        for i in range(5):
            run('show', {'kind': 'table', 'title': f'More {i}'})
        assert len(sink['blocks']) == agent_tools.MAX_BLOCKS
    finally:
        ws.close()


def test_the_model_never_receives_the_block_data(world):  # noqa: F811
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'manager.dw'))
        ws = data_workspace.build(db, user)
    try:
        sink = {}
        run = agent_tools.executor(ws, Masker([]), sink)
        run('query', {'sql': 'SELECT title FROM tasks'})
        reply = run('show', {'kind': 'table', 'title': 'Tasks'})
        assert 'Fictional paint check' not in reply and 'untrusted' not in reply
    finally:
        ws.close()
