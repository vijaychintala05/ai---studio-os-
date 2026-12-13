"""Settings > All settings: one list of every setting, Admin only, each change audited, secrets never shown, and the
code that uses a setting honouring the value saved there. Fictional names and amounts only."""
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from studioos import settings_catalog as C
from studioos.db import Config, engine
from studioos.main import app
from .conftest import write
from .gk_harness import assert_wired, needs_node, run

PASSWORD = 'fictional-settings-pass-1234'


def person(admin, username, role):
    r = write(admin, 'post', '/api/users', {'username': username, 'display_name': username.title(), 'role': role, 'password': PASSWORD})
    assert r.status_code == 200, r.text
    c = TestClient(app)
    assert c.post('/api/auth/login', json={'username': username, 'password': PASSWORD}).status_code == 200
    return c


def remove(client, url):
    return client.request('DELETE', url, headers={'X-CSRF-Token': client.cookies.get('studioos_csrf', '')})


def setting(admin, key):
    for g in admin.get('/api/settings/all').json()['groups']:
        for s in g['settings']:
            if s['key'] == key:
                return s
    raise AssertionError(key)


# ------------------------------------------------------------------ the list itself

def test_every_setting_is_described_once_with_plain_words():
    keys = [s.key for s in C.SETTINGS]
    assert len(keys) == len(set(keys))
    groups = {g[0] for g in C.GROUPS}
    for s in C.SETTINGS:
        assert s.group in groups, s.key
        assert s.label and s.help and s.label[0].isupper(), s.key
        assert s.edit in (C.PANEL, C.SERVER, C.SCREEN, C.REQUEST), s.key
        if s.edit == C.SCREEN:
            assert s.view, s.key
        if s.edit == C.REQUEST:
            assert s.request and s.request['url'].startswith('/api/'), s.key
        if s.edit == C.PANEL and s.kind in ('int', 'money'):
            assert s.low is not None and s.high is not None and s.low <= s.default <= s.high, s.key
        if s.secret:
            assert s.edit == C.SERVER, s.key                   # a password or key is never typed on a screen


def test_every_server_name_is_one_the_app_reads():
    """A setting shown with a server-file name must be a name StudioOS really reads, so the Admin is not sent to a dead name."""
    from pathlib import Path
    code = '\n'.join(p.read_text(encoding='utf-8') for p in (Path(__file__).resolve().parents[1] / 'studioos').rglob('*.py')
                     if p.name != 'settings_catalog.py')
    for s in C.SETTINGS:
        if s.env:
            assert s.env in code, (s.key, s.env)


def test_screen_settings_link_to_screens_the_menu_knows():
    from pathlib import Path
    nav = (Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'nav.js').read_text(encoding='utf-8')
    known = {'mysettings'}                                     # none today; kept for screens outside the menu map
    for s in C.SETTINGS:
        if s.edit == C.SCREEN and s.view not in known:
            assert f"view: '{s.view}'" in nav, s.view


SIGN_IN_TIME_LIMITS = {'idle_minutes', 'login_max_per_user', 'login_max_per_ip', 'portal_session_hours', 'portal_idle_minutes'}


def test_only_sign_in_time_limits_can_change_here():
    """Vijay decided time limits and wrong-password pauses may change here. Two-factor, passkey-only sign-in and every
    secret stay on the server, and every editable sign-in limit has a lowest and a highest value."""
    for s in C.SETTINGS:
        if s.group != 'security':
            continue
        if s.key in SIGN_IN_TIME_LIMITS:
            assert s.edit == C.PANEL and s.low is not None and s.high is not None, s.key
        else:
            assert s.edit in (C.SERVER, C.SCREEN), s.key
    assert C.BY_KEY['require_admin_2fa'].note and C.BY_KEY['passwordless'].note


# ------------------------------------------------------------------ who may see and change

