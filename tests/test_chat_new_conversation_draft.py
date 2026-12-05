"""Section C, defect 65: starting a new conversation with a draft open asks Keep or Discard first. Fictional data only."""
import os


def test_new_conversation_asks_keep_or_discard_for_an_open_draft():
    path = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js')
    text = open(path, encoding='utf-8').read()
    assert 'async function cxStartNewConversation' in text
    assert "Keep this draft for later?" in text
    assert "if (openDraft && await askConfirm(" in text
    assert "cxStartNewConversation(); return; }" in text
