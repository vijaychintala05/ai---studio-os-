"""The client's sign-in page says whose it is, asks only for an address a code can reach, and can send a new code.
Fictional data only; no real message is ever sent."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import func, select

from studioos import portal_sender as P
from studioos.client_portal_models import ClientLoginCode
from studioos.db import AccountingEntity, ApprovalTicket, ChatSession, Project, SessionLocal
from tests.test_client_portal_foundation import portal_env, portal_client, _setup, _host  # noqa: F401
from tests.test_client_portal_senders import FakeSMTP, _Hook, hook, smtp  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _company(name):
    with SessionLocal() as db:
        db.add(ChatSession(id=name, user_id=1)); db.flush()
        ticket = ApprovalTicket(session_id=name, submitter_id=1)
        db.add(ticket); db.flush()
        entity = AccountingEntity(name=name, created_ticket_id=ticket.id)
        db.add(entity); db.commit()
        return entity.id


def _ask(client, ident, h):
    return client.post('/portal-api/login/request', json={'identifier': ident}, headers=h)


def test_the_page_names_the_studio_but_never_the_project_or_a_person(admin, portal_client, smtp):
    pid, _ = _setup(admin)
    h = _host('villa-one')
    ways = portal_client.get('/portal-api/login/ways', headers=h)
    assert ways.status_code == 200 and ways.json() == {'studio': '', 'email': True, 'phone': False}
    first = _company('Fictional Studio One')
    assert portal_client.get('/portal-api/login/ways', headers=h).json()['studio'] == 'Fictional Studio One'
    _company('Fictional Studio Two')
    assert portal_client.get('/portal-api/login/ways', headers=h).json()['studio'] == ''     # two companies: it does not guess
    with SessionLocal() as db:
        db.get(Project, pid).company_id = first
        db.commit()
    r = portal_client.get('/portal-api/login/ways', headers=h)
    assert r.json()['studio'] == 'Fictional Studio One' and 'Villa' not in r.text and 'Asha' not in r.text
    assert portal_client.get('/portal-api/login/ways', headers=_host('nobody')).status_code == 404
    assert portal_client.get('/portal-api/login/ways').status_code == 404                    # not on the staff address


@pytest.mark.parametrize('names,email,phone', [('smtp', True, False), ('webhook', True, True), ('smtp,webhook', True, True), ('off', False, False)])
def test_what_a_code_can_reach_follows_the_mail_and_message_settings(monkeypatch, names, email, phone):
    monkeypatch.setenv('STUDIOOS_PORTAL_SENDER', names)
    assert P.ways() == {'email': email, 'phone': phone}


def test_a_phone_number_is_refused_when_codes_go_only_by_email_whoever_it_is(admin, portal_client, smtp):
    _setup(admin)
    h = _host('villa-one')
    known, unknown = _ask(portal_client, '9876543210', h), _ask(portal_client, '9000000000', h)
    assert known.status_code == unknown.status_code == 400
    assert known.json() == unknown.json() == {'detail': 'Codes go by email here. Type your email address.'}
    with SessionLocal() as db:
        assert db.scalar(select(func.count(ClientLoginCode.id))) == 0
    known, unknown = _ask(portal_client, 'asha@example.test', h), _ask(portal_client, 'nobody@example.test', h)
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json() and len(FakeSMTP.sent) == 1


def test_refused_addresses_still_count_towards_the_limit(admin, portal_client, smtp, monkeypatch):
    monkeypatch.setenv('STUDIOOS_PORTAL_MAX_REQUESTS_PER_IP', '2')
    _setup(admin)
    h = _host('villa-one')
    assert [_ask(portal_client, '9876543210', h).status_code for _ in range(3)] == [400, 400, 429]


def test_the_code_email_says_which_project_and_studio_it_is_from(admin, portal_client, smtp):
    _setup(admin)
    _company('Fictional Studio One')
    assert _ask(portal_client, 'asha@example.test', _host('villa-one')).status_code == 200
    msg = FakeSMTP.sent[0]
    body = msg.get_content()
    assert msg['Subject'] == 'Villa One: your sign-in code'
    assert 'It opens the client page for Villa One from Fictional Studio One.' in body
    code = body.split('code is ')[1][:6]
    assert code.isdigit() and code not in msg['Subject']
    r = portal_client.post('/portal-api/login/verify', json={'identifier': 'asha@example.test', 'code': code}, headers=_host('villa-one'))
    assert r.status_code == 200


def test_a_name_with_a_line_break_cannot_change_the_email(smtp):
    class Contact:
        id, email, phone = 7, 'asha@example.test', None
    assert P.send_code(Contact, 'email', '123456', 'Villa\r\nBcc: x@example.test', 'Studio\nOne') is True
    msg = FakeSMTP.sent[0]
    assert msg['Bcc'] is None and msg['Subject'] == 'Villa Bcc: x@example.test: your sign-in code'


def test_a_message_by_phone_carries_the_same_words(admin, portal_client, hook):
    _setup(admin)
    _ask(portal_client, '9876543210', _host('villa-one'))
    assert 'It opens the client page for Villa One.' in _Hook.seen[0][2]['text']


def test_a_new_code_stops_the_last_one(admin, portal_client, smtp):
    _setup(admin)
    h = _host('villa-one')
    codes = []
    for _ in range(2):
        _ask(portal_client, 'asha@example.test', h)
        codes.append(FakeSMTP.sent[-1].get_content().split('code is ')[1][:6])
    verify = lambda code: portal_client.post('/portal-api/login/verify', json={'identifier': 'asha@example.test', 'code': code}, headers=h).status_code
    if codes[0] != codes[1]:
        assert verify(codes[0]) == 401
    assert verify(codes[1]) == 200


PAGE = r"""
const fs = require('fs'), vm = require('vm');
const calls = [], ids = {}, timers = [];
function node(id) {
  return {id, hidden: ['login', 'main', 'code-form', 'login-studio'].includes(id), textContent: '', value: '', className: '', disabled: false, on: {}, attrs: {},
    addEventListener(k, f) { this.on[k] = f; }, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] || null; },
    removeAttribute(k) { delete this.attrs[k]; }, focus() {}, remove() { delete ids[this.id]; }, appendChild() {}, querySelector() { return this.btn = this.btn || node(id + '-submit'); },
    insertAdjacentElement(_, n) { ids[n.id] = n; }, replaceChildren() {}, querySelectorAll() { return []; }};
}
const document = {cookie: '', title: '', hidden: false, getElementById: id => /^fe-/.test(id) ? ids[id] || null : (ids[id] = ids[id] || node(id)),
  createElement: () => node(''), addEventListener() {}, querySelector: () => node('q'), querySelectorAll: () => []};
