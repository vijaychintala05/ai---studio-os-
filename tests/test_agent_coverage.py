"""Every table is sorted into what Sensy can read, never reads, or cannot read yet."""
from __future__ import annotations

from collections import Counter

from studioos import agent_screens
from studioos.db import Base
from studioos.main import app  # noqa: F401  (registers every model)
from tests import agent_coverage as cover


def _listed():
    return (cover.COPY + [t for v in cover.SCREEN.values() for t in v.split()]
            + [t for v in cover.NEVER.values() for t in v] + cover.NOT_YET)


def test_every_table_is_sorted_exactly_once():
    listed = Counter(_listed())
    assert not [t for t, n in listed.items() if n > 1], 'listed twice'
    assert sorted(set(Base.metadata.tables) - set(listed)) == [], 'add new tables to tests/agent_coverage.py'
    assert sorted(set(listed) - set(Base.metadata.tables)) == [], 'no longer a table'


def test_screen_entries_name_real_screens():
    assert set(cover.SCREEN) <= set(agent_screens.SCREENS)
