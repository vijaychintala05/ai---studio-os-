"""Touch Chromium regression for task checklist saves and drawer updates."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest


def _playwright_available():
    node = shutil.which('node')
    if not node:
        return False
    return subprocess.run(
        [node, '-e', "require.resolve('playwright')"], capture_output=True, check=False,
    ).returncode == 0


@pytest.mark.skipif(
    not shutil.which('chromium') and not Path('/usr/bin/chromium').exists(),
    reason='Chromium is required for the task drawer touch regression',
)
@pytest.mark.skipif(not _playwright_available(), reason='Playwright is not installed in the test environment')
def test_task_checklist_counter_and_serialized_saves_at_mobile_widths():
    script = Path(__file__).with_name('check_task_checklist_counter_browser.cjs')
    env = os.environ.copy()
    env.setdefault('CHROMIUM_PATH', shutil.which('chromium') or '/usr/bin/chromium')
    subprocess.run(['node', str(script)], check=True, env=env)
