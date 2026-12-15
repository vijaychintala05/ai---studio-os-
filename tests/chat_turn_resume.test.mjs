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
    '\n({cxTurnSave, cxTurnLoad, cxTurnReadStream, cxTurnEvent})',
    {CX_TURN_KEY: 'studioos-chat-turn', sessionStorage: storage, state: {user: {username: 'fixture'}}, fetch, TextDecoder},
  );
  return {...client, saved: () => stored && JSON.parse(stored)};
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
