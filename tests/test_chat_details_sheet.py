"""Section C, defect 76: Details opens a side sheet inside the chat with "Back to chat". Fictional data only."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')


def _read(name):
    return open(os.path.join(ROOT, name), encoding='utf-8').read()


def test_card_details_buttons_open_the_sheet_not_the_inbox():
    js = _read('chat.js')
    assert 'data-action="cx-details"' in js
    assert 'data-action="open-ticket" data-id="${Number(card.id)}">Details' not in js
    assert "a === 'cx-details'" in js


def test_sheet_has_back_to_chat_and_styles():
    js = _read('chat.js')
    assert 'Back to chat' in js and "a === 'cx-sheet-close'" in js
    assert '.cx-sheet{' in _read('styles.css')
