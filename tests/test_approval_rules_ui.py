"""Settings -> Approval rules (approvalrules.js), and that its fixed rows match what the server refuses."""
from tests.conftest import write
from tests.gk_harness import assert_wired, needs_node, run

SETUP = r"""
replies['/api/tickets/policy'] = {create_task: ['admin'], record_cost: ['accounts', 'admin'], finance_po: ['admin'], suggest_schema: ['admin']};
replies['/api/tickets/policy/kinds'] = [
  {type: 'create_task', label: 'Task', group: 'Tasks and plans', admin_only: false},
  {type: 'record_cost', label: 'Expense', group: 'Money and sales', admin_only: false},
  {type: 'finance_po', label: 'Purchase order', group: 'Money and sales', admin_only: true},
  {type: 'suggest_schema', label: 'Suggest schema', group: 'Other changes', admin_only: true}];
state.view = 'approvalrules';
"""


@needs_node
def test_editable_and_fixed_rows_and_saving_sends_the_whole_policy():
    got = run(['approvalrules.js'], SETUP + r"""
(async () => {
  const page = await settle(arView);
  GK_SCREENS.approvalrules.change.role({dataset: {type: 'create_task', role: 'manager'}, checked: true});
  GK_SCREENS.approvalrules.change.role({dataset: {type: 'record_cost', role: 'accounts'}, checked: false});
  await arSave();
  console.log(JSON.stringify({page, sent: calls.find(c => c[1] === 'PUT')}));
})();
""")
    page = got['page']
    # Plain names from the server, grouped; Admin-only kinds are listed but cannot be ticked.
    assert 'data-type="create_task"' in page and 'data-type="finance_po"' not in page and 'Purchase order' in page
    assert 'Tasks and plans' in page and 'Money and sales' in page and 'create_task<' not in page
    assert 'id="arFilter"' in page and 'No unsaved changes' in page
    assert got['sent'][2] == {'approvers': {'create_task': ['admin', 'manager'], 'record_cost': ['admin'],
                                            'finance_po': ['admin'], 'suggest_schema': ['admin']}}


def test_server_list_of_admin_only_kinds_matches_what_it_refuses(admin):
    # The screen no longer keeps its own copy of the rule: it shows what /api/tickets/policy/kinds says.
    policy = admin.get('/api/tickets/policy').json()
    kinds = admin.get('/api/tickets/policy/kinds').json()
    assert {k['type'] for k in kinds} == set(policy)
    assert all(k['label'] and '_' not in k['label'] for k in kinds), [k for k in kinds if '_' in k['label']]
    editable = {k['type'] for k in kinds if not k['admin_only']}
    # Every row the screen lets you edit must be accepted by the server with a second role ticked.
    body = {t: (['admin', 'manager'] if t in editable else ['admin']) for t in policy}
    assert write(admin, 'put', '/api/tickets/policy', {'approvers': body}).status_code == 200
    for locked in [t for t in policy if t not in editable][:5]:
        refused = write(admin, 'put', '/api/tickets/policy', {'approvers': {**body, locked: ['admin', 'manager']}})
        assert refused.status_code == 400


def test_only_the_admin_may_read_the_kinds(admin):
    from tests.check_screens_smoke import add_user, client_for
    add_user(admin, 'fictional.rules.manager', 'manager')
    with client_for('fictional.rules.manager') as manager:
        assert manager.get('/api/tickets/policy/kinds').status_code == 403


@needs_node
def test_only_the_admin_sees_it():
    got = run(['approvalrules.js'], r"""
state.user.role = 'manager'; state.view = 'approvalrules';
var out = '';
$ = () => ({set innerHTML(v) { out = v; }, set textContent(v) {}});
render();
console.log(JSON.stringify(out));
""")
    assert 'does not include this screen' in got


def test_wired():
    assert_wired('approvalrules.js', 'approvalrules', accounts=False)
