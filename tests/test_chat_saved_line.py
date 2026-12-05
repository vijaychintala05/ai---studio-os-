"""Section C, defect 67: a saved card shows one line "Saved by you, 7:31 pm" and the chat gets no extra "Saved." reply. Fictional data only."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos')


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding='utf-8').read()


def test_saved_card_shows_one_line_with_who_and_when():
    js = _read('static', 'chat.js')
    assert 'cx-saved-line' in js
    # Polish P4: the line names who approved it, not only "a teammate"
    assert "Approved by ${card.saved_by_you ? 'you' : esc(card.saved_by || 'a teammate')}" in js


def test_server_sends_saved_time_and_whether_you_saved_it():
    py = _read('main.py')
    assert "card['saved_by_you']=user.id in deciders" in py
    assert "card['saved_at']=ticket.committed_at.isoformat()" in py


def test_no_extra_saved_chat_reply_after_approval():
    js = _read('static', 'chat.js')
    assert 'Saved. ${n === 1' not in js
