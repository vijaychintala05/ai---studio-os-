"""Verify deterministic CI test sharding never drops or duplicates any test."""
from pathlib import Path
from types import SimpleNamespace
import pytest

from tests.conftest import select_shard_items

ROOT = Path(__file__).resolve().parent.parent


def _fake_items(spec: dict[str, int]):
    items = []
    for filename, count in spec.items():
        for i in range(count):
            items.append(SimpleNamespace(nodeid=f'tests/{filename}::test_{i}'))
    return items


@pytest.mark.parametrize('total_shards', [1, 2, 4, 7])
def test_sharding_is_an_exact_balanced_partition(total_shards):
    items = _fake_items({
        'test_big_a.py': 40,
        'test_big_b.py': 35,
        'test_med_a.py': 18,
        'test_med_b.py': 15,
        'test_med_c.py': 12,
        'test_small_a.py': 4,
        'test_small_b.py': 3,
        'test_small_c.py': 2,
        'test_tiny.py': 1,
    })
    seen = []
    file_to_shard = {}
    for shard in range(1, total_shards + 1):
        selected, deselected = select_shard_items(items, shard, total_shards)
        assert len(selected) + len(deselected) == len(items)
        for item in selected:
            seen.append(item.nodeid)
            fname = item.nodeid.split('::', 1)[0]
            if fname in file_to_shard:
                assert file_to_shard[fname] == shard
            else:
                file_to_shard[fname] = shard

    # Every single test runs in exactly one shard.
    assert sorted(seen) == sorted(item.nodeid for item in items)
    assert len(seen) == len(set(seen)) == len(items)


def test_sharding_rejects_invalid_shard_arguments():
    items = _fake_items({'test_a.py': 3})
    for bad_shard, bad_total in [(0, 4), (5, 4), (1, 0), (-1, 2)]:
        with pytest.raises(ValueError):
            select_shard_items(items, bad_shard, bad_total)


def test_ci_workflow_runs_all_declared_shards():
    ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
    # SQLite runs 4 shards, PostgreSQL 8: the matrix list, the shard count and the job name agree.
    assert "STUDIOOS_TEST_SHARDS: '4'" in ci
    assert 'shard: [1, 2, 3, 4]\n' in ci
    assert 'SQLite ${{ matrix.shard }}/4' in ci
    assert "STUDIOOS_TEST_SHARDS: '8'" in ci
    assert 'shard: [1, 2, 3, 4, 5, 6, 7, 8]' in ci
    assert 'PostgreSQL 16 ${{ matrix.shard }}/8' in ci
    assert 'ALTER SYSTEM SET fsync = off' in ci
    assert 'tests-postgres-migrations:' in ci


def test_weights_balance_shards_by_time_not_test_count():
    # One slow file (few tests, long setup) must not share a shard with another heavy file.
    items = _fake_items({'slow.py': 5, 'a.py': 50, 'b.py': 50, 'c.py': 50})
    weights = {'tests/slow.py': 400.0, 'tests/a.py': 100.0, 'tests/b.py': 100.0, 'tests/c.py': 100.0}
    shard_of = {}
    for shard in (1, 2):
        selected, _ = select_shard_items(items, shard, 2, weights)
        for item in selected:
            shard_of[item.nodeid.split('::', 1)[0]] = shard
    assert shard_of['tests/slow.py'] != shard_of['tests/a.py']
    assert shard_of['tests/a.py'] == shard_of['tests/b.py'] == shard_of['tests/c.py']


def test_files_without_a_measurement_still_run_exactly_once():
    items = _fake_items({'known.py': 10, 'brand_new.py': 7})
    seen = []
    for shard in (1, 2, 3):
        selected, _ = select_shard_items(items, shard, 3, {'tests/known.py': 30.0})
        seen += [i.nodeid for i in selected]
    assert sorted(seen) == sorted(i.nodeid for i in items)


def test_the_committed_weights_file_is_readable():
    from tests.conftest import load_shard_weights
    weights = load_shard_weights()
    assert all(isinstance(k, str) and v > 0 for k, v in weights.items())


def test_ci_uses_the_fast_database_reset_with_a_full_rebuild_safety_net():
    ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text(encoding='utf-8')
    # Both test suites switch the fast reset on for pull requests...
    assert ci.count('STUDIOOS_TEST_FAST_RESET:') == 2
    # ...and the weekly run and the manual "full rebuild" option turn it off.
    assert "github.event_name == 'schedule' || inputs.full_rebuild" in ci
    assert 'cron:' in ci and 'workflow_dispatch:' in ci
