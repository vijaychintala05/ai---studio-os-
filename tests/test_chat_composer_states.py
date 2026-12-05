"""Section E, defects 51, 72, 91: offline message, stop keeps the text with Retry, feedback form. Fictional data only."""
import os


def _chat_js():
    path = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'chat.js')
    return open(path, encoding='utf-8').read()


def test_offline_send_shows_one_plain_message():
    js = _chat_js()
    assert 'No connection. Your message is kept; tap Retry.' in js
    assert "if (!offline) notify(err.message, true);" in js


def test_stopped_reply_keeps_text_and_offers_retry():
    js = _chat_js()
    assert 'outgoing.stopped = true;\n        outgoing.retryPayload' in js
    assert 'Reply stopped. <button' in js and 'data-action="cx-retry"' in js


def test_feedback_form_has_one_send_and_a_close_icon():
    js = _chat_js()
    assert '>Send</button>' in js and 'Save feedback' not in js
    assert 'aria-label="Close feedback"' in js
