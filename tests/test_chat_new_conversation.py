"""Coming back to Sensy after a quiet half hour opens a new conversation. Runs the browser rules in node."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_new_conversation_rules_in_node():
    script = Path(__file__).with_name('chat_new_conversation.test.mjs')
    out = subprocess.run(['node', '--test', str(script)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
