"""Section F, defect 88: the chat header names the open conversation. Fictional data only."""
import os


def test_header_shows_the_conversation_title_not_always_studioos():
    js = open(os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js'), encoding='utf-8').read()
    assert 'function cxConversationTitle()' in js
    assert '<div class="cx-bar-title">${esc(cxConversationTitle())}' in js
    assert "if (!state.sessionId) return 'StudioOS';" in js
