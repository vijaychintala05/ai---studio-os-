"""Downloading the published image (ops/_registry.sh), how ops/upgrade.sh uses it, the double-click wrapper and the release
workflow file. Pretend docker and ssh only. Fictional data."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from .test_ops_exact_image import A, B, C, invoke, lab as exact_image_lab
from .test_ops_update import GIT, git

ROOT = Path(__file__).resolve().parents[1]
DIGEST = 'ghcr.io/fictional/studioos-app@sha256:' + 'd' * 64

FAKE_DOCKER = r'''#!/usr/bin/env bash
echo "docker $*" >> "$LAB_LOG"
case "$1" in
  pull) [[ -z "${FAKE_PULL_FAILS:-}" ]] || { echo "denied: not signed in" >&2; exit 1; } ;;
  tag) ;;
  image)
    fmt="$4"
    case "$fmt" in
      *org.opencontainers.image.revision*) echo "${FAKE_REVISION:-}" ;;
      *org.opencontainers.image.version*) echo "${FAKE_VERSION:-}" ;;
      *RepoDigests*) echo "${FAKE_DIGEST:-}" ;;
    esac ;;
esac
exit 0
'''


@pytest.fixture
def reg(tmp_path):
    (tmp_path / 'ops').mkdir()
    for name in ('_common.sh', '_registry.sh'):
        shutil.copy(ROOT / 'ops' / name, tmp_path / 'ops' / name)
    git(tmp_path, 'init', '-q')
    (tmp_path / 'f').write_text('x')
    git(tmp_path, 'add', 'f')
    git(tmp_path, 'commit', '-q', '-m', 'one')
    (tmp_path / 'env').write_text('STUDIOOS_VERSION=0.28.1\n')
    (tmp_path / 'bin').mkdir()
    (tmp_path / 'bin/docker').write_text(FAKE_DOCKER)
    (tmp_path / 'bin/docker').chmod(0o755)
    return tmp_path


def prepare(root, version='0.29.0', image='ghcr.io/fictional/studioos-app', **env):
    head = git(root, 'rev-parse', 'HEAD')
    e = {**os.environ, **GIT, 'PATH': f'{root}/bin:{os.environ["PATH"]}', 'LAB_LOG': str(root / 'log'),
         'STUDIOOS_OPS_ENV_FILE': str(root / 'env'), 'STUDIOOS_REGISTRY_IMAGE': image,
         'FAKE_REVISION': head, 'FAKE_VERSION': version, 'FAKE_DIGEST': DIGEST, **env}
    return subprocess.run(['bash', '-c', 'source ops/_common.sh; source ops/_registry.sh; registry_prepare_image "$1"', 'ops/x.sh', version],
                          cwd=root, env=e, capture_output=True, text=True)


def calls(root):
    return (root / 'log').read_text().splitlines() if (root / 'log').exists() else []


def test_the_right_image_is_downloaded_checked_and_named_for_compose(reg):
    r = prepare(reg)
    assert r.returncode == 0, r.stdout + r.stderr
    assert calls(reg)[0] == 'docker pull ghcr.io/fictional/studioos-app:0.29.0'
    assert 'docker tag ghcr.io/fictional/studioos-app:0.29.0 studioos-app:0.29.0' in calls(reg)
    assert (reg / '.registry-digest-0.29.0').read_text().strip() == DIGEST
    assert 'sha256:' + 'd' * 64 in r.stdout


def test_an_image_from_other_files_is_refused_and_not_named(reg):
    r = prepare(reg, FAKE_REVISION='0' * 40)
    assert r.returncode != 0 and 'not built from the files in this folder' in r.stderr
    assert not any(c.startswith('docker tag') for c in calls(reg)) and not (reg / '.registry-digest-0.29.0').exists()


def test_an_image_for_another_version_is_refused(reg):
    r = prepare(reg, FAKE_VERSION='0.28.9')
    assert r.returncode != 0 and 'is for version 0.28.9, not 0.29.0' in r.stderr
    assert not any(c.startswith('docker tag') for c in calls(reg))


def test_an_image_with_no_labels_is_refused(reg):
    r = prepare(reg, FAKE_REVISION='')
    assert r.returncode != 0 and 'not built from the files in this folder' in r.stderr


def test_a_download_that_fails_says_how_to_sign_in(reg):
    r = prepare(reg, FAKE_PULL_FAILS='1')
    assert r.returncode != 0 and 'docker login ghcr.io' in r.stderr and 'Nothing was changed' in r.stderr
    assert not any(c.startswith('docker tag') for c in calls(reg))


@pytest.mark.parametrize('image', ['', 'https://ghcr.io/x/y', 'GHCR.io/Owner/App', 'ghcr.io/x/y z', 'ghcr.io/x/y;rm', 'ghcr.io/x/y:latest', 'justaname'])
def test_odd_image_names_are_refused(reg, image):
    r = prepare(reg, image=image)
    assert r.returncode != 0 and 'STUDIOOS_REGISTRY_IMAGE' in r.stderr and calls(reg) == []


@pytest.mark.parametrize('version', ['latest', '1.2', '1.2.3-rc1', '../1.2.3', '1.2.3 '])
def test_odd_versions_are_refused(reg, version):
    r = prepare(reg, version=version)
    assert r.returncode != 0 and calls(reg) == []


# ---- ops/upgrade.sh: the published image replaces the build only for the test copy, only when asked ------------------

def test_upgrade_uses_the_published_image_for_the_test_copy_instead_of_building(tmp_path):
    root = exact_image_lab(tmp_path)
    (root / 'ops/_registry.sh').write_text('registry_prepare_image(){ log "registry $*"; printf "%s" "$TASK_BUILD_ID" > image-current; }\n')
    r = subprocess.run(['bash', 'ops/upgrade.sh', '--test'], cwd=root, capture_output=True, text=True,
                       env={**os.environ, 'TASK_BUILD_ID': A, 'TASK_OLD_ID': B, 'TASK_WRONG_ID': C, 'TASK_WRONG_RUNNING': 'no',
                            'STUDIOOS_UPDATE_SOURCE': 'registry'})
    assert r.returncode == 0, r.stdout + r.stderr
    log = (root / 'operations').read_text()
    assert 'registry 0.16.11' in log and 'docker build' not in log
    assert (root / '.upgrade-tested-image-0.16.11').read_text().strip().endswith(A)   # the same exact-image proof as before


def test_upgrade_still_builds_by_default_and_never_downloads_for_the_live_copy(tmp_path):
    root = exact_image_lab(tmp_path)
    (root / 'ops/_registry.sh').write_text('registry_prepare_image(){ log "registry $*"; }\n')
    assert invoke(root, 'test').returncode == 0
    log = (root / 'operations').read_text()
    assert 'docker build' in log and 'registry' not in log
    live = subprocess.run(['bash', 'ops/upgrade.sh'], cwd=root, capture_output=True, text=True,
                          env={**os.environ, 'TASK_BUILD_ID': A, 'TASK_OLD_ID': B, 'TASK_WRONG_ID': C, 'TASK_WRONG_RUNNING': 'no',
                               'STUDIOOS_UPDATE_SOURCE': 'registry'})
    assert live.returncode == 0, live.stdout + live.stderr
    assert 'registry' not in (root / 'operations').read_text()


# ---- the double-click wrapper (iMac) ----------------------------------------------------------------------------------

COMMAND = ROOT / 'ops/one-click/Update StudioOS.command'


def wrapper(tmp_path, conf_text=None, ssh_code=0):
    (tmp_path / 'bin').mkdir(exist_ok=True)
    (tmp_path / 'bin/ssh').write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$@" > "{tmp_path}/ssh-args"\nexit {ssh_code}\n')
    (tmp_path / 'bin/ssh').chmod(0o755)
    conf = tmp_path / 'conf'
    if conf_text is not None:
        conf.write_text(conf_text)
    r = subprocess.run(['bash', str(COMMAND)], capture_output=True, text=True,
                       env={**os.environ, 'PATH': f'{tmp_path}/bin:{os.environ["PATH"]}', 'STUDIOOS_UPDATE_CONF': str(conf), 'STUDIOOS_NO_PAUSE': 'yes'})
    args = (tmp_path / 'ssh-args').read_text().splitlines() if (tmp_path / 'ssh-args').exists() else []
    return r, args


GOOD = 'NAS_HOST=nas.example.test\nNAS_USER=fictional_admin\nNAS_DIR=/pool/studioos\n'


def test_the_wrapper_only_connects_and_runs_the_update_on_the_nas(tmp_path):
    r, args = wrapper(tmp_path, GOOD)
    assert r.returncode == 0, r.stdout + r.stderr
    assert args == ['-t', 'fictional_admin@nas.example.test', "cd '/pool/studioos' && ops/update.sh"]


def test_the_wrapper_passes_a_failure_back(tmp_path):
    r, _ = wrapper(tmp_path, GOOD, ssh_code=7)
    assert r.returncode == 7 and 'update stopped' in r.stdout


@pytest.mark.parametrize('conf', [
    None,
    'NAS_HOST=nas.example.test\nNAS_USER=a\n',
    'NAS_HOST=nas;reboot\nNAS_USER=a\nNAS_DIR=/pool/studioos\n',
    'NAS_HOST=nas.example.test\nNAS_USER=a b\nNAS_DIR=/pool/studioos\n',
    "NAS_HOST=nas.example.test\nNAS_USER=a\nNAS_DIR=/pool/x'; rm -rf /; '\n",
    'NAS_HOST=nas.example.test\nNAS_USER=a\nNAS_DIR=relative/path\n',
])
def test_the_wrapper_refuses_missing_or_odd_settings_without_connecting(tmp_path, conf):
    r, args = wrapper(tmp_path, conf)
    assert r.returncode != 0 and 'STOPPED' in r.stderr and args == []


def test_the_wrapper_never_runs_what_the_settings_file_says(tmp_path):
    marker = tmp_path / 'ran'
    r, _ = wrapper(tmp_path, GOOD + f'touch {marker}\nNAS_EXTRA=$(touch {marker})\n')
    assert not marker.exists()


def test_the_windows_wrapper_is_a_plain_text_file_with_windows_line_endings():
    raw = (ROOT / 'ops/one-click/Update StudioOS.bat').read_bytes()
    assert b'\r\n' in raw and b'\n' not in raw.replace(b'\r\n', b'')
    text = raw.decode()
    assert 'ops/update.sh' in text and 'ssh -t' in text
    assert 'curl' not in text and 'powershell' not in text.lower() and 'password' not in text.lower().replace('no passwords', '')


# ---- the release workflow file ---------------------------------------------------------------------------------------

def test_the_release_workflow_runs_only_for_version_tags_and_only_publishes_private_versioned_images():
    text = (ROOT / '.github/workflows/release-image.yml').read_text()
    code = re.sub(r'(?m)^\s*#.*$', '', text)
    # the only trigger is a push of a tag like v0.29.0
    assert re.search(r"(?m)^on:\n  push:\n    tags: \['v\[0-9\]\+\.\[0-9\]\+\.\[0-9\]\+'\]\n", code)
    assert len(re.findall(r'(?m)^on:', code)) == 1
    assert 'latest' not in code.replace('no "latest"', '')
    for other in ('pull_request', 'workflow_dispatch', 'schedule', 'branches:'):
        assert other not in code
    # contents: write is only for attaching the image file to the release; the workflow never pushes code
    perms = re.search(r'(?m)^permissions:\n((?:  .+\n)+)', code).group(1)
    assert {l.split(':')[0].strip(): l.split(':')[1].split()[0] for l in perms.splitlines()} == {
        'contents': 'write', 'packages': 'write', 'actions': 'read'}


def test_the_release_workflow_checks_the_tag_the_tests_and_never_overwrites():
    text = (ROOT / '.github/workflows/release-image.yml').read_text()
    assert 'does not match VERSION' in text                                      # tag must equal the VERSION file
    assert '--workflow ci.yml --commit "$GITHUB_SHA" --status success' in text    # only a commit whose checks passed
    assert 'imagetools inspect "$IMAGE:$VERSION"' in text and 'never overwritten' in text
    assert 'org.opencontainers.image.revision=${{ github.sha }}' in text          # what ops/_registry.sh verifies
    assert 'org.opencontainers.image.version=${{ env.VERSION }}' in text
    assert 'password: ${{ secrets.GITHUB_TOKEN }}' in text                        # no other secret is used


def test_the_registry_labels_the_script_checks_are_the_ones_the_workflow_sets():
    script = (ROOT / 'ops/_registry.sh').read_text()
    flow = (ROOT / '.github/workflows/release-image.yml').read_text()
    for label in ('org.opencontainers.image.revision', 'org.opencontainers.image.version'):
        assert label in script and label in flow


def test_the_release_workflow_attaches_the_image_file_without_replacing_anything():
    text = (ROOT / '.github/workflows/release-image.yml').read_text()
    assert 'docker save "studioos-app:$VERSION" -o "studioos-app-$VERSION.tar"' in text
    assert 'sha256sum "studioos-app-$VERSION.tar"' in text
    assert 'gh release upload "$GITHUB_REF_NAME" "studioos-app-$VERSION.tar"' in text
    assert '--clobber' not in re.sub(r'#.*', '', text).replace('No --clobber', '')     # a published file is never replaced
    assert 'git push' not in text and 'git commit' not in text
