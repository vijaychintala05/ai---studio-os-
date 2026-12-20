"""A form with a missing required field must say so. The browser's own bubble is easy to miss on a phone, so the approval
button looked dead; and a toast was hidden behind the open dialog. These pin the wiring (the behaviour was checked in
Chromium with a scratch page: nothing submitted, fields named, first one focused, toast visible over the dialog)."""
from pathlib import Path
import re

STATIC = Path(__file__).resolve().parent.parent / 'studioos' / 'static'


def _read(name):
    return (STATIC / name).read_text(encoding='utf-8')


def test_the_entry_form_has_no_silent_browser_validation():
    assert re.search(r'<form[^>]*id="entryForm"[^>]*\bnovalidate\b', _read('index.html'))


def test_submit_names_the_missing_fields_before_doing_anything_else():
    app = _read('app.js')
    body = app[app.index('async function submitModal'):]
    assert body.index('checkEntryForm(form)') < body.index("tpBuildPayload") < body.index('Saving')
    forms = _read('forms.js')
    assert 'Not saved yet. Please fill in: ' in forms and "role', 'alert'" in forms
    assert 'scrollIntoView' in forms and '.focus?.(' in forms


def test_toasts_sit_above_an_open_dialog():
    assert re.search(r'id="toasts"[^>]*popover="manual"', _read('index.html'))
    notify = _read('app.js')[_read('app.js').index('function notify('):]
    assert 'showPopover' in notify.split('const TYPING_KEY')[0]
    assert '.toasts[popover]' in _read('styles.css')


def test_task_dialog_keeps_its_own_named_errors():
    assert 'Enter a ${tpField' in _read('taskpanel.js') and 'Fill in the required fields' in _read('taskpanel.js')
