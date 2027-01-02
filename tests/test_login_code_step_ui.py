"""Sign-in asks for the two-factor code on its own step, with passkey offered first. Reads the page files only."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def _read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def test_passkey_comes_before_the_password_fields():
    html = _read('index.html')
    assert html.index('id="passkeyLogin"') < html.index('id="loginUsername"')


def test_code_step_shows_only_the_code_and_a_way_back():
    assert '#loginForm.code-step>:not(#otpField,#loginError,.auth-submit,#loginBack)' in _read('styles.css')
    html = _read('index.html')
    assert 'id="loginBack" hidden' in html and 'id="otpRecovery"' in html


def test_six_digits_sign_in_and_recovery_codes_can_still_be_typed():
    app = _read('app.js')
    assert "requestSubmit()" in app and r'/^\d{6}$/' in app
    assert "setAttribute('inputmode',recovery?'text':'numeric')" in app
