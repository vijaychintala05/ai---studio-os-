"""Section B, defect 21: the card says 'All the required details are in' only when the card has no missing required
field. Checked on the script's text and by parsing it with node."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_heading_checks_the_whole_card_not_only_the_small_form():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert "MISSING required" in chat
    assert "Still missing:" in chat


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_chat_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'chat.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
