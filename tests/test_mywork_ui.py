"""My work screen behaviour, run with node against small stubs: rows carry their own actions, empty and error states
say what to do, and a slow older reply never overwrites a newer one. All names are fictional."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MYWORK = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'mywork.js').read_text(encoding='utf-8')
UIKIT = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'uikit.js').read_text(encoding='utf-8')
FILTER_BAR = "const icon = () => '';\n" + UIKIT[UIKIT.index('const UI_BAR_OPEN'):UIKIT.index('function uiFilterSet')]     # the real shared parts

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

TASK = {'id': 'task:7', 'title': 'Draw the stair detail', 'work_type': 'task', 'status': 'open', 'priority': 'medium',
        'due_date': '2026-12-07', 'project_name': 'Fictional Villa', 'project_id': 3, 'next_action': 'Start the drawing',
        'can_time': True, 'can_complete': True, 'pending_done': False, 'needs_review': False,
        'source': {'entity_type': 'task', 'screen': 'tasks', 'tab': '', 'entity_id': 7}}


def run_node(body):
    script = STUBS + FILTER_BAR + MYWORK.replace("'use strict';", '') + f"\n(async () => {{ console.log(JSON.stringify(await (async () => {{ {body} }})())); }})();"
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, encoding='utf-8', timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_task_row_can_be_finished_timed_and_opened_without_the_drawer():
    html = run_node(f'return mwRow({json.dumps(TASK)});')
    assert 'data-mw-timer="7"' in html and 'data-mw-done="7"' in html and 'data-mw-task="7"' in html
    assert 'data-mw-open="task:7"' in html and 'Due 7 Dec' in html
    # buttons sit beside the row's main button, never inside it
    assert html.index('</button>') < html.index('data-mw-timer')


def test_the_buttons_follow_what_the_server_allows():
    done = run_node(f'return mwActions({json.dumps({**TASK, "status": "done", "can_time": False, "can_complete": False})});')
    assert 'data-mw-timer' not in done and 'data-mw-done' not in done and 'Open task' in done
    waiting = run_node(f'return mwActions({json.dumps({**TASK, "pending_done": True, "can_complete": False})});')
    assert 'data-mw-done' not in waiting and 'waiting for approval' in waiting
    review = run_node(f'return mwActions({json.dumps({**TASK, "needs_review": True})});')
    assert 'data-mw-done' not in review and 'Submit for review' in review


def test_a_change_request_opens_that_request():
    item = {'source': {'entity_type': 'ticket', 'entity_id': 12, 'screen': 'tickets'}, 'can_decide': True}
    html = run_node(f'return mwActions({json.dumps(item)});')
    assert 'data-mw-ticket="12"' in html and 'Review' in html


def test_the_top_block_shows_the_next_item_once_with_how_late_it_is():
    late = {**TASK, 'due_date': '2026-12-05', 'overdue': True}
    other = {**TASK, 'id': 'task:8', 'title': 'Order the handrail', 'source': {**TASK['source'], 'entity_id': 8}}
    html = run_node(f"""
        state.mywork.data = {{date: '2026-12-07', items: [{json.dumps(late)}, {json.dumps(other)}], counts: {{}},
                             needs_attention: [], next_item: {json.dumps(late)}, timer: null}};
        return myworkView();
    """)
    assert '2 days late' in html and html.count('Draw the stair detail') == 1 and 'Order the handrail' in html


def test_a_running_timer_leads_the_page_and_hides_other_start_buttons():
    other = {**TASK, 'id': 'task:8', 'title': 'Order the handrail', 'source': {**TASK['source'], 'entity_id': 8}}
    html = run_node(f"""
        state.mywork.data = {{date: '2026-12-07', items: [{json.dumps(other)}], counts: {{}}, needs_attention: [], next_item: {json.dumps(other)},
                             timer: {{task_id: 7, title: 'Draw the stair detail', started_at: new Date(Date.now() - 65 * 60000).toISOString(),
                                      item: {json.dumps(TASK)}}}}};
        return myworkView();
    """)
    assert 'Timer running for' in html and '1 h 5 min' in html and 'data-mw-stop' in html and 'data-mw-timer' not in html


def test_an_empty_filtered_section_offers_to_clear_the_filters():
    assert 'data-mw="clear-filters"' in run_node("return mwEmptyState('today', true);")
    assert 'data-mw="clear-filters"' not in run_node("return mwEmptyState('today', false);")


def test_a_failed_refresh_keeps_the_last_list_and_offers_a_retry():
    html = run_node(f"""
        state.mywork.data = {{items: [{json.dumps(TASK)}], counts: {{}}, needs_attention: []}};
        api = async () => {{ throw new Error('Server is busy'); }};
        await mwLoad();
        return myworkView();
    """)
    assert 'Draw the stair detail' in html and 'Try again' in html and 'Server is busy' in html


def test_a_slow_older_reply_does_not_replace_a_newer_one():
    got = run_node("""
        const waiting = [];
        api = () => new Promise(resolve => waiting.push(resolve));
        const older = mwLoad(), newer = mwLoad();
        waiting[1]({section: 'newer'});
        await newer;
        waiting[0]({section: 'older'});
        await older;
        return [state.mywork.data.section, state.mywork.loading];
    """)
    assert got == ['newer', False]

def test_first_failure_does_not_claim_there_is_no_work():
    html = run_node("""
        api = async () => { throw new Error('Server is busy'); };
        await mwLoad();
        return myworkView();
    """)
    assert 'Try again' in html and 'Server is busy' in html
    assert 'Nothing due today' not in html and 'Needs attention' not in html


def test_failed_project_switch_does_not_offer_actions_from_the_previous_project():
    html = run_node(f"""
        api = async () => ({{date: '2026-12-07', items: [{json.dumps(TASK)}],
            projects: [{{id: 3, name: 'Fictional Villa'}}, {{id: 4, name: 'Fictional Studio'}}]}});
        state.mywork.projectId = '3';
        await mwLoad();
        state.mywork.projectId = '4';
        api = async () => {{ throw new Error('Server is busy'); }};
        await mwLoad();
        return myworkView();
    """)
    assert 'Try again' in html and 'value="4" selected' in html
    assert 'Draw the stair detail' not in html and 'data-mw-timer' not in html


@pytest.mark.parametrize("completion", ["dismissed_success", "dismissed_error", "newer_detail"])
def test_work_detail_does_not_take_over_after_dismissal_or_another_selection(completion):
    result = run_node(f"""
        const drawer = {{open: false, kind: null, generation: 0}};
        SENSE_DRAWER = drawer;
        let title = '';
        const notices = [];
        openSenseDrawer = (label, sub, body, foot, kind) => {{
            drawer.generation += 1;
            drawer.open = true;
            drawer.kind = kind;
            title = label;
        }};
        closeSenseDrawer = () => {{ drawer.open = false; drawer.kind = null; }};
        notify = text => notices.push(text);
        const waiting = [];
        api = () => new Promise((resolve, reject) => waiting.push({{resolve, reject}}));
        const before = mwOpenDetail('task:7');
        closeSenseDrawer();
        if ({json.dumps(completion)} === 'newer_detail') {{
            const next = mwOpenDetail('task:8');
            waiting[1].resolve({{item: {{title: 'Fictional kitchen detail'}}}});
            await next;
        }}
        if ({json.dumps(completion)} === 'dismissed_error') {{
            waiting[0].reject(new Error('Fictional connection error'));
        }} else {{
            waiting[0].resolve({{item: {{title: 'Fictional stair detail'}}}});
        }}
        await before;
        return {{open: drawer.open, title, notices}};
    """)
    if completion == "newer_detail":
        assert result["open"] and result["title"] == "Fictional kitchen detail"
    else:
        assert not result["open"]
    assert result["notices"] == []


def test_a_row_is_one_line_with_a_status_picture_and_priority_bars():
    html = run_node(f'return mwRow({json.dumps({**TASK, "status": "in_progress", "priority": "high"})});')
    assert 'class="mw-st mw-st-prog"' in html and 'aria-label="In progress"' in html
    assert 'mw-prio' in html and 'High priority' in html
    assert 'Next:' not in html                          # the next step is in the details panel, not on every row


def test_all_open_work_is_one_grouped_list_by_default():
    plan = [{'key': 'do_first', 'title': 'Do first', 'subtitle': 'Overdue or due today.', 'items': [TASK]},
            {'key': 'later', 'title': 'Later', 'subtitle': 'Ready when you are.', 'items': []}]
    html = run_node(f"""
        state.mywork.data = {{date: '2026-12-07', items: [], plan: {json.dumps(plan)}, counts: {{}}, needs_attention: [], next_item: null, timer: null}};
        return [state.mywork.view, myworkView()];
    """)
    assert html[0] == 'plan'
    assert 'mw-group-head' in html[1] and 'Do first' in html[1] and html[1].count('mw-group-head') == 1   # the empty group is not drawn
    assert 'data-mw-view="plan"' in html[1] and 'Draw the stair detail' in html[1]
