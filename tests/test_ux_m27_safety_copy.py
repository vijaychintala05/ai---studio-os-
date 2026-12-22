"""Regression evidence for the Data safety recovery copy (UX-M27)."""
from pathlib import Path


def test_safety_copy_explains_snapshot_limits_and_keeps_status_rendering():
    app = Path(__file__).parents[1] / 'studioos' / 'static' / 'app.js'
    source = app.read_text()
    start = source.index('function safetyView()')
    end = source.index('\nfunction account()', start)
    view = source[start:end]

    assert 'A backup is a snapshot.' in view
    assert 'Changes made since that snapshot may be missing.' in view
    assert 'Check the last successful backup and restore status before relying on it.' in view
    assert 'Nothing is lost' not in view
    assert 'can always be restored' not in view
    # The separate overall badge and per-check labels/details remain data-driven.
    assert "pill(word,variant)" in view
    assert 's.checks.map(c=>' in view
    assert 'esc(c.title)' in view
    assert 'esc(c.detail)' in view
