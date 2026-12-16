"""Refresh tests/shard_weights.json from pytest JUnit XML files.

CI uploads one JUnit file per shard (artifact "junit-<job>-<shard>"). Download them and run:

    python tests/update_shard_weights.py junit-*.xml

The result is the total seconds each test file took (setup + call + teardown). The sharding in
tests/conftest.py uses it to give every CI shard about the same run time. The numbers only need to
be roughly right; refresh them when the shards drift apart by more than a few minutes.
"""
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path(__file__).resolve().parent / 'shard_weights.json'


def file_seconds(xml_paths):
    totals: dict[str, float] = {}
    for path in xml_paths:
        for case in ET.parse(path).getroot().iter('testcase'):
            classname = case.get('classname') or ''
            # classname is "tests.test_x" or "tests.test_x.TestClass"; the file is the first two parts.
            parts = classname.split('.')
            if len(parts) >= 2 and parts[0] == 'tests':
                # Directories (tests/chat_eval/test_replay.py) show up as extra dotted parts.
                for cut in range(len(parts), 1, -1):
                    candidate = Path(*parts[:cut]).with_suffix('.py')
                    if (OUT.parent.parent / candidate).is_file():
                        key = candidate.as_posix()
                        break
                else:
                    continue
                totals[key] = totals.get(key, 0.0) + float(case.get('time') or 0)
    return {k: round(v, 1) for k, v in sorted(totals.items()) if v > 0}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    weights = file_seconds(sys.argv[1:])
    OUT.write_text(json.dumps(weights, indent=0, sort_keys=True) + '\n', encoding='utf-8')
    print(f'{len(weights)} files, {sum(weights.values()):.0f} seconds total -> {OUT}')
