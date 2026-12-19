import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import {runInNewContext} from 'node:vm';

const source = readFileSync(new URL('../studioos/static/chat.js', import.meta.url), 'utf8');

function turnClient(initial = null, fetch = undefined) {
  let stored = initial;
  const storage = {
    getItem: () => stored,
    setItem: (_key, value) => { stored = value; },
    removeItem: () => { stored = null; },
  };
  const client = runInNewContext(
    source.slice(source.indexOf('function cxTurnSave('), source.indexOf('async function cxTurnReadPage(')) +
    '\n({cxTurnSave, cxTurnLoad, cxTurnReadStream, cxTurnEvent, cxNetwork})',
    {CX_TURN_KEY: 'studioos-chat-turn', sessionStorage: storage, state: {user: {username: 'fixture'}}, fetch, TextDecoder, TypeError},
  );
  return {...client, saved: () => stored && JSON.parse(stored), fetchNow: () => fetch()};
}

const envelope = {
  request_id: 'request-1', user: 'fixture', turn_id: 'turn-1',
  session_id: 'session-1', body: {message: 'Show my tasks'},
};

test('reload discards old protected results and replays from the start', () => {
  const client = turnClient(JSON.stringify({...envelope, last_seq: 7, status: 'done', reply: 'Restricted answer'}));
  const resumed = client.cxTurnLoad();
  assert.equal(resumed.last_seq, 0);
  assert.equal(resumed.status, undefined);
  assert.equal(resumed.reply, undefined);
  assert.deepEqual(client.saved(), envelope);
});

test('saving an active turn keeps the original request but omits the reply and cursor', () => {
  const client = turnClient();
  client.cxTurnSave({...envelope, last_seq: 4, reply: {reply: 'Restricted answer'}});
  assert.deepEqual(client.saved(), envelope);
});

test('a live stream permission denial stops reading instead of retrying silently', async () => {
  const frame = new TextEncoder().encode('event: error\ndata: {"code":"no_access"}\n\n');
  let closed = false;
  const client = turnClient(null, async () => ({
    ok: true, headers: new Headers({'content-type': 'text/event-stream'}),
    body: {getReader: () => ({
      read: async () => ({value: frame, done: false}),
      cancel: async () => { closed = true; },
    })},
  }));
  await assert.rejects(client.cxTurnReadStream({...envelope, last_seq: 0}), {status: 404});
  assert.equal(closed, true);
});


test('missing events cannot advance the replay cursor, duplicate events are ignored', () => {
  const client = turnClient();
  const turn = {...envelope, last_seq: 1};
  assert.throws(() => client.cxTurnEvent(turn, {seq: 3, kind: 'done'}), /missing events/);
  assert.equal(turn.last_seq, 1);
  client.cxTurnEvent(turn, {seq: 2, kind: 'text_final', payload: {reply: 'Current'}});
  client.cxTurnEvent(turn, {seq: 2, kind: 'text_final', payload: {reply: 'Duplicate'}});
  assert.equal(turn.reply, 'Current');
  assert.equal(client.cxTurnEvent(turn, {seq: 3, kind: 'done'}), true);
});

test('one redacted range can bridge a gap and invalidates previous text', () => {
  const client = turnClient();
  const turn = {...envelope, last_seq: 1, reply: 'Previous amount'};
  client.cxTurnEvent(turn, {seq: 4, kind: 'access_changed', payload: {message: 'Hidden'}});
  assert.equal(turn.last_seq, 4);
  assert.equal(turn.reply, undefined);
  client.cxTurnEvent(turn, {seq: 5, kind: 'text_final', payload: {reply: 'Restricted'}});
  assert.equal(turn.reply, undefined);
});

test('expired events recover the exact authorized answer, never a different message', async () => {
  const turn = {turn_id: 'turn-1', session_id: 'session-1', status: 'done', reply_message_id: 3};
  const target = {id: 3, speaker: 'assistant', content: 'Original answer'};
  const history = {messages: [target, {id: 5, speaker: 'assistant', content: 'Later'}], card: {id: 9}};
  const requests = [];
  const api = async url => {
    requests.push(url);
    return url.includes('/history/') ? history : turn;
  };
  const recover = runInNewContext(
    source.slice(source.indexOf('async function cxRecoverTurn('), source.indexOf('async function cxFollowTurn(')) +
    '\ncxRecoverTurn', {api, cleanStored: s => s});
  const rec = {...envelope};
  assert.equal(await recover(rec), true);
  assert.equal(rec.reply.reply, 'Original answer');
  assert.equal(rec.reply.preview, undefined);
  assert.deepEqual(requests, ['/api/ai/turns/turn-1', '/api/chat/history/session-1']);
  target.sources_hidden = true;
  await assert.rejects(recover({...envelope}), {status: 404});
  turn.session_id = 'another-thread';
  await assert.rejects(recover({...envelope}), {status: 404});
});

