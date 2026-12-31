"""Which screens exist and where they are, so Sensy does not invent screen names.

Read from the menu itself (static/nav.js, one screen per line, and ROLE_MENU in static/interaction.js), so the guide
cannot drift from what the person sees. It grants nothing: the server checks every request as before.
"""
from __future__ import annotations

import functools
import re
from pathlib import Path

STATIC = Path(__file__).with_name('static')
NEEDS = {'books': ('admin', 'accounts'), 'finance': ('admin', 'manager', 'accounts'),
         'approver': ('admin', 'manager'), 'admin': ('admin',)}
TOOL = 'app_guide'
TOOL_SPEC = {'name': TOOL,
             'description': ('Where things are in StudioOS. Use for "how do I", "where is" and "can the app" questions. '
                             'Returns the screens this person can open.'),
             'parameters': {'type': 'object', 'required': ['query'], 'properties': {
                 'query': {'type': 'string', 'description': 'A few English words for what they want to do.'}}}}
RULES = ('\n- How to do or find something in StudioOS: call app_guide. Name only screens it returns, with their path. '
         'It does not list buttons or steps, so never make any up. A change can also be asked for here in chat, and is '
         'saved only after approval. If nothing fits, say you do not know where it is.')
MAX_SCREENS = 6
# The tool and its rule are sent only with a how-to or where-is question, so other requests stay small.
_ASKS = re.compile(r'\bhow (do|can|to)\b|\bwhere\b|\bcan (the app|studio ?os|i|we|you)\b|\bwhich (screen|page|menu|tab)\b|'
                   r'\b(is|are) there (a|an|any) (way|screen|option|page)\b|\bkaise\b|\bkaha[an]?\b|\bela\b|\bekkada\b|'
                   r'कैसे|कहाँ|कहां|ఎలా|ఎక్కడ', re.IGNORECASE)


def asks_about_the_app(message: str) -> bool:
    return bool(_ASKS.search(message or ''))
_STOP = frozenset('a an and the of to in on for how do i where is are can my me new add create see find open make'.split())


def _field(line: str, key: str) -> str:
    found = re.search(rf"\b{key}: '([^']*)'", line)
    return found.group(1) if found else ''


@functools.lru_cache(maxsize=1)
def screens() -> tuple[dict, ...]:
    out, section = [], ''
    text = (STATIC / 'nav.js').read_text(encoding='utf-8')
    for line in text[text.index('const NAV_SECTIONS'):text.index('const NAV_SETTINGS_GROUPS')].splitlines():
        line = line.strip()
        if line.startswith("{id: '"):
            section = _field(line, 'label')
        elif line.startswith("{view: '") and _field(line, 'label'):
            out.append({key: _field(line, key) for key in ('view', 'label', 'words', 'need', 'group', 'parent', 'inside')}
                       | {'section': section})
    return tuple(out)


@functools.lru_cache(maxsize=1)
def _role_menus() -> dict:
    text = (STATIC / 'interaction.js').read_text(encoding='utf-8')
    block = text[text.index('const ROLE_MENU'):]
    block = block[:block.index('};')]
    return {role: frozenset(re.findall(r"'([a-z]+)'", items))
            for role, items in re.findall(r'(\w+): \[(.*?)\]', block)}


def allowed(role: str) -> list[dict]:
    menu = _role_menus().get(role)
    return [s for s in screens() if (menu is None or s['view'] in menu) and (not s['need'] or role in NEEDS[s['need']])]


def _words(text: str) -> set[str]:
    return {w.rstrip('s') for w in re.findall(r'[a-z]+', text.casefold()) if w not in _STOP and len(w) > 1}


def lookup(role: str, query: str) -> dict:
    wanted = _words(query)
    mine = allowed(role)
    labels = {s['view']: s['label'] for s in screens()}
    scored = []
    for screen in mine:
        score = 3 * len(wanted & _words(screen['label'])) + len(wanted & _words(screen['words']))
        if score:
            path = [screen['section'], screen['group'], labels.get(screen['inside'] or screen['parent'], ''), screen['label']]
            path = [part for i, part in enumerate(path) if part and (i == 0 or part != path[i - 1])]
            scored.append((score, {'path': ' > '.join(path), 'about': screen['words']}))
    scored.sort(key=lambda item: -item[0])
    if scored:
        return {'screens': [entry for _, entry in scored[:MAX_SCREENS]]}
    return {'screens': [], 'every_screen_this_person_has': [s['label'] for s in mine]}
