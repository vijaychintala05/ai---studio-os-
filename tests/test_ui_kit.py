"""The shared UI kit and the Approvals decision inbox (UI_IMPROVEMENT_PLAN.md): strict CSP, plain words, real values only.
Browser behaviour is in check_screens_smoke.py::test_approvals_decision_inbox_toasts_search_and_sheet."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
UIKIT = (STATIC / 'uikit.js').read_text(encoding='utf-8')
UIKIT_CSS = (STATIC / 'uikit.css').read_text(encoding='utf-8')
SENSE = (STATIC / 'sense_ux.js').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def run_node(setup, expr):
    script = (
        "const esc = s => String(s ?? '').replace(/[&<>\"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'})[c]);\n"
        "const icon = n => `<svg data-i=\"${n}\"></svg>`;\n" + setup + f"\nconsole.log(JSON.stringify({expr}));"
    )
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_kit_is_loaded_once_and_keeps_the_strict_page_rules():
    assert HTML.count('/static/uikit.js') == 1 and HTML.count('/static/uikit.css') == 1
    assert HTML.index('/static/icons.js') < HTML.index('/static/uikit.js') < HTML.index('/static/home.js')
    for source in (UIKIT, SENSE):
        assert '.style.' not in source and not re.search(r'setAttribute\(.style', source)      # movement is classes only
        assert '<style' not in source and not re.search(r'\son[a-z]+\s*=\s*["\']', source)
    assert not re.search(r'#[0-9a-fA-F]{3,8}\b', UIKIT_CSS)                                   # colours come from tokens
    assert UIKIT_CSS.count('prefers-reduced-motion') >= 4                                     # every animation can be stilled


def test_messages_follow_the_agreed_timing_and_never_lose_an_error():
    assert re.search(r'life: 4000, visible: 3, swipe: 45, flick: 0\.11, leave: 200', UIKIT)
    assert "uiToastAdd(node);return;" in (STATIC / 'app.js').read_text(encoding='utf-8')          # notify() hands every message to the stack
    assert "node.classList.contains('error')) return" in UIKIT                                 # errors stay until closed
    assert "find(t => !t.classList.contains('error'))" in UIKIT                                # the oldest good news goes first


def test_loading_lines_never_change_height_so_the_page_does_not_jump():
    # A taller loading placeholder pushed rows down and then snapped them back when the data came,
    # so a tap meant for one task missed it. The loading line may change colour or fade, never size.
    rules = re.findall(r'(\.loading[^{,]*)\{([^}]*)\}', UIKIT_CSS)
    assert rules, 'uikit.css should style the shared loading line'
    for selector, body in rules:
        assert '::after' not in selector and '::before' not in selector, selector
        for prop in ('height', 'padding', 'margin', 'display', 'font-size', 'gap'):
            assert not re.search(r'(^|;)\s*' + prop + r'\s*:', body), f'{selector} sets {prop}'


@needs_node
def test_rolling_numbers_keep_the_real_text():
    setup = UIKIT.split('const UI_NUM_LAST')[0].replace("'use strict';", '') + UIKIT[UIKIT.index('function uiSkeleton'):]
    html = run_node(setup, "uiDigits('₹12,400', 'kpi:Cash')")
    assert re.sub(r'<[^>]+>', '', html) == '₹12,400'                                         # copy, tests and screen readers read the true value
    assert html.count('class="ui-d d') == 5 and 'data-num-key="kpi:Cash"' in html
    assert re.sub(r'<[^>]+>', '', run_node(setup, "uiDigits('<b>', '')")) == '&lt;b&gt;'       # symbols are escaped
    assert 'role="status"' in run_node(setup, "uiSkeleton(2, 'Loading requests…')")
    # "0 h 00 min" once showed as "0h00min" and read one character per line: the row must be inline and keep its spaces.
    assert '.ui-d-sym{white-space:pre}' in UIKIT_CSS and '.ui-num{display:inline-block;' in UIKIT_CSS


def inbox_setup():
    start = SENSE.index('// ------------------------------------------------------------------ Approvals as a decision inbox')
    end = SENSE.index("document.addEventListener('click', e => {\n  const step")
    return (
        "const state = {user: {id: 7}};\n"
        "const plainChangeCopy = s => s; const changeRequestSummary = s => s; const time = s => 'today'; const requestTitle = t => t.headline || t.summary; const requestBy = t => (t.submitter_id === 7 ? 'You sent this' : '');\n"
        "const paiseText = p => '₹' + (p / 100).toLocaleString('en-IN');\n"
        "const homeSegs = (parts, label) => `<svg aria-label=\"${label}\"></svg>`;\n"
        + SENSE[start:end]
    )


ROWS = json.dumps([
    {'id': 1, 'summary': 'Fictional waiting', 'reason': 'Another person must approve your own entry', 'submitter_id': 7,
     'items': [{'title': 'Expense', 'status': 'pending', 'after': {'amount_paise': 120000, 'note': 'Fictional site tea'}}]},
    {'id': 2, 'summary': 'Fictional back', 'items': [{'title': 'Task change', 'status': 'returned', 'after': {}}]},
    {'id': 3, 'summary': 'Fictional ready', 'headline': 'Expense · ₹45,000 and 1 more', 'can_approve': True,
     'items': [{'title': 'Expense', 'status': 'pending', 'flags': ['unusually_high_amount'], 'after': {'amount_paise': 4500000, 'note': 'Fictional teak'}},
               {'title': 'Expense', 'status': 'pending', 'after': {}}]},
])


@needs_node
def test_requests_you_can_decide_come_first_and_each_says_why():
    setup = inbox_setup()
    assert run_node(setup, f"diOrder({ROWS}).map(t => t.id)") == [3, 2, 1]                   # ready, sent back, waiting on others
    ready = run_node(setup, f"diRow({ROWS}[2], 3)")
    assert 'Expense · ₹45,000 and 1 more' in ready and 'Fictional teak' in ready and 'Ready for you' in ready
    assert 'Check the amount' in ready and 'aria-current="true"' in ready
    waiting = run_node(setup, f"diRow({ROWS}[0], 0)")
    assert 'Another person must approve your own entry' in waiting and 'You started this' in waiting
    assert 'Sent back for a fix' in run_node(setup, f"diRow({ROWS}[1], 0)")
    head = run_node(setup, f"diHead(diOrder({ROWS}))")
    assert '1 needs your decision' in re.sub(r'<[^>]+>', '', head)
    assert '1 ready for you, 1 sent back, 1 waiting on someone else' in head
    assert 'Nothing needs your decision right now' in run_node(setup, f"diHead([{ROWS}[0]])")
    assert 'All clear' in run_node(setup, "diHead([])")


@needs_node
def test_the_inbox_only_reads_values_and_never_decides_by_itself():
    setup = inbox_setup()
    # Rows open a request with the existing action; no approve, reject or save call lives in the inbox code.
    assert 'data-action="open-ticket"' in run_node(setup, f"diRow({ROWS}[2], 0)")
    inbox = SENSE[SENSE.index('Approvals as a decision inbox'):SENSE.index('Split-Pane Approvals Inbox')]
    assert not re.search(r"method:\s*'(POST|PUT|PATCH|DELETE)'", inbox) and '/approve' not in inbox and '/commit' not in inbox
    assert run_node(setup, "diStepper([{id: 1}, {id: 2}, {id: 3}], 2)").count('data-di-step') == 2
    assert 'Request 1 of 2' in re.sub(r'<[^>]+>', '', run_node(setup, "diStepper([{id: 1}, {id: 2}], 1)"))
