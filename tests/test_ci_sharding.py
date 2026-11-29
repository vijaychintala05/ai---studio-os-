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
    assert "STUDIOOS_TEST_SHARDS: '2'" in ci
    assert 'shard: [1, 2]' in ci
    assert "STUDIOOS_TEST_SHARDS: '4'" in ci
    assert 'shard: [1, 2, 3, 4]' in ci
    assert 'ALTER SYSTEM SET fsync = off' in ci
    assert 'tests-postgres-migrations:' in ci
