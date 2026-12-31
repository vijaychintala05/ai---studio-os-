import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../studioos/static/chat.js', import.meta.url), 'utf8');
const MINUTE = 60000;

function chat(extra = {}, {drafts = [], turn = null, active = false, minutesAgo = 45} = {}) {
  const now = 1_800_000_000_000, stored = {'studioos-chat-active': String(now - minutesAgo * MINUTE), 'studioos-chat-id': 'old'};
  const heard = {}, said = [];
  const state = {user: {username: 'fixture'}, sessionId: 'old', messages: [{role: 'assistant', reply: 'Fictional answer'}],
    draftText: '', attachments: [], ...extra};
  const document = {hidden: false, addEventListener: (name, run) => { heard[name] = run; }};
  const context = {state, document, Date: {now: () => now}, cxOpeningSession: 0, render() {}, notify: text => said.push(text),
    cxForgetComposer() {}, cxClearAttachments() {}, cxIsActive: () => active, cxTurnLoad: () => turn, cxThreadContext: () => ({drafts}),
    sessionStorage: {getItem: k => stored[k] ?? null, setItem: (k, v) => { stored[k] = v; }, removeItem: k => { delete stored[k]; }}};
  runInNewContext(source.slice(source.indexOf('const CX_QUIET_MINUTES'), source.indexOf('/* Pure rule for whether to show the morning brief')), context);
  return {state, stored, said, heard, document};
}

test('coming back after a quiet half hour opens a new conversation', () => {
  const c = chat({}, {active: true});
  c.heard.visibilitychange();
  assert.equal(c.state.sessionId, '');
  assert.equal(c.state.messages.length, 0);
  assert.equal(c.stored['studioos-chat-id'], undefined);
  assert.equal(c.said.length, 1);
});

test('a short break keeps the conversation', () => {
  const c = chat({}, {active: true, minutesAgo: 29});
  c.heard.visibilitychange();
  assert.equal(c.state.sessionId, 'old');
});

test('opening Sensy from another screen follows the same rule', () => {
  const away = chat();
  away.heard.click();
  assert.equal(away.state.sessionId, '');
  const onScreen = chat({}, {active: true});
  onScreen.heard.click();
  assert.equal(onScreen.state.sessionId, 'old');
});

test('nothing unfinished is put away', () => {
  for (const c of [chat({thinking: true}), chat({draftText: 'Fictional half sentence'}), chat({attachments: [{}]}),
    chat({}, {drafts: [{ticket: 1}]}), chat({}, {turn: {request_id: 'r'}}),
    chat({messages: [{role: 'user', reply: 'Fictional', failed: true}]})]) {
    c.heard.click();
    assert.equal(c.state.sessionId, 'old');
  }
});
