"""Section B, defect 19: 'Open full task form' and 'Open full project form' reach the task and project panels.
The chat's own click handler must let these two actions through. Checked on the script's text and by parsing it."""
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def test_chat_handler_lets_the_panel_actions_through():
    chat = (STATIC / 'chat.js').read_text(encoding='utf-8')
    pass_line = "if (a === 'cx-open-task-panel' || a === 'cx-open-project-panel') return;"
    assert pass_line in chat
    assert chat.index(pass_line) < chat.index("  e.stopImmediatePropagation();\n  if (state.thinking && ['cx-history'")


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_chat_script_still_parses():
    result = subprocess.run(['node', '--check', str(STATIC / 'chat.js')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
