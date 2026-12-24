"""Projects fixes, round 7: the task list, cards and timeline read in plain days and words, and a cancelled or closed
task is never shown as done or offered the status menu. Fictional data only."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
NODE = shutil.which('node')


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _node(script):
    if not NODE:
        pytest.skip('node is not installed')
    return subprocess.run([NODE, '-e', script], capture_output=True, text=True, check=True).stdout.strip()


def _fn(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


TP = _js('taskpanel.js')
BOARD = _js('taskboard.js')   # moving a task from its status menu or by dragging
DAYTEXT = _fn(_js('app.js'), 'function dayText', '\n')
STUBS = '\n'.join([
    DAYTEXT,
    "const esc = s => String(s ?? '');",
    "const localTodayIso = () => '2026-12-13';",
    "const empty = (a, b, c) => b;",
    "const pill = (t, tone) => `[${t}]`;",
    "const tpTaskBadgesHtml = () => '';",
    _fn(TP, 'const TP_KANBAN_COLUMNS', 'const tpViewPrefs'),
    _fn(TP, 'function tpNormStatus', 'function tpPriorityToneClass'),
    _fn(TP, 'function tpStatusWord', 'function tpTaskBadgesHtml'),
])


def _run(body, expr):
    return json.loads(_node(STUBS + '\n' + body + f'\nconsole.log(JSON.stringify({expr}));'))


def test_status_words_match_the_status_menu_and_name_cancelled_work():
    words = _run('', "['open', 'in_progress', 'blocked', 'in_review', 'done', 'cancelled', 'closed', 'odd'].map(tpStatusWord)")
    assert words == ['Not started', 'In progress', 'Blocked', 'In review', 'Done', 'Cancelled', 'Closed', 'Not started']
    assert 'statusWords(' not in _fn(TP, 'function tpStatusPillHtml', '\n}\n')
    assert (TP + BOARD).count('notify(`Task moved to ${tpStatusWord(nextStatus)}.`);') == 2
    assert 'option(k, w, d.status, tpStatusToneClass(k))' in TP      # the form's status list uses the board's words and colours


def test_timeline_uses_readable_days_and_never_ticks_a_cancelled_task():
    timeline = _fn(TP, 'function tpParseDayMs', 'function tpRenderTaskViews')
    tasks = ("[{id: 1, title: 'Fictional slab', start_date: '2026-12-01', due_date: '2026-12-10', status: 'open'},"
             " {id: 2, title: 'Fictional tiles', due_date: '2026-12-12', status: 'cancelled'},"
             " {id: 3, title: 'Fictional paint', due_date: '2026-12-11', status: 'done'}]")
    html = _run(timeline, f'tpRenderTimeline({tasks}, {{showProject: false}})')
    assert '1 Dec 2026 to 10 Dec 2026' in html and 'Today (13 Dec 2026)' in html
    assert '2026-12-' not in html.replace('data-', '')
    assert 'Due 12 Dec 2026 · Cancelled' in html and '✓ Fictional tiles' not in html and '✓ Fictional paint' in html


def test_task_list_shows_readable_days_and_no_menu_for_cancelled_work():
    views = _fn(TP, 'function tpRenderTaskViews', '\n}\n')
    assert 'esc(dayText(start))' in views and 'tpDueChip(t)' in views and 'esc(due.day)' in views   # the chip and the full date
    assert "canAct && !t.workflow_step && !['cancelled', 'closed'].includes(String(t.status || '').toLowerCase())" in views
    card = _fn(TP, 'function tpTaskCardHtml', '\n}\n')
    assert 'const moveControl = canAct && !t.workflow_step && !finishedOtherwise' in card


def test_subtasks_are_listed_by_name_not_number():
    assert '<span>#${s.id} ${esc(s.title)}' not in TP
    assert "<span>${esc(s.title)} (${esc(s.assignee || 'Unassigned')})</span>" in TP


def test_every_request_the_task_drawer_opens_is_called_a_change_request():
    for old in ('Status change request #', 'approval ticket #', 'Checklist update request #',
                'Task settings change request #', 'Stage task template request #', 'Template removal request #'):
        assert old not in TP + BOARD
    assert (TP + BOARD).count('Change request #${res.ticket_id}') + TP.count('change request #${res.ticket_id}') >= 8


def test_project_screens_name_requests_the_same_way_and_name_the_task():
    nw, mw = _js('newwork.js'), _js('mywork.js')
    assert 'restore task ${b.dataset.id}' not in nw and 'data-title="${esc(i.title)}"' in nw
    assert '(request #' not in mw and '${res.minutes} min' not in mw
    assert 'Project budget request #' not in _js('projectpanel.js') and 'Project controls update #' not in _js('projectpanel.js')
    assert 'Project contact change #' not in _js('projectpage.js')


def test_contract_value_tile_does_not_show_a_raw_status_key():
    pp = _js('projectpage.js')
    assert "replaceAll('_', ' '))})</small>" not in pp
    assert "({estimated: ' (estimate)', finalised: ' (final)'})[d.contract_status] || ''" in pp


def test_boq_progress_with_an_empty_box_is_refused_not_saved_as_zero():
    wm = _js('work_mgmt.js')
    assert "Number(input?.value || 0)" not in wm
    assert "notify('Enter the quantity done so far, 0 or more.', true)" in wm
