"""Refused file types, the full action list, the brief's wording and one label for a task's name (fictional data)."""
import base64
import datetime as dt

from studioos import chat_ux, mywork_core as core


from .test_v0914_chart_of_accounts import chat
from .conftest import write

TODAY = dt.date(2026, 12, 5)


def test_server_refuses_a_program_file(admin):
    r = write(admin, 'post', '/api/new-types/intake', {'text': 'keep this', 'attachments': [
        {'filename': 'fictional.exe', 'base64': base64.b64encode(b'MZ\x90\x00fictional').decode()}]})
    assert r.status_code in (400, 415, 422), r.text


def test_what_can_you_do_is_short_and_the_rest_is_one_tap_away(admin):
    short = chat(admin, 'What can you do?')
    assert short['suggestions'] == ['Show all actions']
    full = chat(admin, 'Show all actions')
    assert full['reply'].count('\n- ') > short['reply'].count('\n- ')


def test_brief_says_what_to_approve_first():
    item = core.make_work_item(
        item_id='cost:1', title='Cost approval: Fictional Villa tiles', work_type='money_approval',
        expected_outcome='Approve', project_id=1, project_name='Fictional Villa', responsible_person='Meera',
        assigned_by='Ravi', priority='high', due_date=TODAY.isoformat(), status='open', next_action='Approve',
        today=TODAY, can_decide=True, amount_paise=150000)
    brief = core.daily_brief('Meera', [item], TODAY, 9, 'accounts')
    text = ' '.join([brief['headline']] + [line['text'] for line in brief['lines']]) if 'headline' in brief else str(brief)
    assert 'First: approve Fictional Villa tiles of ₹1,500' in text
    assert 'Start with Cost approval' not in text and 'thing' not in text


def test_a_title_has_one_label_in_chat_and_inbox():
    from pathlib import Path
    from studioos.form_field_defs import SHARED_LABELS

    assert chat_ux.FIELD_LABELS['title'] == SHARED_LABELS['title']
    app = Path('studioos/static/app.js').read_text(encoding='utf-8')
    assert f"title:'{SHARED_LABELS['title']}'" in app
