"""Phone audit F18: after a gateway timeout the page says the change may already be saved. Fictional data only."""
import json
import subprocess
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'interaction.js'


def _message(status):
    source = JS.read_text()
    start = source.index('function plainRequestError(')
    end = source.index('\nconst ROLE_MENU', start)
    code = (
        'const document = {getElementById: () => null};\n'
        + source[source.index('function plainChangeCopy('):source.index('\nfunction plainRequestError(')]
        + source[start:end]
        + f'\nconsole.log(JSON.stringify(plainRequestError({status}, "")));'
    )
    out = subprocess.run(['node', '-e', code], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_gateway_timeout_says_the_change_may_already_be_saved():
    for status in (502, 503, 504):
        assert 'may already be saved' in _message(status)


def test_other_server_errors_keep_the_plain_message():
    assert _message(500) == 'StudioOS could not finish the request. Try again in a moment.'
