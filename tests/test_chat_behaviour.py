"""J2 (offline), J14 (desktop shortcuts) and section G (matched words, empty results). Fictional data."""
from pathlib import Path

from tests.gk_harness import needs_node, run

CHAT = Path('studioos/static/chat.js').read_text(encoding='utf-8')


def function(name):
    start = CHAT.index(f'function {name}(')
    return CHAT[start:CHAT.index('\n}\n', start) + 3]


@needs_node
def test_matched_words_are_marked_and_nothing_else_becomes_markup():
    got = run([], function('cxMarked') + "console.log(JSON.stringify(cxMarked('<b> Sand and cement', 'cement SAND')));")
    assert '<b' not in got and got.endswith(' <mark>Sand</mark> and <mark>cement</mark>')


@needs_node
def test_a_shortcut_never_fires_while_typing_and_approve_needs_the_draft_focused():
    got = run([], function('cxShortcut') + """
const k = (code, extra = {}) => ({altKey: true, ctrlKey: false, metaKey: false, code, ...extra});
console.log(JSON.stringify([cxShortcut(k('KeyN'), false, false), cxShortcut(k('KeyN'), true, false),
  cxShortcut(k('KeyH'), false, false), cxShortcut(k('Enter'), false, true), cxShortcut(k('Enter'), false, false),
  cxShortcut(k('KeyN', {altKey: false}), false, false), cxShortcut(k('KeyN', {ctrlKey: true}), false, false)]));
""")
    assert got == ['new', None, 'history', 'approve', None, None, None]


def test_words_wait_in_the_box_while_offline():
    send = function('sendChat')
    assert send.index('navigator.onLine === false') < send.index('state.messages.push')
    assert 'Will send when you’re back online' in send and "addEventListener('online'" in CHAT


def test_an_empty_search_offers_all_dates():
    assert 'Search all dates' in CHAT and "a === 'cx-hdates'" in CHAT
