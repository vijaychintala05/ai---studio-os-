"""Checks for the shell fixes: one Inbox count, announced badges, one render wrapper, one version source.

These read the page files as text (the app's pages are plain files served as they are), so they run without a browser.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'studioos' / 'static'


def text(name):
    return (STATIC / name).read_text(encoding='utf-8') if (STATIC / name).exists() else (ROOT / name).read_text(encoding='utf-8')


def test_inbox_badge_has_one_writer():
    # app.js used to overwrite the Inbox badge with money approvals only; nav.js owns it now
    assert 'approvalBadge' not in text('app.js')
    nav = text('nav.js')
    assert nav.count("getElementById('approvalBadge')") == 1
    assert 'navInboxWaiting()' in nav


def test_phone_tab_and_sidebar_read_the_same_count():
    assert 'navInboxWaiting()' in text('shell.js')


def test_badges_are_not_aria_labelled_spans():
    # a span with aria-label and no role is not announced; the button's name carries the count instead
    for name in ('shell.js', 'index.html', 'app.js', 'nav.js'):
        assert 'class="tab-badge" aria-label' not in text(name)
        assert 'safetyBadge\').setAttribute' not in text(name)
    assert "'Settings, needs attention'" in text('nav.js')


def test_one_render_wrapper_in_the_shell():
    assert text('shell.js').count('render = function') == 0
    assert text('nav.js').count('render = function') == 1


def test_version_comes_from_one_place():
    html = text('index.html')
    assert 'v0.30.0' not in html
    assert '__APP_VERSION__' in html
    assert 'html.replace(\'__APP_VERSION__\', APP_VERSION)' in (ROOT / 'studioos' / 'main.py').read_text(encoding='utf-8')


def test_theme_buttons_use_the_icon_set_not_glyphs():
    html = text('index.html')
    for glyph in ('☀', '☾', '◐'):
        assert glyph not in html
    assert "themeIcons" in text('nav.js')


def test_login_copy_has_no_arrows_or_middle_dot_strings():
    html = text('index.html')
    assert '<span>→</span>' not in html
    assert '<em>' not in html.split('class="auth-art"')[1]
