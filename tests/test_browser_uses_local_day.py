"""Screens build "today" and "this month" from the user's own day, not the UTC day.

In India the UTC day is still yesterday until 5:30 AM. Built with toISOString(), the task filter left
yesterday's tasks out of "Overdue", the timeline marked the wrong day, and date and month boxes
started on yesterday or last month. Fictional data only."""
import json
import os
import re
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'

# 00:30 on 11 Jun 2030 in India is still 10 Jun 2030 in UTC.
FAKE_DATE = """
const RealDate = Date;
globalThis.Date = class extends RealDate {
  constructor(...a) { if (a.length) super(...a); else super('2030-06-10T19:00:00Z'); }
  static now() { return new RealDate('2030-06-10T19:00:00Z').getTime(); }
};
"""


def _fn(path, name):
    src = (STATIC / path).read_text(encoding='utf-8')
    m = re.search(r'function ' + name + r'\([\s\S]*?\n\}', src) or re.search(r'function ' + name + r'\(\).*', src)
    assert m, name
    return m.group(0)


def _node(script):
    env = {**os.environ, 'TZ': 'Asia/Kolkata'}
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True, env=env)
    return json.loads(out.stdout.strip())


def test_the_overdue_filter_counts_from_the_users_own_day():
    script = FAKE_DATE + _fn('app.js', 'localTodayIso') + '\n' + _fn('overlays.js', 'filterTaskRows') + """
    const tasks = [
      {id: 1, title: 'Fictional measure', status: 'open', due_date: '2030-06-10'},
      {id: 2, title: 'Fictional handover', status: 'open', due_date: '2030-06-11'},
    ];
    const f = {status: 'all', mine: false, sort: 'due'};
    console.log(JSON.stringify({
      today: localTodayIso(),
      overdue: filterTaskRows(tasks, {...f, due: 'overdue'}, new Set()).map(t => t.id),
      next7: filterTaskRows(tasks, {...f, due: 'next7'}, new Set()).map(t => t.id),
    }));
    """
    res = _node(script)
    assert res['today'] == '2030-06-11'
    assert res['overdue'] == [1]
    assert res['next7'] == [2]


def test_no_screen_builds_today_or_this_month_from_the_utc_day():
    """A date box or a "today" built with toISOString() starts on the UTC day. Use localTodayIso() or localMonthIso(),
    with the UTC day only as a fallback for a script that runs without app.js."""
    bad = re.compile(r"new Date\(\)\.toISOString\(\)\.slice\(0, ?(7|10)\)")
    found = []
    for path in sorted(STATIC.glob('*.js')):
        for n, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            if 'typeof localTodayIso' in line or 'typeof localMonthIso' in line:
                continue   # a fallback for a script run without app.js, which uses the local helper first
            if bad.search(line):
                found.append(f'{path.name}:{n}')
    assert found == [], found
