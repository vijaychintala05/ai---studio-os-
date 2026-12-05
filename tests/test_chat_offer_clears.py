"""Section A, defect 71: a team-chat offer belongs to the reply that made it. The next message clears it.
Checked on the script's text (the repo's browser checks are text checks) and by parsing it with node."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_each_chat_reply_replaces_the_offer_so_an_old_one_cannot_stay():
    offer = (STATIC / 'chatoffer.js').read_text(encoding='utf-8')
    assert 'chatOffer = r.team_chat_offer || null' in offer
    assert "if (!chatOffer) document.getElementById('teamOffer')?.remove();" in offer


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_offer_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'chatoffer.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
