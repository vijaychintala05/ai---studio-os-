"""Section B, defects 28, 63, 64, 87, 89, 90 and 92 on the draft card. Checked on the script's text and by parsing it
with node. Browser checks are still to be done."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_one_main_button_per_card_and_no_repeated_legend():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert 'btn btn-secondary btn-sm" type="submit">Save details' in chat      # defect 87
    assert 'class="cx-legend"><span class="ok">' not in chat                   # defect 92


def test_fields_say_what_they_change_for_a_screen_reader():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert "aria-label=\"${esc('Change ' + String(f.label).toLowerCase() + ', now ' + f.display)}\"" in chat  # defect 90


def test_escape_cancels_an_edit_and_a_past_date_is_flagged_and_company_set_up_has_a_button():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert "e.key !== 'Escape' || !state.editing" in chat          # defect 89
    assert 'cx-past-warning' in chat and 'That date is in the past' in chat   # defect 28
    assert 'data-action="cx-setup-company"' in chat and 'Set up your company to choose these' in chat  # defects 63, 64


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_chat_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'chat.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_a_company_set_up_question_gets_a_button_not_a_reply_prompt():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    assert "/^Set up the company/i.test(a.text)" in chat      # defect 64
    assert 'Set up company</button>' in chat
