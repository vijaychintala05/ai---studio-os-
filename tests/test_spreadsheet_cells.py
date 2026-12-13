"""Every spreadsheet StudioOS hands out uses one guard (fictional data only).

A spreadsheet runs a cell that starts with = + - @ (or a tab or return) as a formula, so typed text that starts that way
gets a leading apostrophe. A plain number such as -500 or -12.50 must stay a number, or a column of amounts can no longer
be added up. Before this, the custom report and saved view spreadsheets turned every negative number into text, and the
tasks spreadsheet built in the browser had no guard at all."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.csv_safe import spreadsheet_cell

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('value,expected', [
    ('=HYPERLINK("http://example.invalid","x")', '\'=HYPERLINK("http://example.invalid","x")'),
    ('+91 98765', "'+91 98765"), ('@SUM(A1)', "'@SUM(A1)"), ('-fix the door', "'-fix the door"),
    ('\tTabbed', "'\tTabbed"), ('\rReturn', "'\rReturn"), ('  =1+1', "'  =1+1"),
    ('-500', '-500'), ('-12.50', '-12.50'), ('1500', '1500'), (-500, -500), (12.5, 12.5),
    ('Fictional Tile House', 'Fictional Tile House'), (None, ''), ({'b': 1, 'a': '=x'}, '{"a": "=x", "b": 1}'),
])
def test_one_guard_for_every_cell(value, expected):
    assert spreadsheet_cell(value) == expected


def test_every_server_spreadsheet_uses_the_shared_guard():
    for name in ('financial_statements.py', 'graph_routes.py', 'universal_routes.py', 'work_mgmt_routes.py'):
        text = (ROOT / 'studioos' / name).read_text(encoding='utf-8')
        assert 'spreadsheet_cell' in text, name
        assert "x[:1] in ('=', '+', '-', '@')" not in text and 'def _csv_safe' not in text, name


def test_the_tasks_spreadsheet_built_in_the_browser_is_guarded():
    if shutil.which('node') is None:
        pytest.skip('node is not installed')
    app = (ROOT / 'studioos' / 'static' / 'app.js').read_text(encoding='utf-8')
    start = app.index('function exportTasksCsv(')
    body = app[start:app.index('\n', start)]
    source = """
let saved = '';
const state = {tasks: [{title: '=HYPERLINK("http://example.invalid")', project: '-5', assignee: '@ravi', priority: 'High',
  status: 'open', tags: []}, {title: 'Fit the -10 mm shims', project: 'Fictional Villa', status: 'open', tags: []}],
  ovFilter: null, user: {}};
const statusWords = s => s;
const localTodayIso = () => '2026-06-15';
class Blob { constructor(parts) { saved = parts.join(''); } }
const URL = {createObjectURL: () => 'blob:x', revokeObjectURL() {}};
const document = {createElement: () => ({click() {}, remove() {}}), body: {appendChild() {}}};
""" + body + """
exportTasksCsv();
console.log(JSON.stringify(saved));
"""
    result = subprocess.run(['node', '-'], input=source, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    csv_text = json.loads(result.stdout)
    assert '"\'=HYPERLINK(""http://example.invalid"")"' in csv_text, csv_text
    assert "'@ravi" in csv_text and ',-5,' in csv_text and 'Fit the -10 mm shims' in csv_text, csv_text
