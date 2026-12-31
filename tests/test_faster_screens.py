"""Speed rules that must not slip back: a list asks the database once, not once per row; files that cannot change are not asked for
again; a person's own save is not read twice; and the slow lists are read only where they are shown. Fictional data only."""
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import event

from studioos.db import Project, SessionLocal, engine
from tests.conftest import write

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _questions(client, path):
    """How many questions one screen's list asks the database."""
    asked = []
    note = lambda *a: asked.append(a[2])
    event.listen(engine, 'before_cursor_execute', note)
    try:
        answer = client.get(path)
    finally:
        event.remove(engine, 'before_cursor_execute', note)
    assert answer.status_code == 200, answer.text
    return len(asked)


def _add_requests(admin, start, count):
    """Waiting requests, each about something of its own."""
    for n in range(start, start + count):
        sent = write(admin, 'post', '/api/projects', {'name': f'Fictional Flat {n}', 'client': '', 'budget': '100000', 'stage': 'Enquiry'})
        assert sent.status_code == 200, sent.text


@pytest.mark.parametrize('path', ['/api/my-work', '/api/my-work/brief', '/api/chat/alerts', '/api/tickets?limit=100&offset=0'])
def test_the_owners_lists_do_not_ask_the_database_once_per_request(admin, path):
    _add_requests(admin, 0, 3)
    _questions(admin, path)
    few = _questions(admin, path)
    _add_requests(admin, 3, 12)
    many = _questions(admin, path)
    assert many - few <= 3, f'{path}: {few} questions for 3 requests, {many} for 15'


def test_the_change_stamp_is_one_question(admin):
    signed_in = _questions(admin, '/api/form-fields')
    assert _questions(admin, '/api/changes') <= signed_in + 1


def test_page_files_are_kept_by_the_browser_only_under_their_own_fingerprint(client):
    page = client.get('/').text
    address = page.split('src="')[1].split('"')[0]
    assert '?v=' in address
    kept = client.get(address)
    assert kept.status_code == 200 and kept.headers['cache-control'] == 'public, max-age=31536000, immutable'
    assert client.get(address.split('?')[0] + '?v=another-version').headers['cache-control'] == 'no-cache'
    assert 'immutable' not in client.get(address.split('?')[0]).headers.get('cache-control', '')
    assert client.get('/').headers['cache-control'] == 'no-cache'
    assert client.get('/static/not-a-file.js?v=' + address.split('?v=')[1]).headers['cache-control'] == 'no-cache'


def test_a_save_says_which_change_it_made_and_a_read_does_not(admin):
    with SessionLocal() as db:
        project = Project(name='Fictional Stamp Flat', client='')
        db.add(project)
        db.commit()
        pid = project.id
    before = admin.get('/api/changes').json()['stamp']
    saved = write(admin, 'post', '/api/tasks', {'title': 'Fictional stamped task', 'project': 'Fictional Stamp Flat', 'project_id': pid})
    assert saved.status_code == 200, saved.text
    stamp = saved.headers['x-studioos-change']
    assert stamp != before and stamp == admin.get('/api/changes').json()['stamp']
    assert 'x-studioos-change' not in admin.get('/api/tasks').headers
    assert 'x-studioos-change' not in write(admin, 'post', '/api/tasks', {}).headers      # refused: nothing was saved
    admin.cookies.clear()
    assert 'x-studioos-change' not in admin.post('/api/tasks', json={}).headers


def _node(script):
    done = subprocess.run(['node', '-', str(STATIC)], input=script, text=True, capture_output=True, timeout=60)
    assert done.returncode == 0 and 'all checked' in done.stdout, done.stderr or 'the script stopped before its last check'


PART = r"""
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(process.argv[2], name), 'utf8');
const part = (name, from, to) => { const s = read(name), a = s.indexOf(from), b = s.indexOf(to, a); assert(a >= 0 && b > a, name); return s.slice(a, b); };
const tick = () => new Promise(r => setTimeout(r, 0));
"""


def test_a_kept_file_is_not_asked_for_again():
    _node(PART + r"""
const heard = {}, asked = [], kept = new Map([['/static/app.js?v=1', {kept: true}]]);
const cache = {match: async r => kept.get(typeof r === 'string' ? r : new URL(r.url).pathname + new URL(r.url).search), put: async () => {}};
const self = {location: {origin: 'https://studio.test'}, addEventListener: (n, f) => { heard[n] = f; }};
const caches = {open: async () => cache}, fetch = async r => { asked.push(r.url); return {ok: true, clone() { return this; }}; };
const code = read('sw.js').replace("['/']", JSON.stringify(['/', '/static/app.js?v=1', '/static/new.js?v=1']));
new Function('self', 'caches', 'fetch', code)(self, caches, fetch);
const get = async url => { let answer; heard.fetch({request: {method: 'GET', mode: 'cors', url: 'https://studio.test' + url}, respondWith: p => { answer = p; }}); return answer && await answer; };
(async () => {
  assert((await get('/static/app.js?v=1')).kept);
  await tick();
  assert.deepEqual(asked, []);
  assert((await get('/static/new.js?v=1')).ok);                 // a file that is not kept yet still comes from the server
  assert.equal(asked.length, 1);
  assert.equal(await get('/static/app.js?v=2'), undefined);      // another version is never answered from this one
  assert.equal(await get('/api/tasks'), undefined);              // nor is anything private
})().then(() => console.log('all checked')).catch(e => { console.error(e); process.exit(1); });
""")


