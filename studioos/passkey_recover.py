"""Owner command: print a one-time sign-in link for anyone, including the Admin, when no one can sign in.

  python -m studioos.passkey_recover --user NAME [--reason "why"] [--purpose recovery|first_passkey]

Needs shell access to the server, which is why it is safe: the web screens never offer this for the owner account.
Needs STUDIOOS_WEBAUTHN_RP_ID and STUDIOOS_WEBAUTHN_ORIGINS to be set. A recovery link removes the person's old passkeys
and signs them out everywhere when it is used. It prints only the link, no passwords or keys. See PASSKEY_PLAN.md.
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from .db import SessionLocal, User


def make_link(username: str, reason: str, purpose: str) -> str:
    from fastapi import HTTPException
    from .passkey_enrol_routes import issue_link, link_url
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        if not user:
            raise SystemExit(f'No account named {username}.')
        if not user.active:
            raise SystemExit('That account is switched off. Reactivate it first.')
        try:
            link_url('x')       # fails early, in plain words, if passkeys are not set up
        except HTTPException as error:
            raise SystemExit(error.detail)
        token, _expires = issue_link(db, user, purpose, reason or 'Created with the server command', 'server-command')
        db.commit()
        return link_url(token)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description='Print a one-time passkey sign-in link.')
    parser.add_argument('--user', required=True)
    parser.add_argument('--reason', default='')
    parser.add_argument('--purpose', choices=('recovery', 'first_passkey'), default='recovery')
    args = parser.parse_args(argv)
    print(make_link(args.user, args.reason, args.purpose))
    print('This link works once and expires in 24 hours. Open it on the device that should get the passkey.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
