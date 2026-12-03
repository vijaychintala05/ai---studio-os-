"""Change the StudioOS version in a Compose file, and nothing else. For the MinisCloud "paste the Compose file" way of updating.

  python ops/set-compose-version.py compose.minisforum-test.yaml 0.29.0
      writes compose.minisforum-test.new.yaml next to it, with every `image: studioos-app:<old>` line set to `studioos-app:0.29.0`
  add --in-place   to change the file itself (the old one is kept as <name>.bak)
  add --registry ghcr.io/<owner>/studioos-app   to download the image from the private registry instead of importing a file
                   (also changes `pull_policy: never` to `pull_policy: missing`; only if your NAS can sign in to the registry)

Only the image lines (and, with --registry, the pull_policy lines) are touched. The file's contents, which hold your passwords and
keys, are never printed. Line endings (Windows or Linux) are kept. Uses only Python's standard library.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

TAG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
REGISTRY = re.compile(r'^[a-z0-9]+([._-][a-z0-9]+)*(:[0-9]+)?(/[a-z0-9]+([._-][a-z0-9]+)*)+$')
IMAGE_LINE = re.compile(r'^(?P<lead>\s*image:\s*)(?P<q>["\']?)(?:[a-z0-9._:-]+/)*studioos-app:(?P<tag>[A-Za-z0-9._-]+)(?P=q)(?P<tail>\s*(?:#.*)?)$')
POLICY_LINE = re.compile(r'^(?P<lead>\s*pull_policy:\s*)(?P<q>["\']?)never(?P=q)(?P<tail>\s*(?:#.*)?)$')
PLACEHOLDER = re.compile(r'CHANGE_ME|PASTE_[A-Z_]+|your-key-here', re.I)


def convert(text: str, version: str, registry: str = '') -> tuple[str, int, int, list[str]]:
    """-> (new text, image lines changed, pull_policy lines changed, the old versions seen). Everything else is kept byte for byte."""
    out, images, policies, old = [], 0, 0, []
    for line in text.splitlines(keepends=True):
        body = line.rstrip('\r\n')
        ending = line[len(body):]
        m = IMAGE_LINE.match(body)
        if m:
            name = f'{registry}:{version}' if registry else f'studioos-app:{version}'
            body = f"{m['lead']}{m['q']}{name}{m['q']}{m['tail']}"
            images += 1
            old.append(m['tag'])
        elif registry:
            p = POLICY_LINE.match(body)
            if p:
                body = f"{p['lead']}{p['q']}missing{p['q']}{p['tail']}"
                policies += 1
        out.append(body + ending)
    return ''.join(out), images, policies, old


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Set the StudioOS version in a Compose file.')
    parser.add_argument('compose_file')
    parser.add_argument('version')
    parser.add_argument('--in-place', action='store_true')
    parser.add_argument('--registry', default='')
    args = parser.parse_args(argv)
    if not TAG.match(args.version) or args.version.lower() == 'latest':
        print(f'STOPPED: "{args.version}" is not a version number such as 0.29.0 (and "latest" is never used).', file=sys.stderr)
        return 2
    if args.registry and not REGISTRY.match(args.registry):
        print('STOPPED: --registry must look like ghcr.io/owner/studioos-app (lower case, no https://, no :tag).', file=sys.stderr)
        return 2
    path = Path(args.compose_file)
    if not path.is_file():
        print(f'STOPPED: the file {path} does not exist.', file=sys.stderr)
        return 2
    with open(path, encoding='utf-8', newline='') as f:
        text = f.read()
    new, images, policies, old = convert(text, args.version, args.registry)
    if images == 0:
        print('STOPPED: no "image: studioos-app:..." line was found, so nothing was changed. Is this the right file?', file=sys.stderr)
        return 1
    target = path if args.in_place else path.with_name(path.stem + '.new' + path.suffix)
    if args.in_place:
        shutil.copy2(path, path.with_name(path.name + '.bak'))
    with open(target, 'w', encoding='utf-8', newline='') as f:
        f.write(new)
    print(f'{images} image line(s) set to version {args.version} (they were: {", ".join(sorted(set(old)))}).')
    if policies:
        print(f'{policies} pull_policy line(s) changed from never to missing.')
    if images == 1:
        print('WARNING: only one image line was found. StudioOS needs the app AND the backup service on the same version.')
    if set(old) == {args.version} and not args.registry:
        print('Note: the file already used this version.')
    if PLACEHOLDER.search(new):
        print('WARNING: the file still contains placeholder text such as CHANGE_ME. Fill in your real values before using it.')
    print(f'Written to {target}. Nothing else in the file was changed, and its contents were not shown.')
    if args.in_place:
        print(f'The previous file is kept as {path.name}.bak')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
