"""ops/check-update.py only reports. Fictional data only; the network is replaced by a fake."""
import importlib.util
import io
import json
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('check_update', ROOT / 'ops/check-update.py')
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

COMPOSE = '''services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_PASSWORD: fictional-db-password-1
  app:
    image: studioos-app:0.30.0
    pull_policy: never
'''


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(releases):
    def opener(request, timeout=0):
        return FakeResponse(json.dumps(releases).encode('utf-8'))
    return opener


def test_parse_version_accepts_plain_and_v_prefixed():
    assert check.parse_version('0.31.0') == (0, 31, 0)
    assert check.parse_version('v0.31.0') == (0, 31, 0)
    assert check.parse_version('0.31') is None
    assert check.parse_version('latest') is None


def test_running_version_read_from_compose_image_line():
    assert check.running_version_from_compose(COMPOSE) == '0.30.0'
    assert check.running_version_from_compose('services:\n  db:\n    image: postgres:16\n') is None


def test_newest_release_uses_numeric_order_and_ignores_other_tags():
    tags = ['v0.9.0', 'v0.10.0', 'v0.30.0-beta1', 'nightly', 'v0.9.9']
    assert check.newest_release(tags) == '0.10.0'
    assert check.newest_release(['nightly']) is None


def test_compare_reports_newer_version_with_download_step():
    text = check.compare('0.30.0', '0.31.0')
    assert 'Version 0.31.0 is available' in text
    assert 'studioos-app-0.31.0.tar' in text
    assert 'RUNBOOK.md' in text


def test_compare_reports_up_to_date_and_no_release():
    assert check.compare('0.30.0', '0.30.0').startswith('You are up to date')
    assert check.compare('0.31.0', '0.30.0').startswith('You are up to date')
    assert check.compare('0.30.0', None) == 'No approved release was found yet.'


def test_fetch_skips_drafts_and_sends_token_only_as_header():
    seen = {}

    def opener(request, timeout=0):
        seen['auth'] = request.get_header('Authorization')
        return FakeResponse(json.dumps([
            {'tag_name': 'v0.31.0', 'draft': False},
            {'tag_name': 'v0.32.0', 'draft': True},
        ]).encode('utf-8'))

    tags = check.fetch_tag_names('owner/name', 'fictional-token-1', opener)
    assert tags == ['v0.31.0']
    assert seen['auth'] == 'Bearer fictional-token-1'


def test_fetch_failure_raises_without_leaking_details():
    def opener(request, timeout=0):
        raise urllib.error.URLError('fictional network detail')

    with pytest.raises(OSError) as info:
        check.fetch_tag_names('owner/name', '', opener)
    assert 'fictional network detail' not in str(info.value)


def test_main_with_compose_file_prints_notice(tmp_path, monkeypatch, capsys):
    compose = tmp_path / 'compose.yaml'
    compose.write_text(COMPOSE, encoding='utf-8')
    monkeypatch.setattr(check.urllib.request, 'urlopen', fake_opener([{'tag_name': 'v0.31.0'}]))
    assert check.main([str(compose)]) == 0
    assert 'Version 0.31.0 is available' in capsys.readouterr().out


def test_main_is_read_only(tmp_path, monkeypatch):
    compose = tmp_path / 'compose.yaml'
    compose.write_text(COMPOSE, encoding='utf-8')
    before = compose.read_bytes()
    monkeypatch.setattr(check.urllib.request, 'urlopen', fake_opener([{'tag_name': 'v0.31.0'}]))
    check.main([str(compose)])
    assert compose.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ['compose.yaml']


def test_main_network_failure_exits_1(monkeypatch, capsys):
    def broken(request, timeout=0):
        raise urllib.error.URLError('down')

    monkeypatch.setattr(check.urllib.request, 'urlopen', broken)
    assert check.main(['--running', '0.30.0']) == 1
    assert 'Nothing was changed' in capsys.readouterr().err


@pytest.mark.parametrize('args', [[], ['--running', 'latest'], ['--running', '0.30.0', '--repo', 'bad repo']])
def test_bad_input_exits_2(args):
    assert check.main(args) == 2


def test_missing_compose_file_exits_2(tmp_path):
    assert check.main([str(tmp_path / 'nope.yaml')]) == 2