test('the draft picker lists only the latest open status and excludes unavailable sources', () => {
  const pending = (id, version) => ({id, status: 'pending', revision: {status: 'open', version}});
  const state = {messages: [
    {sources: ['Approved procedure'], card: {id: 7, items: [pending(1, 1), pending(2, 1)]}},
    {sourcesHidden: true, sources: ['Revoked procedure'], links: [{kind: 'source', id: 20}], card: {id: 7, items: [
      pending(1, 2), {...pending(2, 1), status: 'rejected'}, pending(3, 1),
    ]}},
    {card: {id: 8, status: 'committed', items: [pending(4, 1)]}},
    {card: {id: 9, items: [pending(5, 1)]}},
    {card: {id: 9, items: []}},
  ]};
  const {cxThreadContext, cxDraftFieldChoices} = runInNewContext(
    source.slice(source.indexOf('function cxThreadContext('), source.indexOf('function cxChooseDraft(')) +
    '\n({cxThreadContext, cxDraftFieldChoices})', {state},
  );
  const context = cxThreadContext();
  assert.deepEqual(JSON.parse(JSON.stringify(context.labels)), ['Approved procedure']);
  assert.equal(context.sources.length, 0);
  assert.deepEqual(Array.from(context.drafts, ({item}) => [item.id, item.revision.version]), [[1, 2], [3, 1]]);
  const fields = cxDraftFieldChoices({fields: [
    {key: 'amount_paise'}, {key: 'id'}, {key: 'company', locked: true},
  ]});
  assert.deepEqual(Array.from(fields, field => field.key), ['amount_paise']);
});

test('selecting a stale draft refuses the edit before showing fields', async () => {
  const entries = [5, 9].map(id => ({ticket: 7, item: {id, title: 'Fictional expense', revision: {id: 'draft-' + id, version: 1}}}));
  const requests = [];
  const panel = {children: [], append(button) { this.children.push(button); }};
  const dialog = {open: true, querySelector: () => panel};
  const document = {createElement: () => ({append() {}})};
  const pick = runInNewContext(
    source.slice(source.indexOf('function cxChooseDraft('), source.indexOf('function cxContextHtml(')) + '\ncxChooseDraft',
    {state: {session: 2, sessionId: 'thread'}, document, cxDialog: () => dialog, cxThreadContext: () => ({drafts: entries}),
      api: async url => { requests.push(url); return {version: 2, ticket_item_id: 9, can_edit: true}; }},
  );
  pick();
  assert.equal(panel.children.length, 2);
  assert.deepEqual(requests, []);
  await panel.children[1].onclick();
  assert.deepEqual(requests, ['/api/ai/drafts/draft-9']);
  assert.match(panel.textContent, /changed/);
  assert.equal(panel.innerHTML, undefined);
});

test('Stop requests cancellation once and leaves the turn eligible for recovery', async () => {
  const rec = {...envelope};
  const calls = [];
  const {cxStop} = runInNewContext(
    source.slice(source.indexOf('async function cxTurnCancel('), source.indexOf('async function cxResumeTurn(')) +
    '\n({cxStop})',
    {state: {chatTurn: rec}, api: async (url, options) => calls.push([url, options.method]), cxTurnStatusText: () => {}},
  );
  await Promise.all([cxStop(), cxStop()]);
  assert.deepEqual(calls, [['/api/ai/turns/turn-1/cancel', 'POST']]);
  assert.equal(rec.stopping, true);
  assert.equal(rec.status, undefined);
});

