"""Section H, defect 13: a toast identical to one on screen is not shown twice. Fictional data only."""
import os


def test_identical_toast_is_skipped():
    js = open(os.path.join(os.path.dirname(__file__), '..', 'studioos', 'static', 'app.js'), encoding='utf-8').read()
    assert "some(s=>s.textContent===plainChangeCopy(message)))return;" in js
