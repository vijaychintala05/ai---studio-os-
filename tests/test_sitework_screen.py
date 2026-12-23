"""The Site work screen: which snags each list shows, what the phone says while something waits, what is kept on the phone and for how long,
and the page rules. The list logic runs in node. Fictional data only."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
SW = (STATIC / 'sitework.js').read_text(encoding='utf-8')
OUTBOX = (STATIC / 'outbox.js').read_text(encoding='utf-8')
OFFLINE = (STATIC / 'offline.js').read_text(encoding='utf-8')
CSS = (STATIC / 'sitework.css').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
HOUR = 3_600_000


def node(source, expr):
    out = subprocess.run(['node', '-e', source.replace("'use strict';", '') + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def pure(expr):
    return node(SW.split('// ------------------------------------------------------------------ the copy kept on this phone')[0], expr)


def outbox(expr):
    return node(OUTBOX.split('// What is on this phone, one row each')[0], expr)


SNAGS = [{'id': 1, 'owner': 7, 'status': 'Open', 'severity': 'Low', 'due_date': ''},
         {'id': 2, 'owner': 7, 'status': 'In progress', 'severity': 'High', 'due_date': '2026-01-02'},
         {'id': 3, 'owner': 9, 'status': 'Open', 'severity': 'High', 'due_date': '2026-01-01'},
         {'id': 4, 'owner': 7, 'status': 'Resolved', 'severity': 'Low', 'due_date': ''},
         {'id': 5, 'owner': 7, 'status': 'Closed', 'severity': 'Low', 'due_date': ''}]


@needs_node
@pytest.mark.parametrize('name,want', [('mine', [1, 2]), ('open', [1, 2, 3]), ('check', [4]), ('done', [5])])
def test_every_snag_is_in_the_right_list(name, want):
    assert pure(f'swFilter({json.dumps(SNAGS)},{json.dumps(name)},7).map(s=>s.id)') == want


@needs_node
def test_the_most_pressing_snag_comes_first():
    assert pure(f'swSort({json.dumps(SNAGS[:3])}).map(s=>s.id)') == [3, 2, 1]


@needs_node
def test_a_change_on_the_phone_is_shown_as_waiting_not_as_done():
    row = lambda kind, data, **k: {'path': '/api/site/save', 'body': json.dumps({'kind': kind, 'data': data}), **k}  # noqa: E731
    rows = [row('snag', {'project_id': 1, 'title': 'Gap', 'place': 'Study'}), row('snag', {'project_id': 2, 'title': 'Other site'}),
            row('snag_step', {'project_id': 1, 'record_id': 51, 'step': 'fixed'}), row('report', {'project_id': 1}),
            row('check', {'project_id': 1, 'check_id': 4}), row('check', {'project_id': 1}), {'path': '/api/tasks', 'body': '{}'}, {'path': '/api/site/save', 'body': 'broken'}]
    assert pure(f'swWaiting({json.dumps(rows)},1)') == {'snags': [{'title': 'Gap', 'place': 'Study', 'failed': False}], 'steps': {'51': 'fixed'}, 'reports': 1,
                                                        'checks': {'4': True}, 'newChecks': 1}


@needs_node
@pytest.mark.parametrize('age,want', [(0, True), (23 * HOUR, True), (24 * HOUR, False), (-HOUR, False)])
def test_the_copy_on_the_phone_opens_for_24_hours(age, want):
    assert pure(f'swUsable({{at:0,data:{{}}}},{age})') is want


@needs_node
def test_only_site_records_wait_on_the_phone_never_settings():
    kind = lambda k: json.dumps(json.dumps({'kind': k, 'data': {'title': 'Gap in the shutter'}}))  # noqa: E731
    for k, want in (('snag', True), ('snag_step', True), ('check', True), ('report', True), ('setting', False), ('checklist', False)):
        assert outbox(f"outboxQueueable('POST','/api/site/save',{kind(k)})") is want, k
    assert outbox(f"outboxLabel('/api/site/save',{kind('snag')})") == 'Snag (Gap in the shutter)'


def test_a_photo_waits_for_the_record_it_belongs_to():
    assert '[425, 429, 502, 503, 504].includes(err?.status)) continue' in OUTBOX         # 425: its snag has not arrived yet
    assert 'owner_key: target.key' in SW and 'OUTBOX_PHOTO_KEEP_MS' in SW
    fix = SW[SW.index('function swFixForm'):SW.index('function swStepForm')]
    assert fix.index('swSendPhotos') < fix.index("swSave('snag_step'")                    # the photo goes before the step that needs it


def test_signing_out_or_another_person_signing_in_clears_the_phone_copy():
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    assert 'siteStoreClear()' in app[app.index('async function forgetSiteWork'):][:200]
    assert 'siteStoreClear()' in OFFLINE


def test_the_page_rules():
    assert HTML.index('/static/outbox.js') < HTML.index('/static/sitework.js') < HTML.index('/static/offline.js') and '/static/sitework.css' in HTML
    assert not re.search(r'\sstyle\s*=|\.style\.|onclick=|blob:|innerHTML \+=', SW) and 'eval(' not in SW
    assert not re.search(r'#[0-9a-fA-F]{3,8}\b(?![^{]*\{)', re.sub(r'/\*.*?\*/', '', CSS))      # colours come from tokens.css
    for name in ('sw-tabs button', 'sw-pill', 'sw-close', 'sw-choice span'):
        rule = CSS[CSS.index(name):][:420]
        size = re.search(r'min-height:(\d+)px|height:(\d+)px', rule)
        assert int(size.group(1) or size.group(2)) >= 44, name
