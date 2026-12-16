"""The fast test-database reset (tests/db_reset.py) must hand every test the same fresh state
as a full rebuild, and must fall back to the full rebuild if anything goes wrong."""
import pytest
from sqlalchemy import create_engine, text

from tests.db_reset import DatabaseResetter


class Fixture:
    """A throwaway SQLite file standing in for the test database. All data is fictional."""

    def __init__(self, tmp_path):
        self.engine = create_engine(f'sqlite:///{tmp_path / "t.db"}')
        self.builds = 0

    def rebuild(self):
        self.builds += 1
        with self.engine.begin() as conn:
            conn.execute(text('DROP TABLE IF EXISTS widgets'))
            conn.execute(text('CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT)'))
            conn.execute(text("INSERT INTO widgets (name) VALUES ('seed')"))

    def names(self):
        with self.engine.connect() as conn:
            return [r[0] for r in conn.execute(text('SELECT name FROM widgets ORDER BY id'))]

    def scribble(self):
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO widgets (name) VALUES ('left behind by a test')"))
            conn.execute(text("UPDATE widgets SET name = 'changed' WHERE name = 'seed'"))
            conn.execute(text('CREATE TABLE IF NOT EXISTS stray (x INTEGER)'))


@pytest.fixture
def fx(tmp_path, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TEST_FAST_RESET', '1')
    fixture = Fixture(tmp_path)
    resetter = DatabaseResetter(fixture.engine, fixture.rebuild)
    yield fixture, resetter
    resetter.close()


def test_every_reset_gives_back_the_freshly_built_state_without_rebuilding(fx):
    fixture, resetter = fx
    resetter.reset()
    assert fixture.builds == 1 and fixture.names() == ['seed']
    for _ in range(3):
        fixture.scribble()
        assert fixture.names() != ['seed']
        resetter.reset()
        assert fixture.names() == ['seed']
        with fixture.engine.connect() as conn:   # tables made by a test are gone too
            assert not conn.execute(text("SELECT name FROM sqlite_master WHERE name = 'stray'")).fetchall()
    assert fixture.builds == 1                   # the schema was built once, not every time


def test_with_the_switch_off_every_reset_is_a_full_rebuild(tmp_path, monkeypatch):
    monkeypatch.delenv('STUDIOOS_TEST_FAST_RESET', raising=False)
    fixture = Fixture(tmp_path)
    resetter = DatabaseResetter(fixture.engine, fixture.rebuild)
    for _ in range(3):
        resetter.reset()
    assert fixture.builds == 3 and fixture.names() == ['seed']


def test_a_different_environment_gets_its_own_snapshot(fx, monkeypatch):
    fixture, resetter = fx
    resetter.reset()
    monkeypatch.setenv('STUDIOOS_SOMETHING_THE_MIGRATIONS_READ', 'other')
    resetter.reset()
    assert fixture.builds == 2                   # built again, because the settings differ
    resetter.reset()
    assert fixture.builds == 2                   # then reused


def test_a_broken_snapshot_falls_back_to_the_full_rebuild(fx):
    fixture, resetter = fx
    resetter.reset()
    for snap in resetter.snapshots.values():
        snap.unlink()                            # simulate the snapshot going missing
    fixture.scribble()
    with pytest.warns(UserWarning, match='Fast test-database reset turned off'):
        resetter.reset()
    assert fixture.names() == ['seed'] and fixture.builds == 2
    resetter.reset()                             # stays on the safe path afterwards
    assert fixture.builds == 3


def test_close_removes_the_snapshot_files(fx):
    fixture, resetter = fx
    resetter.reset()
    files = list(resetter.snapshots.values())
    assert all(f.exists() for f in files)
    resetter.close()
    assert not any(f.exists() for f in files)