def test_only_the_admin_can_read_or_change(admin):
    manager = person(admin, 'mgr.settings', 'manager')
    accounts = person(admin, 'acc.settings', 'accounts')
    try:
        for c in (manager, accounts):
            assert c.get('/api/settings/all').status_code == 403
            assert c.get('/api/settings/all/history').status_code == 403
            assert write(c, 'put', '/api/settings/all/jobs_hour', {'value': 9}).status_code == 403
            assert remove(c, '/api/settings/all/jobs_hour').status_code == 403
        assert admin.get('/api/settings/all').status_code == 200
    finally:
        manager.close()
        accounts.close()


def test_secrets_show_only_whether_they_are_set(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_SMTP_PASSWORD', 'fictional-mail-secret-998877')
    body = admin.get('/api/settings/all').text
    assert 'fictional-mail-secret-998877' not in body
    assert os_password() not in body
    s = setting(admin, 'smtp_password')
    assert s['secret'] is True and s['shown'] == 'Set on the server' and 'value' not in s
    assert write(admin, 'put', '/api/settings/all/smtp_password', {'value': 'x'}).status_code == 409


def os_password():
    import os
    return os.environ['STUDIOOS_ADMIN_PASSWORD']


# ------------------------------------------------------------------ saving, resetting and the history

def test_save_and_reset_write_the_history(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_JOBS_HOUR', raising=False)
    assert setting(admin, 'jobs_hour')['source'] == 'default'
    r = write(admin, 'put', '/api/settings/all/jobs_hour', {'value': 9})
    assert r.status_code == 200, r.text
    assert r.json()['value'] == 9 and r.json()['source'] == 'saved' and 'now 9' in r.json()['message']
    assert C.saved_value('jobs_hour') == 9
    r = remove(admin, '/api/settings/all/jobs_hour')
    assert r.status_code == 200 and r.json()['source'] == 'default'
    assert C.saved_value('jobs_hour') is None
    history = admin.get('/api/settings/all/history').json()
    assert [h['what'] for h in history[:2]] == ['Reset "Hour the daily jobs run" from 9 to 7', 'Changed "Hour the daily jobs run" from 7 to 9']
    assert history[0]['who'] == 'admin'


def test_bad_values_are_refused_in_plain_words(admin):
    for key, bad in (('jobs_hour', 24), ('jobs_hour', 'seven'), ('doc_prefix_invoice', 'inv'), ('doc_prefix_invoice', 'TOO-LONG-X'),
                     ('app_url', 'https://app.example.com/path'), ('ai_max_prompt_bytes', 10), ('chat_tools', 'maybe')):
        r = write(admin, 'put', f'/api/settings/all/{key}', {'value': bad})
        assert r.status_code == 422, (key, bad, r.text)
        assert 'must' in r.json()['detail']
    assert write(admin, 'put', '/api/settings/all/no_such_setting', {'value': 1}).status_code == 404
    assert write(admin, 'put', '/api/settings/all/jobs_hour', {'value': 9, 'extra': 1}).status_code == 422


def test_request_and_screen_settings_are_not_changed_here(admin):
    for key in ('budget_breach_mode', 'view_auto_approve', 'approval_limits', 'pdf_look'):
        r = write(admin, 'put', f'/api/settings/all/{key}', {'value': 'on'})
        assert r.status_code == 409, (key, r.text)
    req = setting(admin, 'budget_breach_mode')
    assert req['request'] == {'url': '/api/budgets/propose', 'kind': 'budget_setting', 'key': 'budget_breach_mode'}
    assert setting(admin, 'pdf_look')['view'] == 'pdflook'


def test_daily_ai_limit_can_only_be_lowered(admin, monkeypatch):
    monkeypatch.delenv('STUDIOOS_DAILY_USD_CAP', raising=False)
    r = write(admin, 'put', '/api/settings/all/ai_daily_cap_usd', {'value': '2'})
    assert r.status_code == 422 and 'server' in r.json()['detail']
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '5')
    assert write(admin, 'put', '/api/settings/all/ai_daily_cap_usd', {'value': '6'}).status_code == 422
    assert write(admin, 'put', '/api/settings/all/ai_daily_cap_usd', {'value': '2.50'}).status_code == 200
    from studioos.ai_usage import daily_cap
    assert daily_cap() == Decimal('2.50')
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '1')          # the server lowered it further: the lower one wins
    assert daily_cap() == Decimal('1')
    assert setting(admin, 'ai_daily_cap_usd')['source'] == 'server'


