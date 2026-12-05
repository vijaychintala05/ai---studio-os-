"""Section E, defects 31, 32, 48, 52, 53, 54, 73: composer and side panel behaviour. Fictional data only."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static')


def _read(name):
    return open(os.path.join(ROOT, name), encoding='utf-8').read()


def test_typing_stays_open_while_a_reply_loads_and_has_a_limit():
    js = _read('chat.js')
    assert 'aria-label="Message" maxlength="5000">' in js        # 73, 52
    assert "aria-label=\"Message\" ${state.thinking" not in js


def test_short_placeholder_on_phones():
    assert "'Reply or tap a field'" in _read('chat.js')           # 31


def test_refuses_other_file_types_with_one_plain_line():
    js = _read('chat.js')
    assert 'StudioOS accepts photos, PDF, TXT and CSV.' in js      # 53
    assert "const okType" in js


def test_focus_returns_to_the_box_after_sending():
    assert "setTimeout(() => $('chatInput')?.focus(), 0); }" in _read('chat.js')   # 48


def test_open_full_view_clears_the_side_box():
    assert "document.querySelectorAll('#senseDrawer #chatInput').forEach(n => n.remove());" in _read('sense_ux.js')   # 32


def test_copy_buttons_are_40px():
    assert '.cx-copy-btn{min-height:40px;min-width:40px}' in _read('styles.css')   # 54
