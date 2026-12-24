"""Offline outbox: only draft-making requests are kept, the summary line, the service worker never keeps API answers, and the route serves
the worker from the root. The queue rules are run with node. Fictional."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'
OUTBOX = (STATIC / 'outbox.js').read_text(encoding='utf-8')
SW = (STATIC / 'sw.js').read_text(encoding='utf-8')
HTML = (STATIC / 'index.html').read_text(encoding='utf-8')
NODE = shutil.which('node') is not None


def node(expr):
    pure = OUTBOX.split('// ------------------------------------------------------------------ storage')[0].replace("'use strict';", '')
    out = subprocess.run(['node', '-e', pure + f'\nconsole.log(JSON.stringify({expr}));'], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.skipif(not NODE, reason='node is not installed')
@pytest.mark.parametrize('method,path,want', [
    ('POST', '/api/site-reports', True), ('POST', '/api/tasks', True), ('POST', '/api/time/propose', True), ('POST', '/api/work/propose', True),
    ('POST', '/api/rhythm/status/reply', True), ('post', '/api/tasks?x=1', True),
    ('POST', '/api/site-expenses', True),
    ('GET', '/api/tasks', False), ('PATCH', '/api/tasks/5/complete', False), ('POST', '/api/tickets/3/approve-and-save', False),
    ('POST', '/api/costs', False), ('POST', '/api/payments', False), ('POST', '/api/chat', False), ('POST', '/api/auth/login', False),
    ('POST', '/api/time/timer/stop', False), ('POST', '/api/tasks/../tickets/1/approve-and-save', False),
])
def test_only_draft_making_requests_are_kept(method, path, want):
    assert node(f'outboxQueueable({json.dumps(method)}, {json.dumps(path)})') is want


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_the_status_line_says_what_is_waiting():
    items = json.dumps([{'id': 1}, {'id': 2}, {'id': 3, 'failed': True}])
    assert node(f'outboxSummary({items}, null)') == 'Saved on phone · 2 waiting · 1 could not be sent'
    assert node('outboxSummary([], null)') == ''
    assert 'last synced' in node(f'outboxSummary({items}, 1700000000000)')


def test_money_approvals_and_sign_in_are_never_queued():
    queue_rules = OUTBOX.split('const OUTBOX_PATHS = [')[1].split('];')[0]
    for word in ('approve', 'payments', 'costs', 'login', 'commit', 'chat'):
        assert word not in queue_rules                                  # nothing that approves, pays or signs in
    assert 'err instanceof TypeError' in OUTBOX                          # only a network failure is kept, never an answer from the server
    assert 'failed: true' in OUTBOX and 'do not retry' in OUTBOX


def test_the_service_worker_keeps_no_api_answers():
    assert "url.pathname.startsWith('/api/')" in SW and 'return;' in SW
    assert "req.method !== 'GET'" in SW and 'url.origin !== self.location.origin' in SW
    assert 'caches.put' not in SW and not re.search(r"cache.*'/api", SW.replace("url.pathname.startsWith('/api/')", ''))


def test_the_worker_is_served_from_the_root_with_the_right_headers(client):
    r = client.get('/sw.js')
    assert r.status_code == 200 and r.headers['content-type'].startswith('application/javascript')
    assert r.headers['service-worker-allowed'] == '/' and r.headers['cache-control'] == 'no-cache'
    assert 'studioos-shell-' in r.text and 'frame-ancestors' in r.headers.get('content-security-policy', '')


def test_the_worker_precaches_every_versioned_shell_asset(client):
    shell = client.get('/').text
    worker = client.get('/sw.js').text
    assets = re.findall(r'"/static/[^"]+\?v=[a-f0-9]+"', shell)
    assert len(assets) > 25
    assert all(asset in worker for asset in assets)


def test_files_are_wired_and_clean():
    assert HTML.index('/static/newwork.js') < HTML.index('/static/outbox.js')
    for src in (OUTBOX, SW):
        assert not re.search(r'\sstyle\s*=', src) and 'eval(' not in src and 'importScripts' not in src
    assert "register('/sw.js')" in OUTBOX and 'indexedDB' in OUTBOX


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_variation_prices_never_enter_offline_storage():
    for kind in ('work_variation', 'work_area'):
        body = json.dumps(json.dumps({'kind': kind, 'data': {}}))
        assert node(f'outboxQueueable("POST", "/api/work/propose", {body})') == (kind == 'work_area')


# ---- Photos waiting on the phone survive a session that ends ------------------------------------------------

APP = (STATIC / 'app.js').read_text(encoding='utf-8')
PAGE = (STATIC / 'projectpage.js').read_text(encoding='utf-8')


def cut(source, start):
    """One function out of a page script, by matching its braces."""
    i = source.index(start)
    depth = 0
    for j in range(source.index('{', source.index(')', i)), len(source)):
        depth += {'{': 1, '}': -1}.get(source[j], 0)
        if source[j] == '}' and not depth:
            return source[i:j + 1]
    raise AssertionError(start)


STUBS = """
const el=()=>new Proxy(function(){},{get:(t,p)=>p==='length'?0:p===Symbol.toPrimitive?()=>'':p===Symbol.iterator?undefined:el(),set:()=>true,apply:()=>el()});
let rows=[], nextId=1, posted=[], notices=[];
const window={}, sessionStorage={removeItem(){}}, navigator={onLine:true};
const document={querySelectorAll:()=>[],querySelector:()=>el(),getElementById:()=>el(),addEventListener(){}};
const siteOffHide=()=>{}, siteOffOffer=()=>{};
const $=()=>el(), keepTyping=()=>{}, showAuthForm=()=>{}, notify=m=>notices.push(m), outboxPaint=()=>{};
let state={user:{id:7},session:1};
const outboxAll=async()=>rows.slice();
const outboxAdd=async r=>{r={...r,id:nextId++};rows.push(r);return r.id;};
const outboxPut=async r=>{rows=rows.map(x=>x.id===r.id?r:x);};
const outboxDelete=async id=>{rows=rows.filter(r=>r.id!==id);};
let outboxBusy=false, outboxSending=null, outboxListPaint=()=>{}, reply=async()=>({});
const _outboxApi=async(path,opts)=>{posted.push(path);return reply(path,opts);};
const refused=(status)=>Object.assign(new Error('Refused'),{status});
"""


def run_queue(script):
    body = '\n'.join(cut(APP, s) for s in ('function clearSessionData', 'function showLogin('))
    body += '\n' + '\n'.join(re.findall(r'^const OUTBOX_PHOTO_.*$', OUTBOX, re.M))
    body += '\n' + '\n'.join(cut(OUTBOX, s) for s in ('async function outboxFor', 'async function sendOutboxItems', 'async function clearOfflinePhotos',
                                                   'async function queueSnagPhoto', 'async function outboxUnsentPhotos'))
    code = STUBS + body + f'\n(async()=>{{{script}}})().then(r=>console.log(JSON.stringify(r)));'
    out = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


SESSION_ENDS = "reply=async()=>{showLogin('Your session ended. Sign in again.');throw new DOMException('','AbortError');};"


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_a_session_that_ends_on_reconnect_keeps_waiting_photos():
    """Offline for more than the idle limit: the first request after reconnecting ends the session. That used to delete the photos."""
    left = run_queue("""
        await queueSnagPhoto({owner:7,session:1,id:5,slot:'before'},'/api/snags/5/photos','{}');
        await outboxAdd({user:7,path:'/api/site-reports',method:'POST',body:'{}'});
        """ + SESSION_ENDS + """
        await sendOutboxItems(null); await new Promise(r=>setTimeout(r,20));
        const kept=rows.map(r=>r.path);
        state.user={id:7}; reply=async()=>({}); await sendOutboxItems(null);
        return [kept, rows.length];""")
    assert left == [['/api/snags/5/photos', '/api/site-reports'], 0]


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_another_person_on_the_same_phone_never_sees_or_sends_them():
    assert run_queue("""
        await queueSnagPhoto({owner:7,session:1,id:5,slot:'after'},'/api/snags/5/photos','{}');
        showLogin(); state.user={id:8}; await sendOutboxItems(null);
        return [(await outboxFor(8)).length, (await outboxFor(7)).length, posted.length];""") == [0, 1, 0]


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_a_photo_taken_as_the_session_ends_is_still_kept_for_that_person():
    assert run_queue("""
        const target={owner:7,session:1,id:5,slot:'before'}; showLogin();
        await queueSnagPhoto(target,'/api/snags/5/photos','{}');
        return rows.map(r=>r.user);""") == [7]


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_photos_are_kept_seven_days_and_sign_out_counts_them_first():
    assert run_queue("""
        await queueSnagPhoto({owner:7,session:1,id:5,slot:'before'},'/api/snags/5/photos','{}');
        const days=Math.round((rows[0].expires-rows[0].at)/86400000);
        const n=await outboxUnsentPhotos(7); await clearOfflinePhotos(7);
        return [days,n,rows.length];""") == [7, 1, 0]
    leave = cut(APP, 'async function signOut')
    assert leave.index('confirmSignOut(owner)') < leave.index('/api/auth/logout') < leave.index('forgetSiteWork(owner)') < leave.index('showLogin()')
    asked = cut(APP, 'async function confirmSignOut')
    assert asked.index('outboxUnsentPhotos') < asked.index('askConfirm')
    assert 'clearOfflinePhotos(owner)' in cut(APP, 'async function forgetSiteWork')
    assert 'clearOfflinePhotos' not in cut(APP, 'function clearSessionData')      # only a sign-out the person confirmed deletes photos


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_one_refused_or_limited_item_does_not_hold_up_the_rest():
    """The server takes 40 photos an hour from one person: photo 41 waits, and a report behind it still goes."""
    assert run_queue("""
        for(const slot of ['before','after'])await queueSnagPhoto({owner:7,session:1,id:5,slot},'/api/snags/5/photos','{}');
        await outboxAdd({user:7,path:'/api/site-reports',method:'POST',body:'{}'});
        reply=async p=>{if(p.includes('photos'))throw refused(429);return {};};
        await sendOutboxItems(null);
        return [posted, rows.map(r=>[r.path,!!r.failed])];""") == [
            ['/api/snags/5/photos', '/api/site-reports'],
            [['/api/snags/5/photos', False], ['/api/snags/5/photos', False]]]


def test_a_failed_photo_is_always_kept_without_ticking_a_box():
    assert 'ppOfflinePhoto' not in PAGE
    assert 'await queueSnagPhoto(target,path,body)' in PAGE


def test_signing_in_sends_what_is_waiting_whatever_screen_opens():
    """The project page replaces render(), so a person who signed back in there used to wait for the one-minute timer."""
    hook = cut(OUTBOX, 'signedIn = function')
    assert 'outboxFlush()' in hook and '_outboxSignedIn(r)' in hook
    assert 'state.mustSetup2fa' in cut(OUTBOX, 'async function sendOutboxItems')   # nothing is sent, or marked refused, before sign-in is complete


# ---- "Waiting to send": one plain state for each item --------------------------------------------------------

ESC = "const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');"


@pytest.mark.skipif(not NODE, reason='node is not installed')
@pytest.mark.parametrize('item,offline,sending,want', [
    ({'id': 1}, True, None, 'Waiting for signal'), ({'id': 1}, False, None, 'Waiting to send'),
    ({'id': 1}, False, 1, 'Sending'), ({'id': 1, 'failed': True}, True, None, 'Needs you'),
])
def test_each_waiting_item_has_one_plain_state(item, offline, sending, want):
    assert node(f'outboxState({json.dumps(item)},{json.dumps(offline)},{json.dumps(sending)})[0]') == want


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_the_list_escapes_text_and_warns_before_a_photo_is_deleted():
    now, day = 1_800_000_000_000, 86_400_000
    old = {'id': 1, 'photo': True, 'at': now - 3 * day, 'expires': now + 4 * day, 'label': 'Snag <b>', 'body': '{"base64":"QUJD"}'}
    bad = {'id': 2, 'at': now, 'label': 'Site report', 'failed': True, 'reason': 'You are <not> on this project.'}
    pure = OUTBOX.split('// ------------------------------------------------------------------ storage')[0].replace("'use strict';", '')
    out = subprocess.run(['node', '-e', ESC + pure + f'\nconsole.log(outboxRowsHtml({json.dumps([old, bad])},false,null,{now}))'],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    html = out.stdout
    assert 'Snag &lt;b>' in html and '<not>' not in html
    assert 'Kept on this phone for 4 more days' in html and 'data:image/jpeg;base64,QUJD' in html
    assert html.count('data-remove-draft') == 1                          # only a refused item can be thrown away from here


@pytest.mark.skipif(not NODE, reason='node is not installed')
def test_overlapping_outbox_paints_leave_only_current_notice():
    # Controlled asynchronous reads: exercise the real paint function, not a parallel implementation.
    code = OUTBOX.split('// ------------------------------------------------------------------ storage')[0].replace("'use strict';", '') + r'''
let chips = [], reads = [];
let state = {session:1,user:{id:7}}, navigator = {onLine:true};
const esc = String, outboxListPaint = () => {};
const outboxFor = owner => new Promise(resolve => reads.push({owner,resolve}));
const make = () => ({hidden:false, innerHTML:'', setAttribute(){},
                      remove(){chips=chips.filter(c=>c!==this);}});
const document = {
  querySelectorAll:()=>chips.slice(), getElementById:id=>id==='outboxChip'?chips[0]:null,
  createElement:make, body:{insertBefore:chip=>chips.push(chip)}
};
const take = rows => reads.shift().resolve(rows);
''' + '\nlet outboxPaintTurn = 0;\n' + cut(OUTBOX, 'async function outboxPaint()') + r'''
(async()=>{
  const row={id:1,label:'Fictional report'};
  const a=outboxPaint(), b=outboxPaint();
  take([row]); take([row]); await Promise.all([a,b]);
  const first=[chips.length,chips[0].hidden,chips[0].innerHTML.includes('1 waiting')];
  // Delayed earlier read must not restore the previous notice after replay.
  const older=outboxPaint(), newer=outboxPaint();
  reads.pop().resolve([]); await newer;
  take([row]); await older;
  const empty=[chips.length,chips[0].hidden];
  // Existing duplicate is removed, and a genuine offline queue is still visible.
  chips.push(make()); navigator.onLine=false;
  const offline=outboxPaint(); take([row]); await offline;
  const offlineResult=[chips.length,chips[0].hidden,chips[0].innerHTML.includes('Offline.'),chips[0].innerHTML.includes('Send now')];
  navigator.onLine=true;
  const refused=outboxPaint(); take([{...row,failed:true,reason:'Fictional refusal'}]); await refused;
  const refusedResult=[chips[0].hidden,chips[0].innerHTML.includes('Retry'),chips[0].innerHTML.includes('Fictional refusal')];
  const prior=outboxPaint();
  state.session++;state.user=null;await outboxPaint();
  take([row]);await prior;
  const signedOut=chips[0].hidden;
  console.log(JSON.stringify([first,empty,offlineResult,refusedResult,signedOut]));
})().catch(e=>{console.error(e);process.exit(1);});
'''
    result = subprocess.run(['node', '-e', code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [[1, False, True], [1, True], [1, False, True, False],
                                         [False, True, True], True]