function voiceClient(state, overrides = {}) {
  const scope = {
    state, clearTimeout, setTimeout, AbortController, Blob, render() {}, notify() {},
    $: () => null, esc: text => String(text).replaceAll('&', '&amp;').replaceAll('<', '&lt;'),
    ...overrides,
  };
  const helpers = source.slice(source.indexOf('let voiceCapture = null'), source.indexOf('async function cxVoiceWav('));
  const capture = source.slice(source.indexOf('async function cxRecordVoice('), source.indexOf('async function toggleMic('));
  return runInNewContext(helpers + capture +
    '\n({cxVoiceContext, cxStageVoice, cxActiveVoicePreview, cxVoicePreviewHtml, cxUseVoicePreview, cxRecordVoice, cxCancelVoice})',
    scope);
}

test('the transcript remains editable without replacing typed text or submitting a message', () => {
  const state = {session: 1, sessionId: 'fictional-thread', scope: {project_id: 42}, draftText: 'Typed text'};
  const voice = voiceClient(state);
  assert.equal(voice.cxStageVoice(' </textarea><script> ', voice.cxVoiceContext()), true);
  assert.equal(state.draftText, 'Typed text');
  assert.doesNotMatch(voice.cxVoicePreviewHtml(), /<script>/);
  assert.match(voice.cxVoicePreviewHtml(), /&lt;\/textarea>/);
  voice.cxActiveVoicePreview().text = ' నమూనా project ';
  assert.equal(voice.cxUseVoicePreview(), true);
  assert.equal(state.draftText, 'Typed text నమూనా project');
  assert.equal(voice.cxActiveVoicePreview(), null);
});

test('the transcript cannot be staged or used in a different project or login', () => {
  const state = {session: 1, sessionId: 'fictional-thread', scope: {project_id: 42}};
  const voice = voiceClient(state);
  const context = voice.cxVoiceContext();
  assert.equal(voice.cxStageVoice('Fictional voice', context), true);
  state.scope.project_id = 43;
  assert.equal(voice.cxUseVoicePreview(), false);
  assert.equal(voice.cxStageVoice('Late fictional response', context), false);
  state.scope.project_id = 42;
  state.session++;
  assert.equal(voice.cxVoicePreviewHtml(), '');
});

test('cancelling while the microphone opens stops its late stream without recording', async () => {
  const state = {session: 1, sessionId: 'f', draftText: 'Existing text'};
  let grant, begin, stopped = 0, posts = 0;
  const stream = new Promise(resolve => { grant = resolve; });
  const entered = new Promise(resolve => { begin = resolve; });
  const voice = voiceClient(state, {
    askConfirm: async () => true,
    navigator: {mediaDevices: {getUserMedia: () => { begin(); return stream; }}},
    api: async () => { posts++; },
  });
  const recording = voice.cxRecordVoice();
  await entered;
  assert.equal(state.voiceStatus, 'Opening microphone…');
  voice.cxCancelVoice();
  grant({getTracks: () => [{stop: () => { stopped++; }}]});
  await recording;
  assert.equal(stopped, 1);
  assert.equal(posts, 0);
  assert.equal(state.draftText, 'Existing text');
  assert.equal(voice.cxActiveVoicePreview(), null);
});

function cutoverClient(context) {
  const helper = source.slice(source.indexOf('const CX_PAUSED_TURN'), source.indexOf('function cxNewRequestId('));
  return runInNewContext(helper + '\n({cxSendTextTurn, cxRecoverablePause})', context);
}

test('a pending V2 retry never replays through legacy chat after a rollback', async () => {
  const calls = [];
  const fixture = cutoverClient({
    cxChatV2: async () => false,
    cxTurnChat: async (...args) => calls.push(['V2', ...args]),
    cxStreamChat: async (...args) => calls.push(['legacy', ...args]),
  });
  await fixture.cxSendTextTurn(envelope.body, null, 'session', envelope.request_id);
  await fixture.cxSendTextTurn({message: 'New question'}, null, 'session');
  assert.deepEqual(calls, [
    ['V2', envelope.body, null, 'session', envelope.request_id],
    ['legacy', {message: 'New question'}, null, 'session'],
  ]);
});

test('only a confirmed disabled flag turns a 404 into a recoverable pause', async () => {
  let response = {v2: false}, checks = 0;
  const fixture = cutoverClient({api: async path => {
    assert.equal(path, '/api/ai/config');
    checks++;
    if (!response) throw new Error('Offline');
    return response;
  }});
  assert.equal(await fixture.cxRecoverablePause({status: 403}), false);
  assert.equal(checks, 0);
  assert.equal(await fixture.cxRecoverablePause({status: 404}), true);
  response = {v2: true};
  assert.equal(await fixture.cxRecoverablePause({status: 404}), false);
  response = null;
  assert.equal(await fixture.cxRecoverablePause({status: 404}), false);
});

