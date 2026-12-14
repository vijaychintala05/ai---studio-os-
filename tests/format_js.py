"""The page's shared helpers (studioos/static/format.js: paiseText, roleIn, addDaysIso), for tests that run page scripts in node.

On the real page format.js loads before app.js; a test that stubs app.js globals pastes this in front of the script it runs."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
FORMAT_JS = (STATIC / 'format.js').read_text(encoding='utf-8')

# The role lists the server sends at sign-in, for a test whose `state` has a user but no roles yet.
import json

from studioos.roles import role_lists

FORMAT_JS += '\ntry { if (typeof state !== "undefined" && state && !state.roles) state.roles = %s; } catch (e) { /* state is declared later */ }\n' % json.dumps(role_lists())
