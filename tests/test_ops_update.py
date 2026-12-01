"""One-click update (ops/update.sh): finds the newest approved release, tries the test copy, then the live copy.
Uses a real Git repository with a local 'GitHub', a pretend docker, and a stand-in for ops/upgrade.sh. Fictional data only."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIT = {'GIT_AUTHOR_NAME': 'Fictional', 'GIT_AUTHOR_EMAIL': 'f@example.test', 'GIT_COMMITTER_NAME': 'Fictional',
       'GIT_COMMITTER_EMAIL': 'f@example.test', 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null'}

STUB_UPGRADE = r'''#!/usr/bin/env bash
cd "$(dirname "$0")/.."
target=live; [[ "${1:-}" == --test ]] && target=test
echo "upgrade $target source=${STUDIOOS_UPDATE_SOURCE:-} image=${STUDIOOS_REGISTRY_IMAGE:-} version=$(tr -d '[:space:]' < VERSION)" >> "$LAB_LOG"
code_var="STUB_$(echo "$target" | tr a-z A-Z)_RC"
[[ "${!code_var:-0}" == 0 ]] || exit "${!code_var}"
if [[ "$target" == live ]]; then sed -i "s/^STUDIOOS_VERSION=.*/STUDIOOS_VERSION=$(tr -d '[:space:]' < VERSION)/" .env.live; fi
exit 0
'''


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, env={**os.environ, **GIT}, capture_output=True, text=True, check=True).stdout.strip()


class Lab:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.origin = tmp_path / 'origin.git'
        self.work = tmp_path / 'work'
        self.nas = tmp_path / 'nas'
        self.log = tmp_path / 'log.txt'
        self.bin = tmp_path / 'bin'
        self.backups, self.files = tmp_path / 'backups', tmp_path / 'files'
        self.backups.mkdir(), self.files.mkdir(), self.bin.mkdir()
        subprocess.run(['git', 'init', '-q', '--bare', str(self.origin)], check=True, env={**os.environ, **GIT})
        git(tmp_path, 'clone', '-q', str(self.origin), str(self.work))
        (self.work / 'ops').mkdir()
        for name in ('_common.sh', 'update.sh', '_registry.sh'):
            shutil.copy(ROOT / 'ops' / name, self.work / 'ops' / name)
        (self.work / 'ops/upgrade.sh').write_text(STUB_UPGRADE)
        (self.work / '.gitignore').write_text('.env*\n.update.lock/\n.registry-digest-*\n')
        for name in ('update.sh', 'upgrade.sh'):
            (self.work / 'ops' / name).chmod(0o755)
        self.release('0.28.1')
        git(tmp_path, 'clone', '-q', str(self.origin), str(self.nas))
        for name in ('live', 'test'):
            (self.nas / f'.env.{name}').write_text(
                f'STUDIOOS_VERSION=0.28.1\nBACKUP_PATH={self.backups}\nFILES_PATH={self.files}\nAPP_PORT=8001\n'
                + ('STUDIOOS_REGISTRY_IMAGE=ghcr.io/fictional/studioos-app\n' if name == 'live' else ''))
        (self.bin / 'docker').write_text('#!/usr/bin/env bash\n[[ "$1" == info && -n "${FAKE_DOCKER_DOWN:-}" ]] && exit 1\nexit 0\n')
        (self.bin / 'docker').chmod(0o755)

    def release(self, version, tag=None, file_version=None):
        """Publish a release from the 'maintainer' clone: VERSION file, commit, tag, push."""
        (self.work / 'VERSION').write_text((file_version or version) + '\n')
        git(self.work, 'add', '-A')
        git(self.work, 'commit', '-q', '--allow-empty', '-m', f'release {version}')
        git(self.work, 'tag', tag or f'v{version}')
        git(self.work, 'push', '-q', 'origin', 'HEAD', '--tags')

    def run(self, *args, answers='', **extra):
        env = {**os.environ, **GIT, 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'LAB_LOG': str(self.log), **extra}
        return subprocess.run(['bash', 'ops/update.sh', *args], cwd=self.nas, env=env, input=answers, capture_output=True, text=True)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def head(self):
        return git(self.nas, 'rev-parse', 'HEAD')

    def branch(self):
        return git(self.nas, 'symbolic-ref', '--short', '-q', 'HEAD')

    def running(self):
        return [l for l in (self.nas / '.env.live').read_text().splitlines() if l.startswith('STUDIOOS_VERSION=')][0].split('=')[1]


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path)


def out(result):
    return result.stdout + result.stderr


def test_up_to_date_does_nothing(lab):
    r = lab.run()
    assert r.returncode == 0 and 'up to date (version 0.28.1)' in out(r)
    assert lab.calls() == []


def test_check_reports_a_new_release_and_changes_nothing(lab):
    lab.release('0.29.0')
    before = lab.head()
    r = lab.run('--check')
    assert r.returncode == 0 and 'Version 0.29.0 is available' in out(r) and 'runs version 0.28.1' in out(r)
    assert lab.calls() == [] and lab.head() == before and not (lab.nas / '.update.lock').exists()


def test_a_full_update_tries_the_test_copy_then_the_live_copy_with_the_published_image(lab):
    lab.release('0.29.0')
    r = lab.run(answers='YES\nYES\nYES\n')
    assert r.returncode == 0, out(r)
    assert lab.calls() == ['upgrade test source=registry image=ghcr.io/fictional/studioos-app version=0.29.0',
                           'upgrade live source=registry image=ghcr.io/fictional/studioos-app version=0.29.0']
    assert lab.running() == '0.29.0'
    assert git(lab.nas, 'describe', '--tags', '--exact-match') == 'v0.29.0'
    assert 'ops/rollback.sh --to 0.28.1' in out(r)
    assert not (lab.nas / '.update.lock').exists()


def test_yes_flag_asks_nothing_but_still_tests_first(lab):
    lab.release('0.29.0')
    r = lab.run('--yes')
    assert r.returncode == 0, out(r)
    assert [c.split()[1] for c in lab.calls()] == ['test', 'live']


def test_saying_no_to_the_first_question_changes_nothing(lab):
    lab.release('0.29.0')
    before = lab.head()
    r = lab.run(answers='no\n')
    assert r.returncode == 0 and 'Nothing was changed' in out(r)
    assert lab.calls() == [] and lab.head() == before and lab.running() == '0.28.1'


def test_saying_no_before_the_live_step_leaves_the_live_copy_and_the_folder_alone(lab):
    lab.release('0.29.0')
    before = lab.head()
    r = lab.run(answers='YES\nno\n')
    assert r.returncode == 0 and 'live copy was not changed' in out(r)
    assert [c.split()[1] for c in lab.calls()] == ['test']
    assert lab.running() == '0.28.1' and lab.head() == before and lab.branch()          # back on its branch


def test_a_failed_test_copy_never_touches_the_live_copy(lab):
    lab.release('0.29.0')
    before = lab.head()
    r = lab.run(answers='YES\nYES\n', STUB_TEST_RC='3')
    assert r.returncode != 0 and 'live copy was not touched' in out(r)
    assert [c.split()[1] for c in lab.calls()] == ['test']
    assert lab.running() == '0.28.1' and lab.head() == before


def test_a_failed_live_update_puts_the_folder_back(lab):
    lab.release('0.29.0')
    before = lab.head()
    r = lab.run(answers='YES\nYES\n', STUB_LIVE_RC='4')
    assert r.returncode != 0 and 'switched back to 0.28.1' in out(r)
    assert [c.split()[1] for c in lab.calls()] == ['test', 'live']
    assert lab.running() == '0.28.1' and lab.head() == before and not (lab.nas / '.update.lock').exists()


def test_hand_edited_files_stop_everything(lab):
    lab.release('0.29.0')
    (lab.nas / 'ops/upgrade.sh').write_text('#!/usr/bin/env bash\necho edited\n')
    r = lab.run(answers='YES\nYES\n')
    assert r.returncode != 0 and 'edited by hand' in out(r)
    assert lab.calls() == []


@pytest.mark.parametrize('breakage,message', [
    ('registry', 'STUDIOOS_REGISTRY_IMAGE is not set'),
    ('backups', 'BACKUP_PATH points to does not exist'),
    ('files', 'FILES_PATH points to does not exist'),
    ('test_env', '.env.test is missing'),
    ('docker', 'Docker is not running'),
    ('running', 'STUDIOOS_VERSION is not set'),
])
def test_missing_settings_stop_before_anything_is_changed(lab, breakage, message):
    lab.release('0.29.0')
    env = {}
    live = (lab.nas / '.env.live').read_text()
    if breakage == 'registry':
        (lab.nas / '.env.live').write_text(live.replace('STUDIOOS_REGISTRY_IMAGE=ghcr.io/fictional/studioos-app\n', 'STUDIOOS_REGISTRY_IMAGE=\n'))
    elif breakage == 'backups':
        shutil.rmtree(lab.backups)
    elif breakage == 'files':
        shutil.rmtree(lab.files)
    elif breakage == 'test_env':
        (lab.nas / '.env.test').unlink()
    elif breakage == 'docker':
        env['FAKE_DOCKER_DOWN'] = '1'
    elif breakage == 'running':
        (lab.nas / '.env.live').write_text(live.replace('STUDIOOS_VERSION=0.28.1\n', ''))
    before = lab.head()
    r = lab.run(answers='YES\nYES\n', **env)
    assert r.returncode != 0 and message in out(r) and 'Nothing was changed' in out(r)
    assert lab.calls() == [] and lab.head() == before


def test_a_folder_that_is_not_a_git_checkout_is_refused(lab):
    shutil.rmtree(lab.nas / '.git')
    r = lab.run(answers='YES\nYES\n')
    assert r.returncode != 0 and 'not a Git checkout' in out(r) and lab.calls() == []


def test_a_release_tag_must_match_its_version_file(lab):
    lab.release('0.30.0', file_version='0.29.5')               # a mistake: the tag says 0.30.0, the file says 0.29.5
    before = lab.head()
    r = lab.run(answers='YES\nYES\n')
    assert r.returncode != 0 and 'does not contain version 0.30.0' in out(r)
    assert lab.calls() == [] and lab.head() == before


def test_versions_are_compared_as_numbers_and_odd_tags_are_ignored(lab):
    lab.release('0.9.0')                                         # published after 0.28.1 on purpose
    lab.release('0.10.0')
    lab.release('0.99.0', tag='v0.99.0-rc1')                     # not a release: ignored
    lab.release('0.98.0', tag='release-0.98.0')                  # not a release: ignored
    live = (lab.nas / '.env.live').read_text()
    (lab.nas / '.env.live').write_text(live.replace('0.28.1', '0.9.0'))
    # as numbers 0.28.1 is the newest; as text "0.9.0" would win and nothing would be offered
    assert 'Version 0.28.1 is available' in out(lab.run('--check'))
    (lab.nas / '.env.live').write_text(live)
    assert 'up to date (version 0.28.1)' in out(lab.run('--check'))


def test_an_older_release_is_never_installed(lab):
    (lab.nas / '.env.live').write_text((lab.nas / '.env.live').read_text().replace('0.28.1', '0.50.0'))
    r = lab.run()
    assert r.returncode == 0 and 'up to date (version 0.50.0)' in out(r) and lab.calls() == []


def test_a_second_update_cannot_start_while_one_runs(lab):
    lab.release('0.29.0')
    (lab.nas / '.update.lock').mkdir()
    r = lab.run(answers='YES\nYES\n')
    assert r.returncode != 0 and 'Another update seems to be running' in out(r) and lab.calls() == []
    assert (lab.nas / '.update.lock').exists()                 # not deleted by the refused run


def test_the_test_flag_is_refused(lab):
    r = lab.run('--test')
    assert r.returncode != 0 and 'Leave out --test' in out(r)


def test_unknown_options_are_refused(lab):
    r = lab.run('--force')
    assert r.returncode != 0 and 'Unknown option' in out(r)


def test_the_update_script_is_safe_to_replace_while_it_runs():
    """update.sh moves its own folder to the release, which can replace this very file; bash must not read on after main."""
    text = (ROOT / 'ops/update.sh').read_text()
    assert text.rstrip().splitlines()[-1] == 'main; exit $?'
    assert (ROOT / 'ops/update.sh').stat().st_mode & 0o111


def test_the_update_never_touches_data_folders_itself():
    text = (ROOT / 'ops/update.sh').read_text()
    code = '\n'.join(l for l in text.splitlines() if not l.lstrip().startswith('#'))
    for forbidden in ('rm -rf', 'rm -r ', ' mv ', 'cp -r', 'rsync', 'docker volume', 'docker system prune', 'image prune', 'down -v'):
        assert forbidden not in code, forbidden
