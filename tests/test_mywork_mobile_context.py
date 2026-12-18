"""Regression coverage for readable mobile My Work row context."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MYWORK = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'mywork.js').read_text(encoding='utf-8')
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')

STUBS = """
const state = {view: 'mywork', user: {username: 'fictional', role: 'architect'}};
const esc = v => String(v ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;');
const pill = label => `<span>${esc(label)}</span>`;
const head = title => `<h1>${esc(title)}</h1>`;
const empty = (i, title) => `<div>${esc(title)}</div>`;
const homeDate = d => d;
let render = () => {};
const document = {addEventListener: () => {}};
const localStorage = {getItem: () => '', setItem: () => {}};
let api = async () => ({});
let SENSE_DRAWER, openSenseDrawer, closeSenseDrawer, notify;
"""


def row(item):
    script = STUBS + MYWORK.replace("'use strict';", '') + f"\nconsole.log(JSON.stringify(mwRow({json.dumps(item)})));"
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize('project_name', [
    'Lake House', 'Hill House', 'Personal', 'Fictional North-facing Studio and Workshop',
])
def test_duplicate_titles_keep_distinguishable_project_context(project_name):
    html = row({'id': 'task:7', 'title': 'Send revised drawing', 'work_type': 'task', 'status': 'open',
                'priority': 'medium', 'due_date': '2026-12-07', 'project_name': project_name,
                'can_time': True, 'can_complete': True, 'source': {'entity_type': 'task', 'entity_id': 7}})
    assert 'class="mw-row-title">Send revised drawing</span>' in html
    assert f'class="mw-row-context">{project_name}</span>' in html
    assert f'class="mw-row-proj">{project_name}</span>' in html
    assert 'data-mw-open="task:7"' in html and 'mw-row-due' in html