test('a rollback during replay keeps the original turn pointer and retry envelope', async () => {
  let saved = null, cleared = 0;
  const context = {
    api: async () => ({v2: false}),
    state: {user: {username: envelope.user}},
    cxTurnSave: rec => { saved = rec; },
    cxTurnClear: () => { cleared++; },
    cxTurnStart: async () => {},
    cxFollowTurn: async () => { throw Object.assign(new Error('Not found'), {status: 404}); },
  };
  const run = runInNewContext(
    source.slice(source.indexOf('const CX_PAUSED_TURN'), source.indexOf('function cxNewRequestId(')) +
    source.slice(source.indexOf('function cxDefinite('), source.indexOf('async function cxTurnStart(')) +
    '\ncxTurnChat', context,
  );
  await assert.rejects(run(envelope.body, new AbortController(), 'session', envelope.request_id), error => {
    assert.match(error.message, /Chat history and Tickets/);
    assert.equal(error.requestId, envelope.request_id);
    assert.equal(error.requestBody.message, envelope.body.message);
    return true;
  });
  assert.equal(cleared, 0);
  assert.equal(saved.request_id, envelope.request_id);
});

test('offline sends keep the composer, attachments and retry identity without enqueueing a turn', async () => {
  const state = {draftText: 'Fictional site note', attachments: [{name: 'sample.pdf'}], messages: []};
  const notices = [];
  const start = source.indexOf('async function sendChat(');
  const stop = source.indexOf('\n}', start);
  const send = runInNewContext(source.slice(start, stop + 2) + '\nsendChat', {
    state, navigator: {onLine: false}, notify: message => notices.push(message),
  });
  const original = JSON.stringify(state);
  await send(state.draftText);
  await send(envelope.body.message, [], 0, null, envelope.request_id, envelope.body);
  assert.equal(JSON.stringify(state), original);
  assert.equal(notices.length, 2);
  assert.match(notices[0], /Nothing was sent.*Closing this tab/);
});

test('a lost attachment reply retries the original upload only in the original scope', async () => {
  const state = {user: {username: 'fixture'}, session: 2, sessionId: 'proof', scope: {project_id: 10}};
  const calls = [];
  const file = {name: 'fictional.pdf'};
  const send = runInNewContext(source.slice(source.indexOf('const cxIntakeAttempts'), source.indexOf('async function sendChat(')) +
    '\ncxSendProjectAttachment', {state, encodeFile: async f => f, cxCompressImage: async f => f,
      api: async (url, req) => {
        calls.push([url, JSON.parse(req.body)]);
        if (url === '/api/intake/upload') return {id: 31};
        if (calls.length === 2) throw new TypeError('Lost response');
        throw Object.assign(new Error('Already drafted'), {status: 409});
      }});
  await assert.rejects(send(file), /Lost response/);
  await assert.rejects(send(file), /Inbox or Tickets/);
  assert.equal(calls.length, 3);
  assert.equal(calls[1][1].intake_id, 31);
  assert.deepEqual(calls[1], calls[2]);
  state.scope.project_id = 11;
  await assert.rejects(send(file), /another conversation/);
  state.scope.project_id = 10;
  state.session++;
  await assert.rejects(send(file), /another conversation/);
  assert.equal(calls.length, 3);
});

test('a dropped connection reads as plain words, not the browser\'s "Load failed"', async () => {
  const client = turnClient(null, async () => { throw new TypeError('Load failed'); });
  await assert.rejects(client.cxNetwork(client.fetchNow()), (error) => {
    assert.ok(error instanceof TypeError);
    assert.equal(error.message, 'Could not reach StudioOS. Check your connection and tap Retry.');
    assert.equal(error.status, undefined);      // no status: Retry still treats it as "may not have arrived"
    return true;
  });
});

test('an abort is not turned into a connection message', async () => {
  const abort = new Error('aborted'); abort.name = 'AbortError';
  const client = turnClient(null, async () => { throw abort; });
  await assert.rejects(client.cxNetwork(client.fetchNow()), {name: 'AbortError'});
});
