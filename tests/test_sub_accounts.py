"""Sub-accounts show where they sit, and can be moved. Fictional data only."""
import pytest

from studioos import chart_of_accounts as C
from tests.test_sense_gaps_ui import needs_node, run

ROWS = {1: {'id': 1, 'name': 'Expenses', 'parent': None, 'is_group': True},
        2: {'id': 2, 'name': 'Fictional materials', 'parent': 1, 'is_group': False},
        3: {'id': 3, 'name': 'Fictional tiles', 'parent': 2, 'is_group': False}}

FLAT = """[{id: 3, name: 'Fictional tiles', parent: 2, is_group: false, nature: 'expense', active: true},
 {id: 1, name: 'Fictional costs', parent: null, is_group: true, nature: 'expense', active: true},
 {id: 2, name: 'Fictional materials', parent: 1, is_group: false, nature: 'expense', active: true}]"""


def test_path_name_names_the_account_a_sub_account_sits_under():
    assert C.path_name(ROWS, ROWS[3]) == 'Fictional materials › Fictional tiles'
    assert C.path_name(ROWS, ROWS[2]) == 'Fictional materials'


@needs_node
def test_account_lists_are_indented_in_tree_order():
    got = run(['chart.js'], "console.log(JSON.stringify(coaOptions(" + FLAT + ")));")
    assert [row[0] for row in got] == [1, 2, 3]
    assert got[2][1].startswith('\u00a0\u00a0\u00a0\u00a0') and got[2][1].endswith('Fictional tiles')


@needs_node
def test_an_account_can_be_moved_under_another():
    got = run(['chart.js', 'accountedit.js'], """
state.coa = {entity: {id: 2}, chart: {accounts: """ + FLAT + """}};
replies['/api/books/accounts/update'] = {ticket_id: 3};
(async () => {
  await GK_SCREENS._any.submit.account({values: {account_id: '3', parent_id: '1', description: '', is_active: '', why: 'Fictional move'}});
  console.log(JSON.stringify({page: aePanel(), sent: calls.find(c => c[1] === 'POST')[2]}));
})();
""")
    assert 'Move under' in got['page']
    assert got['sent']['parent_id'] == 1


def test_a_move_keeps_the_five_level_limit(monkeypatch):
    rows = {n: {'id': n, 'name': f'Fictional {n}', 'parent': n - 1 if 1 < n <= 5 else None,
                'is_group': False, 'nature': 'expense', 'active': True} for n in range(1, 8)}
    rows[7]['parent'] = 6   # 6 has one sub-account, so moving it brings two levels
    monkeypatch.setattr(C, 'chart_rows', lambda db, entity_id: rows)
    monkeypatch.setattr(C, '_entity', lambda db, entity_id: None)
    move = {'entity_id': 1, 'account_id': 6, 'parent_id': 5, 'why': 'Fictional move'}
    with pytest.raises(ValueError, match='5 levels deep'):
        C.validate(None, 'finance_update_account', move)
    C.validate(None, 'finance_update_account', {**move, 'parent_id': 4})
