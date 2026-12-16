"""Finding 54: a new task, site report or site expense starts on the project chosen at the top.

This pins the rule in the page script (no browser in this test); the visible check is the Playwright
walk-through in the repair plan."""
from pathlib import Path

APP = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'app.js').read_text(encoding='utf-8')


def test_modal_defaults_to_the_chosen_project_before_anything_else():
    start = APP.index('async function modal(type, opts={})')
    body = APP[start:start + 700]
    assert "state.scope" in body and "projectId:state.scope.project_id" in body
    assert "'task','site','siteexpense'" in body
