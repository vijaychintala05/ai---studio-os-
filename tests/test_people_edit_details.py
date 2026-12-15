"""A person's Details form edits the name, email, phone and joining date the New person form asked for (owner, Dec 2026).

The username they sign in with never changes here, and every change is a ticket a person approves. Fictional data only."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.db import SessionLocal, User
from tests.test_people_phase1 import refused, save, team  # noqa: F401  (team is a fixture)

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def test_the_details_form_saves_name_email_phone_and_joining_date_on_approval(admin, team):  # noqa: F811
    sid = team['site_id']
    with SessionLocal() as db:
        username = db.get(User, sid).username
    save(admin, team['manager'], 'person_profile_set', {
        'user_id': sid, 'display_name': 'Fictional Ravi Kumar', 'email': 'ravi@example.test', 'phone': '+91 98765 43210',
        'joining_date': '2026-04-01', 'employee_code': 'FIC-EDIT-1'})
    with SessionLocal() as db:
        person = db.get(User, sid)
        assert (person.display_name, person.email, person.phone, person.joining_date) == (
            'Fictional Ravi Kumar', 'ravi@example.test', '+91 98765 43210', '2026-04-01')
        assert person.username == username                           # how they sign in is not touched
    shown = admin.get(f'/api/people/{sid}').json()['person']
    assert shown['display_name'] == 'Fictional Ravi Kumar' and shown['employee_code'] == 'FIC-EDIT-1'
    assert shown['email'] == 'ravi@example.test' and shown['joining_date'] == '2026-04-01'

    # Only the name changes: the profile row is left as it was; an empty box clears a value.
    save(admin, admin, 'person_profile_set', {'user_id': sid, 'display_name': 'Fictional Ravi K', 'email': ''})
    with SessionLocal() as db:
        person = db.get(User, sid)
        assert person.display_name == 'Fictional Ravi K' and person.email is None and person.phone == '+91 98765 43210'


def test_wrong_person_details_are_refused(admin, team):  # noqa: F811
    sid = team['site_id']
    assert 'valid email' in refused(admin, admin, 'person_profile_set', {'user_id': sid, 'email': 'not-an-email'})
    assert 'valid phone' in refused(admin, admin, 'person_profile_set', {'user_id': sid, 'phone': 'call me'})
    assert 'calendar date' in refused(admin, admin, 'person_profile_set', {'user_id': sid, 'joining_date': '2026-02-30'})
    assert 'unsupported fields' in refused(admin, admin, 'person_profile_set', {'user_id': sid, 'username': 'someone.else'})
    with SessionLocal() as db:
        owner_id = db.query(User).filter(User.role == 'admin').first().id
    assert 'Only the owner' in refused(admin, team['manager'], 'person_profile_set',
                                       {'user_id': owner_id, 'display_name': 'Fictional New Owner Name'})


def _names(html):
    return set(re.findall(r'name="([a-z_]+)"', html))


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_the_details_form_has_every_new_person_field_filled_in():
    source = (STATIC / 'people.js').read_text(encoding='utf-8')
    kit = (STATIC / 'gapkit.js').read_text(encoding='utf-8')

    def fn(text, name):
        at = text.index(f'function {name}(')
        return text[at:text.index('\n}\n', at) + 3]

    from tests.format_js import FIELDS_JS
    script = ("const state = {};\n" + FIELDS_JS + "const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/\"/g, '&quot;');\n"
              + ''.join(fn(kit, n) for n in ('gkOptions', 'gkInput', 'gkSelect', 'gkForm')) + fn(source, 'peDetailsForm')
              + """
const p = {id: 5, display_name: 'Fictional Ravi Kumar', email: 'ravi@example.test', phone: '9876543210',
  joining_date: '2026-04-01', employee_code: 'FIC-1', employment_type: '', status: 'active', last_working_day: ''};
process.stdout.write(JSON.stringify(peDetailsForm(p, {emergency_contact: {}}, {employment_types: [], statuses: [{code: 'active', name: 'Active'}]})));""")
    run = subprocess.run(['node', '-'], input=script, text=True, capture_output=True)
    assert run.returncode == 0, run.stderr
    html = json.loads(run.stdout)
    from studioos.form_field_defs import PERSON_FIELDS
    asked_on_create = {'display_name', *PERSON_FIELDS}                 # designation and department live in the Job form
    assert asked_on_create - {'designation', 'department'} <= _names(html)
    for value in ('Fictional Ravi Kumar', 'ravi@example.test', '9876543210', '2026-04-01'):
        assert f'value="{value}"' in html, value
    assert 'name="username"' not in html and 'name="password"' not in html
    assert "display_name: v.display_name" in source and "joining_date: v.joining_date" in source
