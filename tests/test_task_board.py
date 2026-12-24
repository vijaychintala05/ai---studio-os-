"""The task board: dragging between stages, and one set of task colours in every view (fictional data only)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
STAGES = ('open', 'in_progress', 'in_review', 'blocked', 'done')
PRIORITIES = ('critical', 'high', 'medium', 'low')
DUE = ('over', 'today', 'soon', 'later')


def _read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _part(source, start, end):
    i = source.index(start)
    return source[i:source.index(end, i)]


def _cards(expr):
    if not shutil.which('node'):
        pytest.skip('node is not installed')
    tp = _read('taskpanel.js')
    script = '\n'.join([
        "const esc = s => String(s ?? ''); const localTodayIso = () => '2026-12-13'; const dayText = d => 'day ' + d;",
        _part(tp, 'const TP_KANBAN_COLUMNS', 'const tpViewPrefs'), _part(tp, 'const TP_NON_COMPLETION', 'function tpApplyInlineFilters'),
        _part(tp, 'function tpNormStatus', 'function tpTypeToneClass'), _part(tp, 'function tpStatusWord', 'function tpRenderTaskViewBar'),
        f'console.log(JSON.stringify({expr}));'])
    run = subprocess.run(['node', '-e', script], capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_only_a_task_the_person_may_move_can_be_dragged():
    show = '{showProject: true, canAct: %s, showMove: true}'
    task = "{id: 4, title: 'Fictional tiles', status: '%s', workflow_step: %s}"
    def drags(status='open', step='null', can='true'):
        return 'data-tp-drag' in _cards(f'tpTaskCardHtml({task % (status, step)}, {show % can})')
    assert drags() and drags('done')
    assert not drags(can='false') and not drags('cancelled') and not drags('closed') and not drags(step="'site_check'")


def test_a_drop_and_the_status_menu_use_the_same_checked_move():
    board = _read('taskboard.js')
    assert board.count('/transition`') == 1 and board.count('tpMoveTask(') == 3
    assert 'data-tp-move-id' in _part(_read('taskpanel.js'), 'function tpTaskCardHtml', 'function tpRenderTaskViewBar'), \
        'the menu stays: people who cannot drag need it (WCAG 2.5.7)'
    html = _read('index.html')
    assert html.index('/static/taskpanel.js') < html.index('/static/taskboard.js')


def test_due_words_and_colours_follow_the_date():
    due = _cards("['2026-12-10','2026-12-12','2026-12-13','2026-12-14','2026-12-20','2026-12-21',''].map(d => tpDueInfo({due_date: d, status: 'open'})).map(x => [x.tone, x.text])")
    assert due == [['over', '3 days late'], ['over', '1 day late'], ['today', 'Due today'], ['soon', 'Due tomorrow'],
                   ['soon', 'Due in 7 days'], ['later', 'day 2026-12-21'], ['none', 'No due date']]
    assert _cards("tpDueInfo({due_date: '2026-12-01', status: 'done'}).tone") == 'none', 'finished work is never shown as late'
    assert 'Critical' in _cards("tpPriorityChip('Urgent')")


def _luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_task_colours_are_set_once_per_theme_and_are_readable():
    tokens = _read('tokens.css')
    for name in [f'stage-{s}' for s in STAGES] + [f'prio-{p}' for p in PRIORITIES]:
        backs, inks = re.findall(rf'--{name}-bg:(#\w{{6}});', tokens), re.findall(rf'--{name}:(#\w{{6}});', tokens)
        assert len(backs) == len(inks) == 3, f'{name}: light, dark and sunlight'
        for back, ink in zip(backs, inks):
            light, dark = sorted((_luminance(back), _luminance(ink)), reverse=True)
            assert (light + 0.05) / (dark + 0.05) >= 4.5, f'{name} text is hard to read'
    assert all(f'--due-{d}:var(--prio-' in tokens for d in DUE)


def test_every_task_view_reads_the_shared_colours():
    panel, mine, home = _read('taskpanel.css'), _read('mywork.css'), _read('home.css')
    for stage in STAGES:
        assert f'.tp-tone-{stage} {{ --tone: var(--stage-{stage}-edge)' in panel and f'.tp-tl-bar-{stage} {{' in panel
    assert all(f'--stage-{s}-edge' in mine for s in STAGES) and all(f'--prio-{p}-edge' in mine for p in PRIORITIES)
    assert 'tpDueInfo(item).tone' in _read('mywork.js')
    assert '--due-over-edge' in home and '--due-soon-edge' in home
