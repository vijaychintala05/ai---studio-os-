"""Section B, defect 24, Inbox part: stale drafts are grouped at the top, with one step to discard them.
Checked on the script's text and by parsing it with node. Browser check still to be done."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_inbox_groups_stale_drafts_with_one_discard_action():
    app = (STATIC / 'app.js').read_text(encoding='utf-8')
    assert 'Stale drafts' in app
    assert "data-action=\"discard-stale-drafts\"" in app
    assert "a==='discard-stale-drafts'" in app


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_app_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'app.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
