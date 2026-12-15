"""Finding 53 (owner decision): the project chosen at the top narrows Tasks, and other screens say honestly that they show every project."""
from pathlib import Path

OVERLAYS = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'overlays.js').read_text(encoding='utf-8')


def test_tasks_follow_the_chosen_project_and_other_screens_are_labelled():
    assert 'Number(t.project_id) === Number(state.scope.project_id)' in OVERLAYS
    assert 'this screen shows every project' in OVERLAYS
