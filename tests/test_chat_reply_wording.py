"""Section D, defects 46, 81, 82: plain wording in chat replies. Fictional data only."""
import os

ROOT = os.path.join(os.path.dirname(__file__), '..', 'studioos')


def _read(*parts):
    return open(os.path.join(ROOT, *parts), encoding='utf-8').read()


def test_budget_reminder_says_what_happens_to_the_cost():
    text = _read('project_budget.py')
    assert "has no approved budget yet, so this cost is tracked but not checked against one." in text
    assert 'once a budget is derived' not in text


def test_attachment_note_is_plain():
    text = _read('static', 'chat.js')
    assert "We'll keep the file as it is." in text
    assert 'Attachments are kept unchanged for review.' not in text


def test_capabilities_lists_two_examples_per_group():
    text = _read('chat_actions.py')
    assert 'rows[:2]' in text
    assert 'ask for one by name' in text
