"""Adds what sim/bootstrap.py leaves out, all fictional: the firm's GST state (Telangana, 36), so tax forms behave as
they do for a set-up firm. Each step is reported and never stops the walk."""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sim'))
from client import App  # noqa: E402

FIRM_STATE = '36'


def _step(done, key, fn):
    try:
        done[key] = fn()
    except Exception as error:  # report, never stop the walk
        done[key + '_error'] = str(error)


def run(url, boot):
    a = App(url, Path(boot, 'extra'))
    state = json.loads(Path(boot, 'state.json').read_text())
    done = {'entity': state['entity']}
    entity = state['entity'] if isinstance(state['entity'], int) else state['entity'].get('id')

    def gst_state():
        draft = a.call('POST', '/api/books/tax/settings', {'entity_id': entity, 'gstin': '', 'state_code': FIRM_STATE})
        a.approve(draft, confirm=('duplicate', 'amount'))
        return FIRM_STATE

    _step(done, 'gst_state', gst_state)
    return done
