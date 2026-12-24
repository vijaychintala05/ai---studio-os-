"""Every setting the env file documents must actually reach the app, or setting it does nothing."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Read by the ops shell scripts on the NAS, not by the app container.
NOT_FOR_THE_APP = {'STUDIOOS_REGISTRY_IMAGE'}


def documented_names():
    text = (ROOT / 'env.live.example').read_text(encoding='utf-8')
    return set(re.findall(r'^#?\s*(STUDIOOS_[A-Z0-9_]+)=', text, re.M))


def test_every_documented_setting_is_passed_to_the_app_in_compose():
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    missing = sorted(name for name in documented_names() - NOT_FOR_THE_APP if name not in compose)
    assert not missing, ('compose.yaml never passes these settings into the app, so setting them in the env file has no '
                         f'effect: {missing}. Add `NAME: ${{NAME:-default}}` under the app environment.')


def test_the_phone_alerts_key_reaches_the_app():
    # The runbook told the owner to set this key, but compose never passed it on, so phone alerts could not be switched on.
    assert 'STUDIOOS_VAPID_PRIVATE_KEY' in documented_names()
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    app = compose.split('environment: &app_env', 1)[1].split('\n  connector:', 1)[0]
    assert 'STUDIOOS_VAPID_PRIVATE_KEY: ${STUDIOOS_VAPID_PRIVATE_KEY:-}' in app


def test_passkey_settings_reach_the_shared_app_environment():
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    app = compose.split('environment: &app_env', 1)[1].split('\n  connector:', 1)[0]
    for name in ('STUDIOOS_WEBAUTHN_RP_ID', 'STUDIOOS_WEBAUTHN_ORIGINS', 'STUDIOOS_PASSWORDLESS', 'STUDIOOS_PORTAL_PASSWORDLESS'):
        assert f'{name}: ${{{name}:-' in app, f'{name} is not passed to the app'
    assert 'STUDIOOS_PASSWORDLESS: ${STUDIOOS_PASSWORDLESS:-false}' in app          # off unless the owner turns it on
    assert 'STUDIOOS_PORTAL_PASSWORDLESS: ${STUDIOOS_PORTAL_PASSWORDLESS:-false}' in app


def test_every_server_setting_the_settings_screen_names_reaches_a_container():
    """The All settings screen tells the owner to set these in the server file, so the server file must pass them on."""
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    catalog = (ROOT / 'studioos/settings_catalog.py').read_text(encoding='utf-8')
    named = set(re.findall(r"env='(STUDIOOS_[A-Z0-9_]+)'", catalog))
    assert named
    assert not sorted(n for n in named if not re.search(rf'^\s+{n}:', compose, re.M))


def test_phone_alerts_can_be_switched_on_and_the_new_chat_extras_start_off():
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    app = compose.split('environment: &app_env', 1)[1].split('\n  connector:', 1)[0]
    assert 'STUDIOOS_VAPID_PRIVATE_KEY: ${STUDIOOS_VAPID_PRIVATE_KEY:-}' in app
    assert 'STUDIOOS_CHAT_V2' not in compose      # there is one chat now, and no switch for it
    for name in ('CHAT_AUTOMATIONS', 'CHAT_SCHEDULED_BRIEF', 'CHAT_LEAVE_CONFLICTS', 'CHAT_SITE_BLOCKERS'):
        assert f'STUDIOOS_{name}: ${{STUDIOOS_{name}:-false}}' in app
    assert 'STUDIOOS_CHAT_APPROVE:' not in app      # approving from chat is still the owner's decision


def test_no_setting_is_written_twice():
    """Docker refuses to start when the server file names one setting twice in a block."""
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    for block in compose.split('environment:')[1:]:
        names = re.findall(r'^      ([A-Z][A-Z0-9_]+):', re.split(r'\n    \w+:', block)[0], re.M)
        assert len(names) == len(set(names)), sorted(n for n in set(names) if names.count(n) > 1)
    for name in ('env.live.example', 'env.test.example'):
        keys = re.findall(r'^([A-Z][A-Z0-9_]+)=', (ROOT / name).read_text(encoding='utf-8'), re.M)
        assert len(keys) == len(set(keys)), name


def test_the_ai_spending_limits_reach_the_app():
    compose = (ROOT / 'compose.yaml').read_text(encoding='utf-8')
    for name in ('STUDIOOS_USER_DAILY_USD_CAP', 'STUDIOOS_TURN_USD_CAP'):
        assert f'{name}: ${{{name}:-}}' in compose, name
