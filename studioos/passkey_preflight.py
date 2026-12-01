"""Owner command: is everyone ready for passwords to be switched off?

  python -m studioos.passkey_preflight [--scope staff|clients|all]

Prints each person who would be locked out. Exit code 0 means nobody would be; 1 means someone would. It changes nothing.
"""
from __future__ import annotations

import argparse
import sys

from .passkey_readiness import CLIENT_NEEDS, STAFF_NEEDS, problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Check that everyone has the passkeys needed before passwords are switched off.')
    parser.add_argument('--scope', choices=('staff', 'clients', 'all'), default='all')
    args = parser.parse_args(argv)
    bad = 0
    for scope, needs in (('staff', STAFF_NEEDS), ('clients', CLIENT_NEEDS)):
        if args.scope not in (scope, 'all'):
            continue
        found = problems(scope)
        bad += len(found)
        print(f'{scope.capitalize()} (each needs {needs} passkey(s)): ' + ('everyone is ready' if not found else f'{len(found)} not ready'))
        for line in found:
            print(' -', line)
    print('Ready to switch passwords off.' if not bad else 'NOT ready: give the people above a sign-in link first.')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
