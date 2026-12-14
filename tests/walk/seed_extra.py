"""Adds what sim/bootstrap.py leaves out, all fictional: the firm's GST state."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sim'))
from client import App  # noqa: E402


def run(url, boot):
    a = App(url, Path(boot, 'extra'))
    state = json.loads(Path(boot, 'state.json').read_text())
    done = {'entity': state['entity']}
    try:
        done['entities'] = a.call('GET', '/api/finance-ledger/entities')
    except Exception as error:  # report, never stop the walk
        done['entities_error'] = str(error)
    return done