def test_a_persons_own_save_is_not_read_twice():
    _node(PART + r"""
const code = part('freshen.js', 'const fresh = ', "document.addEventListener('visibilitychange'") ;
const state = {user: {id: 1}, session: 1, view: 'tasks', savedStamp: null};
let reads = 0, stamp = 'a';
const document = {hidden: false, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  activeElement: null, body: {classList: {contains: () => false}}};
const window = {scrollY: 0, scrollTo() {}};
const api = async () => ({stamp});
const box = new Function('state', 'document', 'window', 'api', 'reading', 'setTimeout', `
  let refresh = async () => { reading(); }, switchView = v => { state.view = v; };
  ${code}
  return {refresh: () => refresh(), check: freshCheck};`)(state, document, window, api, () => { reads++; }, () => {});
(async () => {
  await box.check();                                   // the first check only learns the stamp
  stamp = 'b'; state.savedStamp = 'b';                   // this person saves, and the screen reads its lists again
  await box.refresh();
  assert.equal(reads, 1);
  await box.check();
  assert.equal(reads, 1, 'the same change was read twice');
  stamp = 'c';                                           // somebody else saves
  await box.check();
  assert.equal(reads, 2, 'another person\'s change was missed');
  stamp = 'e'; state.savedStamp = 'd';                   // somebody else saved just after this person did
  await box.refresh();
  await box.check();
  assert.equal(reads, 4, 'a change made during the save was missed');
  state.view = 'project'; stamp = 'f'; state.savedStamp = 'f';   // a project page holds more than the lists, so it is still drawn again
  await box.refresh();
  await box.check();
  assert.equal(reads, 6);
  stamp = 'g'; state.view = 'tasks'; state.savedStamp = 'g'; state.refreshFailed = ['tasks'];   // a reading that failed does not count
  await box.refresh();
  state.refreshFailed = [];
  await box.check();
  assert.equal(reads, 8);
})().then(() => console.log('all checked')).catch(e => { console.error(e); process.exit(1); });
""")


def test_the_slow_lists_are_read_only_where_they_are_shown():
    _node(PART + r"""
const code = part('chat.js', 'const CX_EXTRA_VIEWS', "document.addEventListener('click', e => {");
const state = {user: {role: 'admin'}, session: 1, view: 'tasks', messages: []}, asked = [];
const api = async p => { asked.push(p); return {from: p}; };
const box = new Function('state', 'api', `
  let refresh = async () => {}, switchView = v => { state.view = v; };
  const render = () => {}, restoreConversation = async () => {}, cxRestoreComposer = () => {}, cxResumeTurn = () => {};
  ${code}
  return {refresh: () => refresh(), go: v => switchView(v)};`)(state, api);
(async () => {
  await box.refresh();
  assert.deepEqual(asked, [], 'read on a screen that does not show them');
  box.go('assistant'); await tick();
  assert.deepEqual(asked.sort(), ['/api/chat/alerts', '/api/my-work/brief', '/api/record-types', '/api/waiting']);
  assert.equal(state.chatAlerts.from, '/api/chat/alerts');
  box.go('tasks'); box.go('assistant'); await tick();
  assert.equal(asked.length, 4, 'nothing was saved, so nothing is read again');
  await box.refresh();
  assert.equal(asked.length, 8);
  box.go('tasks'); await box.refresh(); box.go('newtypes'); await tick();
  assert.equal(asked.length, 12, 'a save on another screen makes them out of date');
})().then(() => console.log('all checked')).catch(e => { console.error(e); process.exit(1); });
""")


def test_the_parts_of_a_project_page_are_asked_for_together():
    _node(PART + r"""
const code = part('projectpage.js', 'async function ppLoad', "// a snag's severity as people say it");
const run = async (role, fail) => {
  const state = {user: {role}, session: 1, view: 'project', pp: {id: 7}}, asked = [], open = {}, said = [];
  const api = p => { asked.push(p); return new Promise((yes, no) => { open[p] = {yes, no}; }); };
  const ppLoad = new Function('state', 'api', 'roleIn', 'notify', 'ppSelect', 'render', code + '\nreturn ppLoad;')(
    state, api, (list, r) => r === 'admin', m => said.push(m), () => {}, () => {});
  const loading = ppLoad(7, true);
  const together = [...asked];
  if (fail) { open['/api/projects/7/page'].no(new Error('Project not found')); }
  else { open['/api/projects/7/page'].yes({title: 'Fictional Flat'}); }
  open['/api/projects/7/chat']?.no(new Error('no chat')); open['/api/books/projects/7/accounting']?.yes({ok: 1});
  return {state, together, out: await loading, said};
};
(async () => {
  const owner = await run('admin');
  assert.equal(owner.together.length, 3);
  assert.equal(owner.out, true);
  assert.deepEqual([owner.state.pp.data.title, owner.state.pp.accounting.ok, owner.state.pp.chat], ['Fictional Flat', 1, null]);
  assert.deepEqual((await run('viewer')).together, ['/api/projects/7/page'], 'a person who may not see money or the chat never asks for them');
  const gone = await run('admin', true);
  assert.equal(gone.out, false);
  assert.deepEqual(gone.said, ['Project not found']);
})().then(() => console.log('all checked')).catch(e => { console.error(e); process.exit(1); });
""")
