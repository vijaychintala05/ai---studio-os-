"""Section B, defect 74: an interpreted date has its own mark on the field, not an extra banner. Text check plus node."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_the_interpreted_date_flag_is_not_shown_as_a_banner():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert 'Please check the interpreted date above.' not in chat
    assert 'date[_ ]interpretation[_ ]shown' in chat and '!/date[_ ]interpretation[_ ]shown/i.test(fl)' in chat


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_chat_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'chat.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
