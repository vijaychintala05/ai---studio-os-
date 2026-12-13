"""Books and finance screens must default to the local day, not the UTC day.

In India the UTC date is still yesterday until 5:30 AM, so a default built
from toISOString() showed last month on the 1st and yesterday's date.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
NODE = shutil.which('node')

# 2026-12-01 02:00 in India is still 2026-11-30 in UTC.
FAKE_NOW = '2026-11-30T20:30:00Z'


def _run(script: str) -> str:
    env = {**os.environ, 'TZ': 'Asia/Kolkata'}
    res = subprocess.run([NODE, '-e', script], capture_output=True, text=True, env=env, timeout=60)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


def _app_helpers() -> str:
    src = (STATIC / 'app.js').read_text()
    parts = [re.search(r'function localTodayIso\(\)\{.*?\}\n', src, re.S).group(0),
             re.search(r'function localMonthIso\(\)\{.*?\}\n', src, re.S).group(0)]
    return ''.join(parts)


HARNESS = """
const fs = require('fs');
const vm = require('vm');
const Real = Date;
class FakeDate extends Real {
  constructor(...a) { if (a.length) super(...a); else super(%(now)s); }
  static now() { return new Real(%(now)s).getTime(); }
}
function ctxWith(extra) {
  return Object.assign({
    Date: FakeDate,
    state: { gk: { ui: {} } },
    document: { addEventListener: () => {}, querySelectorAll: () => [] },
    render: () => {}, esc: (s) => String(s ?? ''),
  }, extra || {});
}
const helpers = %(helpers)s;
"""


@pytest.mark.skipif(NODE is None, reason='node is not installed')
def test_reports_default_to_the_local_month_and_day():
    script = HARNESS % {'now': json.dumps(FAKE_NOW), 'helpers': json.dumps(_app_helpers())} + """
const ctx = ctxWith();
vm.runInNewContext(helpers + fs.readFileSync(%s, 'utf8') + `;
  globalThis.out = [state.rp.month, rpDateRangePreset('this_fy')[1]].join(' ');
`, ctx);
console.log(ctx.out);
""" % json.dumps(str(STATIC / 'reports.js'))
    assert _run(script) == '2026-12 2026-12-01'


@pytest.mark.skipif(NODE is None, reason='node is not installed')
def test_reports_still_work_without_the_app_helpers():
    script = HARNESS % {'now': json.dumps(FAKE_NOW), 'helpers': json.dumps('')} + """
const ctx = ctxWith();
vm.runInNewContext(fs.readFileSync(%s, 'utf8') + `;
  globalThis.out = /^[0-9]{4}-[0-9]{2}$/.test(state.rp.month) && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(rpDateRangePreset('this_fy')[1]);
`, ctx);
console.log(ctx.out);
""" % json.dumps(str(STATIC / 'reports.js'))
    assert _run(script) == 'true'


def test_other_finance_defaults_use_the_local_day():
    taxrules = (STATIC / 'taxrules.js').read_text()
    assert "const today = (typeof localTodayIso === 'function' ? localTodayIso()" in taxrules
    universal = (STATIC / 'universal.js').read_text()
    close = universal[universal.index("action==='finance-close-period'"):][:600]
    assert "localMonthIso()" in close
    reports = (STATIC / 'reports.js').read_text()
    first_draft = reports[reports.index('First draft date'):][:300]
    assert 'localTodayIso()' in first_draft
    period = (STATIC / 'period.js').read_text()
    default_month = period[period.index('function pcDefaultMonth'):][:400]
    assert 'toISOString' not in default_month
