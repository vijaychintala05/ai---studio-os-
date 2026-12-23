"""Opening StudioOS with no signal: what is copied to the phone, for how long, and what the small screen may do. Node only. Fictional."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
OFF = (STATIC / 'offline.js').read_text(encoding='utf-8')
APP = (STATIC / 'app.js').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
HOUR = 3_600_000


def node(expr):
    pure = OFF.split('function sitePackRead()')[0].replace("'use strict';", '')
    out = subprocess.run(['node', '-e', pure + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@needs_node
def test_only_names_and_open_snags_are_copied_never_money_clients_or_other_work():
    user = {'id': 7, 'username': 'site', 'display_name': 'Fictional Site', 'role': 'site_engineer', 'email': 'x@example.com'}
    projects = [{'id': 1, 'name': 'Juniper', 'client': 'Client name', 'budget_paise': 500, 'contract_value_paise': 900}]
    items = [
        {'work_type': 'snag', 'project_id': 1, 'title': 'Door gap', 'due_date': '2026-12-20', 'status': 'open', 'impact': 'x', 'amount_paise': 5,
         'source': {'entity_id': 51}},
        {'work_type': 'snag', 'project_id': 1, 'title': 'Closed one', 'status': 'done', 'source': {'entity_id': 52}},
        {'work_type': 'money_approval', 'project_id': 1, 'title': 'Pay', 'amount_paise': 7, 'source': {'entity_id': 9}}]
    assert node(f'sitePackFrom({json.dumps(user)},{json.dumps(projects)},{json.dumps(items)},123)') == {
        'v': 1, 'at': 123, 'user': {'id': 7, 'username': 'site', 'display_name': 'Fictional Site'},
        'projects': [{'id': 1, 'name': 'Juniper'}],
        'snags': [{'id': 51, 'project_id': 1, 'title': 'Door gap', 'due': '2026-12-20'}]}


@needs_node
@pytest.mark.parametrize('age,want', [(0, True), (23 * HOUR, True), (24 * HOUR, False), (-HOUR, False)])
def test_the_copy_is_usable_for_24_hours_and_not_with_a_clock_set_back(age, want):
    pack = {'v': 1, 'at': 0, 'user': {'id': 7}, 'projects': [{'id': 1, 'name': 'Juniper'}]}
    assert node(f'sitePackUsable({json.dumps(pack)},{age})') is want


@needs_node
def test_no_projects_or_no_person_means_no_offline_screen():
    assert node('[sitePackUsable(null,1),sitePackUsable({v:1,at:0,user:{id:7},projects:[]},1),sitePackUsable({v:1,at:0,projects:[{id:1}]},1)]') == [False] * 3


def test_only_no_answer_opens_it_and_a_refusal_goes_to_sign_in():
    start = re.search(r'async function initialize\(\).*', APP).group(0)
    assert 'err instanceof TypeError&&siteOffStart()' in start
    assert 'if (!pack || state.user) return false;' in OFF


def test_it_can_only_save_reports_and_snag_photos():
    sent = set(re.findall(r"""path: '(/api/[^']+)'|`(/api/[^`]+)`""", OFF))
    assert {a or b for a, b in sent} == {'/api/site-reports', '/api/snags/${target.id}/photos'}
    assert re.findall(r"api\('(/api/[^'?]+)", OFF) == ['/api/my-work']
    assert not re.search(r'approve|payment|amount_paise|budget', OFF.split('*/', 1)[1])


def test_the_copy_is_removed_at_sign_out_and_when_someone_else_signs_in():
    out = APP[APP.index('async function signOut'):APP.index("$('logoutBtn').addEventListener")]
    assert out.index('/api/auth/logout') < out.index('forgetSiteWork(owner)')
    assert 'sitePackClear()' in APP[APP.index('async function forgetSiteWork'):APP.index('async function signOut')]
    assert 'kept.user.id !== Number(r.user?.id)' in OFF


def test_files_are_wired_and_clean():
    assert HTML.index('/static/outbox.js') < HTML.index('/static/offline.js')
    assert not re.search(r'\sstyle\s*=', OFF) and 'eval(' not in OFF and 'blob:' not in OFF