# ------------------------------------------------------------------ the code that uses each setting

def save(key, text):
    with Session(engine) as db:
        spec = C.BY_KEY[key]
        row = db.get(Config, spec.store_key)
        if row:
            row.value = text
        else:
            db.add(Config(key=spec.store_key, value=text))
        db.commit()


def test_ai_limits_follow_the_saved_values(admin, monkeypatch):
    from studioos import ai_usage, chat_query, chat_tool_loop, providers
    monkeypatch.setenv('STUDIOOS_MAX_OUTPUT_TOKENS', '1800')
    monkeypatch.setenv('STUDIOOS_CHAT_TOOLS', 'true')
    monkeypatch.delenv('STUDIOOS_CHAT_CARDS', raising=False)
    assert providers.max_output_tokens() == 1800
    write(admin, 'put', '/api/settings/all/ai_max_output_tokens', {'value': 900})
    assert providers.max_output_tokens() == 900
    write(admin, 'put', '/api/settings/all/ai_max_prompt_bytes', {'value': 5000})
    monkeypatch.setenv('STUDIOOS_DAILY_USD_CAP', '5')
    monkeypatch.setenv('STUDIOOS_RATE_MODEL', 'demo')
    monkeypatch.setenv('STUDIOOS_INPUT_USD_PER_1M', '1')
    monkeypatch.setenv('STUDIOOS_OUTPUT_USD_PER_1M', '2')
    with pytest.raises(RuntimeError, match='byte limit'):
        ai_usage.reserve('demo', 'demo', 'x' * 5001, 100)
    with pytest.raises(RuntimeError, match='output limit'):
        ai_usage.reserve('demo', 'demo', 'short', 901)
    write(admin, 'put', '/api/settings/all/chat_tools', {'value': False})
    assert chat_tool_loop.enabled('groq', next(iter(chat_tool_loop.MODELS))) is False
    write(admin, 'put', '/api/settings/all/chat_cards', {'value': True})
    assert chat_query.enabled() is True
    write(admin, 'put', '/api/settings/all/chat_max_tool_rounds', {'value': 2})
    assert chat_tool_loop._round_limit() == 2


def test_a_saved_off_switch_beats_the_server_file(admin, monkeypatch):
    from studioos import agent_chat, chat_converse
    monkeypatch.setenv('STUDIOOS_AGENT_CHAT', 'true')
    monkeypatch.setenv('STUDIOOS_CHAT_CONVERSATION', 'true')
    write(admin, 'put', '/api/settings/all/chat_agent', {'value': False})
    write(admin, 'put', '/api/settings/all/chat_conversation', {'value': False})
    assert agent_chat.enabled('anthropic', 'hello') is False and chat_converse.enabled() is False
    remove(admin, '/api/settings/all/chat_conversation')
    assert chat_converse.enabled() is True


def test_live_voice_still_needs_the_server_master_switch(admin, monkeypatch):
    from studioos import chat_voice
    monkeypatch.delenv('STUDIOOS_ALLOW_LIVE_AI', raising=False)
    write(admin, 'put', '/api/settings/all/chat_voice', {'value': True})
    assert chat_voice.enabled() is False
    assert setting(admin, 'ai_live')['edit'] == 'server'


