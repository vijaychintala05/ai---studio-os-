"""ops/set-compose-version.py changes only the image lines of a Compose file. Fictional values only."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'ops/set-compose-version.py'

COMPOSE = '''services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_PASSWORD: fictional-db-password-1
    volumes:
      - pgdata_v2:/var/lib/postgresql/data

  app:
    image: studioos-app:trial3
    pull_policy: never
    ports:
      - "8001:8000"
    environment:
      STUDIOOS_ADMIN_PASSWORD: "fictional-admin-password-1"
      OPENAI_API_KEY: "fictional-key-not-real"
      STUDIOOS_CHAT_CONVERSATION: "true"

  backup:
    image: "studioos-app:trial3"   # keeps the backups
    pull_policy: never
    command: ["python", "-m", "studioos.safekeeping", "run"]

volumes:
  pgdata_v2:
'''


def run(tmp_path, *args, text=COMPOSE, newline='\n'):
    f = tmp_path / 'compose.yaml'
    f.write_bytes(text.replace('\n', newline).encode())
    r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(f), *args], capture_output=True, text=True)
    return f, r


def changed_lines(before, after):
    return [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]


def test_only_the_image_lines_change(tmp_path):
    f, r = run(tmp_path, '0.29.0')
    assert r.returncode == 0, r.stderr
    new = (tmp_path / 'compose.new.yaml').read_text()
    assert changed_lines(COMPOSE, new) == [('    image: studioos-app:trial3', '    image: studioos-app:0.29.0'),
                                          ('    image: "studioos-app:trial3"   # keeps the backups', '    image: "studioos-app:0.29.0"   # keeps the backups')]
    assert f.read_text() == COMPOSE                                              # the original is not touched by default
    assert '2 image line(s) set to version 0.29.0 (they were: trial3)' in r.stdout


def test_passwords_and_keys_are_never_printed(tmp_path):
    _f, r = run(tmp_path, '0.29.0')
    for secret in ('fictional-db-password-1', 'fictional-admin-password-1', 'fictional-key-not-real'):
        assert secret not in r.stdout and secret not in r.stderr


def test_windows_line_endings_are_kept(tmp_path):
    _f, r = run(tmp_path, '0.29.0', newline='\r\n')
    raw = (tmp_path / 'compose.new.yaml').read_bytes()
    assert raw.count(b'\r\n') == COMPOSE.count('\n') and raw.count(b'\n') == raw.count(b'\r\n')


def test_in_place_keeps_a_backup_copy(tmp_path):
    f, r = run(tmp_path, '0.29.0', '--in-place')
    assert r.returncode == 0 and 'studioos-app:0.29.0' in f.read_text()
    assert (tmp_path / 'compose.yaml.bak').read_text() == COMPOSE


def test_registry_mode_downloads_instead_of_importing(tmp_path):
    _f, r = run(tmp_path, '0.29.0', '--registry', 'ghcr.io/fictional/studioos-app')
    assert r.returncode == 0, r.stderr
    new = (tmp_path / 'compose.new.yaml').read_text()
    assert new.count('image: ghcr.io/fictional/studioos-app:0.29.0') + new.count('image: "ghcr.io/fictional/studioos-app:0.29.0"') == 2
    assert new.count('pull_policy: missing') == 2 and 'pull_policy: never' not in new
    assert 'postgres:16-alpine' in new                                        # other images untouched


def test_a_file_that_is_not_a_studioos_compose_is_left_alone(tmp_path):
    f, r = run(tmp_path, '0.29.0', text='services:\n  web:\n    image: nginx:1\n')
    assert r.returncode == 1 and 'nothing was changed' in r.stderr and not (tmp_path / 'compose.new.yaml').exists()


@pytest.mark.parametrize('version', ['latest', 'LATEST', '', '../x', '1.0 beta', 'a' * 200, '-1'])
def test_odd_versions_are_refused(tmp_path, version):
    _f, r = run(tmp_path, version)
    assert r.returncode == 2 and not (tmp_path / 'compose.new.yaml').exists()


@pytest.mark.parametrize('registry', ['https://ghcr.io/x/y', 'GHCR.io/X/Y', 'ghcr.io/x/y:latest', 'nameonly', 'ghcr.io/x/y z'])
def test_odd_registry_names_are_refused(tmp_path, registry):
    _f, r = run(tmp_path, '0.29.0', '--registry', registry)
    assert r.returncode == 2 and not (tmp_path / 'compose.new.yaml').exists()


def test_warnings_for_placeholders_and_a_single_image_line(tmp_path):
    _f, r = run(tmp_path, '0.29.0', text=COMPOSE.replace('fictional-admin-password-1', 'CHANGE_ME').replace(
        'image: "studioos-app:trial3"', 'image: busybox'))
    assert 'only one image line' in r.stdout and 'CHANGE_ME' in r.stdout and 'placeholder' in r.stdout


def test_same_version_is_reported(tmp_path):
    _f, r = run(tmp_path, 'trial3')
    assert r.returncode == 0 and 'already used this version' in r.stdout


def test_a_missing_file_is_a_plain_message(tmp_path):
    r = subprocess.run([sys.executable, '-I', str(SCRIPT), str(tmp_path / 'nope.yaml'), '0.29.0'], capture_output=True, text=True)
    assert r.returncode == 2 and 'does not exist' in r.stderr
