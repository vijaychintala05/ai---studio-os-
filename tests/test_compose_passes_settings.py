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
