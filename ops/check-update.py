"""Tell the NAS (or you) when a newer approved StudioOS release exists. It only ever REPORTS.

  python ops/check-update.py compose.minisforum-test.yaml
  python ops/check-update.py --running 0.30.0
  add --repo owner/name   (default: vijaychintala05/ai---studio-os-)

What it does:
  1. Reads the version the Compose file runs (the tag on its `studioos-app:<version>` image line),
     or takes it from --running.
  2. Asks GitHub for the release tags (vX.Y.Z) of the repository and finds the newest one.
  3. Prints one plain sentence, and exits 0 when the check worked.

What it never does: change any file, pull or start any image, restart anything, or touch the database.
A person still downloads the release file and updates (see RUNBOOK.md "Updating on the MinisCloud NAS").

Private repository: set the environment variable STUDIOOS_UPDATE_TOKEN to a read-only GitHub token.
The token is never printed. Uses only Python's standard library.

Exit codes: 0 = checked (newer version printed, or "up to date"), 1 = could not check, 2 = bad input.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_REPO = 'vijaychintala05/ai---studio-os-'
TAG_NAME = re.compile(r'^v(\d+)\.(\d+)\.(\d+)$')
VERSION = re.compile(r'^\d+\.\d+\.\d+$')
IMAGE_TAG = re.compile(r'^\s*image:\s*["\']?(?:[a-z0-9._:-]+/)*studioos-app:(\d+\.\d+\.\d+)["\']?\s*(?:#.*)?$', re.M)
REPO = re.compile(r'^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$')
API = 'https://api.github.com/repos/{repo}/releases?per_page=100'


def parse_version(text: str) -> tuple[int, int, int] | None:
    """'0.31.0' or 'v0.31.0' -> (0, 31, 0); anything else -> None."""
    text = text.strip()
    if text.startswith('v'):
        text = text[1:]
    if not VERSION.match(text):
        return None
    major, minor, patch = (int(p) for p in text.split('.'))
    return major, minor, patch


def running_version_from_compose(text: str) -> str | None:
    """The version of the first studioos-app image line, or None if there is none."""
    m = IMAGE_TAG.search(text)
    return m.group(1) if m else None


def newest_release(tag_names: list[str]) -> str | None:
    """The highest vX.Y.Z tag as '0.31.0'. Other tags (betas, names) are ignored."""
    best = None
    best_text = None
    for name in tag_names:
        m = TAG_NAME.match(name)
        if not m:
            continue
        key = tuple(int(p) for p in m.groups())
        if best is None or key > best:
            best = key
            best_text = '.'.join(m.groups())
    return best_text


def compare(running: str, latest: str | None) -> str:
    """Plain-English result for the person."""
    if latest is None:
        return 'No approved release was found yet.'
    run_key = parse_version(running)
    new_key = parse_version(latest)
    if run_key is None or new_key is None:
        return f'Could not compare versions (running {running}, newest {latest}).'
    if new_key > run_key:
        return (f'Version {latest} is available (you are running {running}). '
                f'Download studioos-app-{latest}.tar from the GitHub release page, then follow '
                'the "Updating on the MinisCloud NAS" steps in RUNBOOK.md. Back up first.')
    return f'You are up to date (running {running}, newest approved release {latest}).'


def fetch_tag_names(repo: str, token: str = '', opener=None) -> list[str]:
    """Release tag names from GitHub. Raises OSError on any network or API failure."""
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'studioos-update-check'}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    request = urllib.request.Request(API.format(repo=repo), headers=headers)
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(request, timeout=20) as response:
            releases = json.loads(response.read().decode('utf-8'))
    except (urllib.error.URLError, ValueError) as error:
        raise OSError(f'GitHub did not answer ({type(error).__name__}).') from None
    if not isinstance(releases, list):
        raise OSError('GitHub answered with something other than a release list.')
    return [str(r.get('tag_name', '')) for r in releases if isinstance(r, dict) and not r.get('draft')]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Check whether a newer StudioOS release exists. Never changes anything.')
    parser.add_argument('compose_file', nargs='?', default='')
    parser.add_argument('--running', default='')
    parser.add_argument('--repo', default=DEFAULT_REPO)
    args = parser.parse_args(argv)

    if not REPO.match(args.repo):
        print('STOPPED: --repo must look like owner/name.', file=sys.stderr)
        return 2
    running = args.running.strip()
    if running.lower().startswith('v'):
        running = running[1:]
    if running and not VERSION.match(running):
        print(f'STOPPED: "{args.running}" is not a version such as 0.30.0.', file=sys.stderr)
        return 2
    if not running:
        if not args.compose_file:
            print('STOPPED: give a Compose file or --running <version>.', file=sys.stderr)
            return 2
        path = Path(args.compose_file)
        if not path.is_file():
            print('STOPPED: the Compose file was not found.', file=sys.stderr)
            return 2
        running = running_version_from_compose(path.read_text(encoding='utf-8', errors='replace')) or ''
        if not running:
            print('STOPPED: no studioos-app image line with a version was found in the Compose file.', file=sys.stderr)
            return 2

    try:
        tags = fetch_tag_names(args.repo, os.environ.get('STUDIOOS_UPDATE_TOKEN', ''))
    except OSError as error:
        print(f'Could not check for updates: {error} Try again later. Nothing was changed.', file=sys.stderr)
        return 1
    print(compare(running, newest_release(tags)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
