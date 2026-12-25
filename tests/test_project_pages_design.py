"""The pages inside a project: the programme bar, the grouped page menu, and the budget bar. Run with node; all names are fictional."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _fn(src, name):
    start = src.index(f'function {name}(')
    return src[start:src.index('\n}\n', start) + 3]


def _node(script):
    out = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


HELPERS = "const esc = v => String(v ?? ''), ppRs = n => 'Rs' + n / 100, navCanOpen = () => true;\n"


def test_the_programme_names_every_stage_and_counts_to_the_target_date():
    script = HELPERS + _fn(_js('projectpage.js'), 'ppProgramme') + """
      const stages = ['Enquiry', 'Design', 'Handover'];
      console.log(JSON.stringify([ppProgramme({stage: 'Design', end_date: '2026-12-31'}, stages, '2026-12-24'),
        ppProgramme({stage: 'Design', end_date: '2026-12-23'}, stages, '2026-12-24'),
        ppProgramme({stage: 'Design'}, stages, '2026-12-24'), ppProgramme({stage: 'Unknown'}, stages, '2026-12-24')]));"""
    ahead, late, undated, unknown = _node(script)
    assert all(name in ahead for name in ('Enquiry', 'Design', 'Handover')) and ahead.count('aria-current="step"') == 1
    assert 'Stage 2 of 3' in ahead and '7 days to the target date' in ahead
    assert '1 day past the target date' in late and 'target date' not in undated and unknown == ''


def test_the_budget_bar_shows_spent_ordered_and_an_overspend():
    script = HELPERS + _fn(_js('projectpage.js'), 'ppBudgetBar') + """
      const bar = (b, s, c, u) => ppBudgetBar({budget_paise: b, cost_to_date_paise: s, committed_paise: c, budget_undecided: u});
      console.log(JSON.stringify([bar(10000, 2500, 5000), bar(10000, 9000, 6000), bar(null, 100, 0, true)]));"""
    inside, over, undecided = _node(script)
    assert 'Rs25 left to spend' in inside and 'width="25.00"' in inside and 'width="50.00"' in inside
    assert 'Rs50 over the budget' in over and 'b-limit' in over
    assert undecided == ''                       # no budget: no bar that could be read as one


def test_every_project_page_sits_in_one_group_and_only_its_group_is_open():
    ops = _js('project_ops.js')
    names = ops[ops.index('const operationNames'):ops.index('};', ops.index('const operationNames')) + 2]
    script = HELPERS + names + _fn(ops, 'projectWorkspace') + """
      const keys = ['overview', 'tasks', 'progress', 'rules', 'site', 'money', 'files', 'team', 'chat', ...Object.keys(operationNames)];
      const tabs = keys.map(key => ({key, label: key}));
      const d = {data: {tasks: {open: 2}, snags: {open: 1}}};
      console.log(JSON.stringify([keys, keys.map(k => projectWorkspace(d, tabs, k, ''))]));"""
    keys, pages = _node(script)
    for key, html in zip(keys, pages):
        for other in keys:
            assert html.count(f'data-tab="{other}"') == 1, other
        assert html.count('aria-selected="true"') == 1
        assert html.count('ops-group on') == (0 if key == 'overview' else 1), key
    for work in ('milestones', 'drawings', 'rfiboq'):
        assert f'data-ops-work="{work}"' in pages[0]


def test_the_stylesheet_uses_tokens_and_is_loaded():
    css = re.sub(r'/\*.*?\*/', '', _js('projectpage.css'), flags=re.S)
    assert not re.search(r'#[0-9a-fA-F]{3,8}\b(?=[;} ,)])(?![^{]*\{)', css), 'colours come from tokens.css'
    assert '/static/projectpage.css' in _js('index.html')