def test_numbering_prefixes_and_app_address(admin, monkeypatch):
    from studioos import email_notices
    from studioos.sales_routes import _next_doc_number
    assert C.value('doc_prefix_invoice') == 'INV'
    write(admin, 'put', '/api/settings/all/doc_prefix_invoice', {'value': 'FS-INV'})
    with Session(engine) as db:
        prefix = C.value('doc_prefix_invoice', db)
    assert _next_doc_number(prefix, '2026-27', {'FS-INV/2026-27/001'}) == 'FS-INV/2026-27/002'
    monkeypatch.setenv('STUDIOOS_APP_URL', 'https://old.example.test')
    write(admin, 'put', '/api/settings/all/app_url', {'value': 'https://app.example.test/'})
    assert email_notices.app_url() == 'https://app.example.test'
    remove(admin, '/api/settings/all/app_url')
    assert email_notices.app_url() == 'https://old.example.test'


def test_settings_with_no_screen_before_now_use_their_existing_keys(admin):
    from studioos import expense_entry, work_rules
    write(admin, 'put', '/api/settings/all/work_restore_days', {'value': 45})
    write(admin, 'put', '/api/settings/all/expense_no_vendor_limit', {'value': 350000})
    write(admin, 'put', '/api/settings/all/ai_brief', {'value': True})
    with Session(engine) as db:
        assert work_rules.restore_days(db) == 45
        assert expense_entry._no_vendor_limit(db) == 350000
        assert db.get(Config, 'mywork_ai_brief').value == 'true'
    s = setting(admin, 'expense_no_vendor_limit')
    assert s['shown'] == '₹3,500.00' and s['source'] == 'saved'


