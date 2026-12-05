"""Section C, defects 30 and 69: a draft you discard reads "Discarded", not "Rejected"; the button says "Discard draft". Fictional data only."""
import os


def _chat_js():
    path = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js')
    return open(path, encoding='utf-8').read()


def test_discarded_drafts_are_labelled_discarded_not_rejected():
    text = _chat_js()
    assert "note === 'Discarded from the chat'" in text
    assert "'Discarded'" in text


def test_discard_button_says_discard_draft():
    text = _chat_js()
    assert 'data-action="cx-discard-draft"' in text
    assert '>Discard draft</button>' in text


def test_undo_request_card_says_approve_undo():
    text = _chat_js()
    assert "item.item_type === 'reverse_saved_ticket') ? 'Approve undo' : 'Approve and save'" in text
