"""A person's name as a reviewer should read it. Two people may share a name; the sign-in name then tells them apart."""
from collections import Counter

from sqlalchemy import select

from .db import User


def person_names(db) -> dict[int, str]:
    """User id to the name shown to staff; "Name (username)" only where another account has the same name."""
    users = [(u.id, (u.display_name or u.username).strip(), u.username) for u in db.scalars(select(User))]
    shared = Counter(name.casefold() for _, name, _ in users)
    return {i: f'{name} ({username})' if shared[name.casefold()] > 1 else name for i, name, username in users}