def test_a_broken_saved_value_falls_back_quietly(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_MAX_OUTPUT_TOKENS', '1200')
    save('ai_max_output_tokens', 'not a number')
    from studioos import providers
    assert providers.max_output_tokens() == 1200


# ------------------------------------------------------------------ the screen

@needs_node
def test_screen_lists_groups_finds_and_saves():
    catalog = C.catalog(None)
    got = run(['allsettings.js'], f"replies['/api/settings/all'] = {json.dumps(catalog)};"
              "replies['/api/settings/all/history'] = [{when: '2026-12-01T10:00:00', who: 'admin', what: 'Changed \"Hour the daily jobs run\" from 7 to 9'}];"
              "replies['/api/settings/all/expense_no_vendor_limit'] = {message: 'Saved.'};"
              "state.view = 'allsettings';" + r"""
(async () => {
  const page = await settle(asView);
  state.gk.ui.asQuery = 'prefix';
  const found = asView();
  await asSave({dataset: {key: 'expense_no_vendor_limit'}, elements: {value: {value: '3500.50'}}});
  const bad = calls.length;
  await settle(asView);
  await asSave({dataset: {key: 'expense_no_vendor_limit'}, elements: {value: {value: 'lots'}}});
  console.log(JSON.stringify({page, found, sent: calls.find(c => c[1] === 'PUT'), refused: calls.slice(bad).filter(c => c[0] === 'notify')}));
})();
""")
    page = got['page']
    assert 'All settings' in page and 'Hour the daily jobs run' in page and 'Changed &quot;Hour the daily jobs run&quot;' in page
    assert 'data-view="pdflook"' in page and 'Ask to change' in page and 'Set in the server file as <code>STUDIOOS_TIMEZONE</code>' in page
    assert 'aria-label="Save Hour the daily jobs run"' in page and 'class="as-row"' in page
    assert 'Invoice number prefix' in got['found'] and 'Hour the daily jobs run' not in got['found']
    assert got['sent'] == ['/api/settings/all/expense_no_vendor_limit', 'PUT', {'value': 350050}]
    assert got['refused'] == [['notify', got['refused'][0][1], True]] and 'rupees' in got['refused'][0][1]


@needs_node
def test_screen_drafts_a_request_for_business_rules():
    catalog = C.catalog(None)
    got = run(['allsettings.js'], f"replies['/api/settings/all'] = {json.dumps(catalog)};"
              "replies['/api/settings/all/history'] = []; replies['/api/budgets/propose'] = {ticket_id: 41};"
              "state.view = 'allsettings';" + r"""
(async () => {
  await settle(asView);
  await asRequest({dataset: {key: 'budget_breach_mode'}, elements: {value: {value: 'block'}}});
  console.log(JSON.stringify(calls.find(c => c[0] === '/api/budgets/propose')));
})();
""")
    assert got == ['/api/budgets/propose', 'POST', {'kind': 'budget_setting', 'data': {'key': 'budget_breach_mode', 'value': 'block'}}]


def test_screen_is_wired_and_follows_the_security_rules():
    assert_wired('allsettings.js', 'allsettings', accounts=False)


# ------------------------------------------------------------------ sign-in limits

def test_sign_in_limits_refuse_values_outside_their_bounds(admin):
    for key, bad in (('idle_minutes', 2), ('idle_minutes', 1000), ('login_max_per_user', 1), ('login_max_per_ip', 5),
                     ('portal_session_hours', 0), ('portal_idle_minutes', 5)):
        r = write(admin, 'put', f'/api/settings/all/{key}', {'value': bad})
        assert r.status_code == 422, (key, bad, r.text)
    for key in ('require_admin_2fa', 'passwordless', 'admin_password'):
        assert write(admin, 'put', f'/api/settings/all/{key}', {'value': True}).status_code == 409, key


def test_sign_in_code_follows_the_saved_limits(admin, monkeypatch):
    from studioos import auth_routes, client_portal_routes, security
    monkeypatch.setenv('STUDIOOS_IDLE_MINUTES', '40')
    monkeypatch.delenv('STUDIOOS_PORTAL_IDLE_MINUTES', raising=False)
    with Session(engine) as db:
        assert security.idle_minutes(db) == 40
        assert client_portal_routes._limit('STUDIOOS_PORTAL_IDLE_MINUTES', 120, db) == 120
    for key, v in (('idle_minutes', 15), ('login_max_per_ip', 50), ('portal_session_hours', 4), ('portal_idle_minutes', 60)):
        assert write(admin, 'put', f'/api/settings/all/{key}', {'value': v}).status_code == 200, key
    try:
        with Session(engine) as db:
            assert security.idle_minutes(db) == 15
            assert security.idle_minutes() == 40          # no session given: the server file, never a second connection
            assert auth_routes._limit('STUDIOOS_LOGIN_MAX_PER_IP', 30, db) == 50
            assert client_portal_routes._limit('STUDIOOS_PORTAL_SESSION_HOURS', 8, db) == 4
            assert client_portal_routes._limit('STUDIOOS_PORTAL_IDLE_MINUTES', 120, db) == 60
            assert client_portal_routes._limit('STUDIOOS_PORTAL_MAX_CODES_PER_PERSON', 5, db) == 5   # not a panel setting
    finally:
        for key in ('idle_minutes', 'login_max_per_ip', 'portal_session_hours', 'portal_idle_minutes'):
            assert remove(admin, f'/api/settings/all/{key}').status_code == 200


def test_a_saved_wrong_password_limit_pauses_sign_in(admin):
    from datetime import timedelta
    from sqlalchemy import delete
    from studioos.db import LoginAttempt, now
    started = now() - timedelta(seconds=1)
    assert write(admin, 'put', '/api/settings/all/login_max_per_user', {'value': 3}).status_code == 200
    stranger = TestClient(app)
    try:
        for _ in range(3):
            assert stranger.post('/api/auth/login', json={'username': 'fictional.nobody', 'password': 'wrong-1'}).status_code == 401
        assert stranger.post('/api/auth/login', json={'username': 'fictional.nobody', 'password': 'wrong-1'}).status_code == 429
    finally:
        assert remove(admin, '/api/settings/all/login_max_per_user').status_code == 200
        with Session(engine) as db:                       # leave the shared address's count as it was
            db.execute(delete(LoginAttempt).where(LoginAttempt.created_at >= started))
            db.commit()
    assert any('Wrong passwords before a pause' in h['what'] for h in admin.get('/api/settings/all/history').json())
