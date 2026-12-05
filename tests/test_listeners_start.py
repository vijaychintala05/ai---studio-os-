"""Each public listener must start in a fresh process: the tests load the whole app first, which hides import-order bugs."""
import subprocess
import sys

import pytest


@pytest.mark.parametrize('module', ['portal_listener', 'connector_listener', 'enquiry_listener'])
def test_the_listener_loads_on_its_own(module):
    done = subprocess.run([sys.executable, '-c', f'import studioos.{module} as m; print(callable(m.app))'],
                          capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-500:]
    assert done.stdout.strip().endswith('True')