const ways = JSON.parse(process.argv[2]);
const answer = (path, body) => path === '/portal-api/login/ways' ? [200, ways]
  : path === '/portal-api/login/request' ? (ways.phone || /@/.test(body.identifier) ? [200, {message: 'Sent.'}] : [400, {detail: 'Codes go by email here. Type your email address.'}])
  : [401, {detail: 'Sign in to continue'}];
const fetch = async (path, o) => { const body = o && o.body ? JSON.parse(o.body) : {}; calls.push([path, body]); const [s, d] = answer(path, body); return {ok: s < 400, status: s, json: async () => d}; };
const ctx = {document, fetch, console, setInterval: f => { timers.push(f); return timers.length; }, clearInterval() {}, setTimeout: () => 0, clearTimeout() {}, location: {hash: '', reload() {}}, navigator: {}, URL, FormData: function () {}};
ctx.window = ctx; ctx.window.addEventListener = () => {};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const $ = document.getElementById;
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise(r => setImmediate(r)); };
(async () => {
  await settle();
  const out = {studio: $("login-studio").textContent, studioShown: !$("login-studio").hidden, label: $("ident-label").textContent, how: $("login-how").textContent};
  $("ident").value = '9876543210'; $("ask-form").on.submit({preventDefault() {}, target: $("ask-form")}); await settle();
  out.phone = {error: (ids[$("ident").attrs['data-err']] || {}).textContent || '', codeForm: !$("code-form").hidden};
  $("ident").value = 'asha@example.test'; $("ask-form").on.submit({preventDefault() {}, target: $("ask-form")}); await settle();
  out.mail = {codeForm: !$("code-form").hidden, wait: $("again-btn").textContent, off: $("again-btn").disabled};
  for (let i = 0; i < 30; i++) timers[timers.length - 1]();
  out.ready = {text: $("again-btn").textContent, off: $("again-btn").disabled};
  const before = calls.length; $("again-btn").on.click(); await settle();
  out.again = {sent: calls.slice(before), note: $("sent-note").textContent, off: $("again-btn").disabled};
  console.log(JSON.stringify(out));
})();
"""


def _page(ways):
    if not shutil.which('node'):
        pytest.skip('node is not installed')
    run = subprocess.run(['node', '-e', PAGE, str(STATIC / 'portal.js'), json.dumps(ways)], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_the_page_asks_only_for_an_email_when_codes_go_only_by_email():
    out = _page({'studio': 'Fictional Studio One', 'email': True, 'phone': False})
    assert out['studio'] == 'Fictional Studio One' and out['studioShown'] is True
    assert out['label'] == 'Email address' and 'phone' not in out['how']
    assert out['phone'] == {'error': 'Codes go by email here. Type your email address.', 'codeForm': False}


def test_the_page_can_send_a_new_code_after_a_short_wait():
    out = _page({'studio': '', 'email': True, 'phone': True})
    assert out['studioShown'] is False and out['phone']['codeForm'] is True
    assert out['mail'] == {'codeForm': True, 'wait': 'Send a new code in 30 seconds', 'off': True}
    assert out['ready'] == {'text': 'Send a new code', 'off': False}
    assert out['again']['sent'] == [['/portal-api/login/request', {'identifier': 'asha@example.test'}]]
    assert 'last code no longer works' in out['again']['note'] and out['again']['off'] is True
