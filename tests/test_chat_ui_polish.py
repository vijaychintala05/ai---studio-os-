"""UI/UX Pro Max checks for the StudioOS AI chat section. Fictional data only."""
from pathlib import Path


STATIC = Path(__file__).resolve().parent.parent / "studioos" / "static"


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_chat_stylesheet_is_linked_and_csp_safe():
    html = _read("index.html")
    css = _read("chat.css")
    assert '<link rel="stylesheet" href="/static/chat.css" />' in html
    assert "scroll-padding-bottom" in css
    assert ".cx .cx-form:focus-within" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert ':root[data-theme="dark"]' in css
    assert ':root[data-theme="sunlight"]' in css


def test_chat_uses_svg_icons_instead_of_emojis_and_labels_ai():
    js = _read("chat.js")
    icons = _read("icons.js")
    for icon_name in ("menu", "history", "newChat", "copy", "thumbUp", "thumbDown", "arrowDown", "stop"):
        assert f"{icon_name}:" in icons
    assert 'role="log" aria-label="Conversation"' in js
    assert '<div class="cx-ai-label">StudioOS AI</div>' in js
    assert "cx-ai-pill" in js
    assert "cx-sample-card" in js
    for emoji in ("👍", "👎", "📎", "⏰"):
        assert emoji not in js


def test_chat_js_has_no_inline_style_attributes():
    js = _read("chat.js")
    assert 'style="' not in js
