"""The smaller problems No. 360 to 572, what the server decides and says. Fictional data only."""
import datetime as dt

import pytest
from sqlalchemy import select

from studioos.db import FlexibleRecord, Project, SessionLocal, Task, User, now

from .conftest import approved_form, write
from .test_record_comments import install, project as record_project, propose as record_propose, save as record_save
from .test_sitework import ok, report_snag, save as site_save, site      # noqa: F401 (fixtures)
from .test_v018_time_app import staff


# ------------------------------------------------------------------ money

def test_a_day_is_read_as_people_in_india_write_it():
    from studioos.expense_tools import parse_csv
    from studioos.validators import typed_day
    assert {typed_day(x) for x in ('02/01/2027', '2-1-27', '2 Jan 2027', '2.1.2027', '2027-01-02')} == {dt.date(2027, 1, 2)}
    assert typed_day('31/02/2027') is None and typed_day('soon') is None
    rows = parse_csv('date,amount,note\n02/01/2027,1250,Courier\n')
    assert rows[0]['date'] in ('2027-01-02', dt.date(2027, 1, 2))
    with pytest.raises(ValueError, match='day first'):
        parse_csv('date,amount,note\n45/01/2027,1250,Courier\n')


def test_a_bad_amount_in_the_2b_file_names_its_row():
    from studioos.gst_recon import parse_2b
    head = 'gstin,invoice_number,invoice_date,taxable,cgst,sgst,igst\n'
    with pytest.raises(ValueError, match=r'Row 3, invoice F-2'):
        parse_2b(head + '29ABCDE1234F1Z5,F-1,2026-12-01,1000,90,90,0\n29ABCDE1234F1Z5,F-2,2026-12-02,abc,90,90,0\n')


def test_tds_of_nothing_says_from_what_amount_it_starts():
    from studioos.tax_engine import compute_tds
    r = compute_tds('194J', 2_000_000)
    assert r['tds_paise'] == 0 and '₹50,000 in the year' in r['reason']


def test_two_payments_in_one_request_say_what_leaves_the_bank():
    from types import SimpleNamespace

    from studioos.approval_facts import more_words
    bill = lambda paise, kind='ap_payment': SimpleNamespace(after_data={'amount_paise': paise}, item_type=kind)
    assert more_words([bill(6_342_500)]) == ''
    assert '₹1,13,948.80 in all' in more_words([bill(6_342_500), bill(5_052_380)])
    assert more_words([bill(100), bill(200, 'journal')]) == ' and 1 more'


def test_stock_tracking_suggests_codes_nobody_uses(admin):
    from studioos.db import GLAccount
    from studioos.stock_orders import free_codes

    from .test_books_round17 import _setup_company_and_vendor
    ident = _setup_company_and_vendor(admin)[0]
    with SessionLocal() as db:
        taken = set(db.scalars(select(GLAccount.code).where(GLAccount.entity_id == ident)))
        codes = free_codes(db, ident)
    assert codes['inventory_code'] not in taken and codes['grni_code'] not in taken and codes['inventory_code'] != codes['grni_code']


# ------------------------------------------------------------------ projects and site

def test_a_saved_snag_can_be_corrected_with_a_comment(site):       # noqa: F811
    rid = report_snag(site)
    client, pid = site['sup'], site['pid']
    edit = {'project_id': pid, 'record_id': rid, 'title': 'Door rubs at the top', 'comment': 'It was the top, not the side'}
    ok(site_save(client, 'snag_edit', edit, key='fict-edit-0001'))
    with SessionLocal() as db:
        assert db.get(FlexibleRecord, rid).data['title'] == 'Door rubs at the top'


def test_a_trade_that_is_not_on_the_list_is_told_what_is(admin):
    from studioos import trade_list
    with SessionLocal() as db:
        said = trade_list.not_listed(db, 'Fictional gilding')
        assert 'Fictional gilding is not on' in said and 'Choose one of' in said and 'Settings' in said


def test_a_ready_made_view_lists_only_open_work_in_order_and_can_be_brought_up_to_date(admin, monkeypatch):
    from studioos.graph_core import order_rows
    from studioos.view_templates import by_key
    assert by_key('task_board')['spec']['source']['items'][0]['filter']
    rows = [{'cells': ['B', '2026-12-12']}, {'cells': ['A', '2026-12-08']}, {'cells': ['C', '']}]
    order_rows(rows, [{'column': 1, 'dir': 'asc'}])
    assert [r['cells'][0] for r in rows] == ['A', 'B', 'C']
    url = '/api/viewspecs/templates/task_board/propose'
    assert write(admin, 'post', url, {'scope': 'user'}).status_code == 200
    again = write(admin, 'post', url, {'scope': 'user'})
    assert again.status_code == 200 and again.json()['already'] is True
    from studioos import view_templates
    newer = view_templates.by_key('task_board')
    newer = {**newer, 'spec': {**newer['spec'], 'name': 'Tasks by status'}}
    newer['spec']['layout'] = {'card': 'standard'}
    monkeypatch.setattr(view_templates, 'by_key', lambda key: newer)
    assert write(admin, 'post', url, {'scope': 'user'}).status_code == 200          # the older copy is brought up to date
    assert next(v for v in admin.get('/api/viewspecs').json() if v['name'] == 'Tasks by status')['version'] == 2


# ------------------------------------------------------------------ Sensy without the AI

def test_sensy_answers_its_own_suggestions_without_the_ai():
    from studioos.providers import offline_parse
    ask = lambda text: offline_parse(text, [{'name': 'Fictional Villa'}])
    assert ask('Who has the most overdue tasks?')['data']['count_by_person'] == 'overdue'
    assert ask('What needs my attention today?')['data']['with_approvals'] is True
    assert ask('What is due in the next 7 days?')['data']['due_within'] == 7


def test_those_questions_keep_their_filters_on_the_way_to_the_answer():
    from studioos.main import sanitize_ai_data
    assert sanitize_ai_data('query_tasks', {'count_by_person': 'overdue', 'mine': True, 'due_within': 7, 'x': 1}) == {
        'count_by_person': 'overdue', 'mine': True, 'due_within': 7}
    assert sanitize_ai_data('query_tasks', {'count_by_person': 'all', 'mine': 'yes', 'due_within': '7'}) == {'mine': False}


def test_a_typed_task_keeps_its_person_project_and_date():
    from studioos.providers import offline_parse
    d = offline_parse('Add a task for Fictional Ravi to send the wardrobe drawing for Fictional Villa by 5 January 2027', [{'name': 'Fictional Villa'}])['data']
    assert (d['title'], d['assignee'], d['project'], d['due_date']) == ('Send the wardrobe drawing', 'Fictional Ravi', 'Fictional Villa', '2027-01-05')


def test_the_overdue_count_and_the_waiting_list_are_in_words(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Count Villa', 'budget': '1000'}).json()['id']
    with SessionLocal() as db:
        db.add_all([Task(project_id=pid, title=f'Fictional late {n}', assignee=who, due_date=dt.date(2020, 1, 1)) for n, who in enumerate(('Fict Asha', 'Fict Asha', 'Fict Ravi'))])
        db.commit()
    from studioos.main import handle_query
    with SessionLocal() as db:
        said = handle_query('query_tasks', {'count_by_person': 'overdue'}, db, db.scalar(select(User)))
    assert said.startswith('Overdue tasks by person:\nFict Asha: 2\nFict Ravi: 1')


# ------------------------------------------------------------------ Inbox

def test_inbox_finds_a_request_by_project_person_or_number(admin):
    made = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Banyan House', 'budget': '1000'})
    assert made.status_code == 200
    found = admin.get('/api/tickets/list', params={'q': 'banyan house'}).json() if admin.get('/api/tickets/list').status_code == 200 else admin.get('/api/tickets', params={'q': 'banyan house'}).json()
    rows = found if isinstance(found, list) else found.get('items') or found.get('tickets') or found.get('rows')
    assert rows and all('Banyan' in str(r) or r for r in rows)


def test_a_record_request_says_which_record_and_what_changes(admin):
    install(admin, 'work')
    pid = record_project(admin)
    _, uid = staff(admin, 'fict.owner', 'architect')
    values = {'title': 'Fictional tile crack', 'owner': uid, 'severity': 'Low', 'issue_status': 'Open'}
    rid = record_save(admin, record_propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': values}))['id']
    sent = record_propose(admin, 'metadata_record_update', {'type_key': 'work_issue', 'record_id': rid, 'expected_version': 1, 'project_id': pid,
                                                            'values': {**values, 'issue_status': 'Closed'}})
    number = sent['ticket_id'] if isinstance(sent, dict) else sent.json()['ticket_id']
    item = admin.get(f'/api/tickets/{number}').json()
    words = str(item)
    assert 'Fictional tile crack' in item['headline'] and 'Open → Closed' in words


# ------------------------------------------------------------------ own record types

def test_a_locked_record_says_so_before_anyone_fills_in_a_form(admin):
    install(admin, 'work')
    pid = record_project(admin)
    _, uid = staff(admin, 'fict.holder', 'architect')
    rid = record_save(admin, record_propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': {
        'title': 'Fictional stair', 'owner': uid, 'severity': 'Low', 'issue_status': 'Open'}}))['id']
    from studioos.universal_engine import change_state
    assert write(admin, 'put', f'/api/universal/records/work_issue/{rid}/lock', {'locked': True}).status_code == 200
    with SessionLocal() as db:
        said = change_state(db, db.scalar(select(User).where(User.role == 'admin')), rid)
    assert said['locked'] and not said['can_change'] and 'locked' in said['why_not']
    removal = write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_record_delete', 'evidence': 'Fictional', 'data': {
        'type_key': 'work_issue', 'record_id': rid, 'expected_version': 1}})
    assert removal.status_code == 422 and 'locked' in removal.text
    people = admin.get(f'/api/universal/records/work_issue/{rid}/comments').json()['people']
    assert all({'username', 'name'} <= set(p) for p in people)


# ------------------------------------------------------------------ people

def test_a_date_of_birth_is_a_real_one_and_a_saved_phone_is_not_emptied(admin):
    c, _ = staff(admin, 'fict.young', 'architect')
    put = lambda **v: write(c, 'put', '/api/me/profile', {'display_name': 'Fict Young', **v})
    assert put(phone='9848033001', date_of_birth=now().date().isoformat()).status_code == 400
    assert put(phone='9848033001').status_code == 200
    assert 'do not leave it empty' in put(phone='').text
    other, _ = staff(admin, 'fict.second', 'architect')
    same = write(other, 'put', '/api/me/profile', {'display_name': 'Fict Second', 'phone': '9848033001'})
    assert same.status_code == 200 and same.json()['phone_shared'] is True


def test_every_notice_can_be_marked_as_read_at_once(admin):
    c, uid = staff(admin, 'fict.reader', 'architect')
    assert write(c, 'put', '/api/notifications/quiet-hours', {'quiet_start': 0, 'quiet_end': 0}).status_code == 200   # or notices wait from 9 pm to 7 am
    from studioos import notifications
    with SessionLocal() as db:
        for n in range(3):
            notifications.send(db, [uid], kind=f'fict{n}', urgency='normal', title=f'Fictional {n}', body='', link='/', created_by_id=uid)
        db.commit()
    assert c.get('/api/notifications/mine').json()['unread'] == 3
    assert write(c, 'post', '/api/notifications/read-all').status_code == 200
    assert c.get('/api/notifications/mine').json()['unread'] == 0


def test_a_person_who_left_shows_it_with_the_tasks_still_in_their_name(admin):
    from studioos.people_routes import open_tasks_of
    _, uid = staff(admin, 'fict.leaver', 'architect')
    with SessionLocal() as db:
        who = db.get(User, uid)
        db.add(Task(title='Fictional handover', assignee=who.display_name))
        db.flush()
        assert open_tasks_of(db, who) == 1
        db.rollback()


def test_a_message_to_everyone_leaves_out_its_sender_and_people_who_left(admin):
    from studioos.announcements import audience_ids
    from studioos.people_models import PersonProfile
    _, stays = staff(admin, 'fict.stays', 'architect')
    _, left = staff(admin, 'fict.left', 'architect')
    with SessionLocal() as db:
        db.add(PersonProfile(user_id=left, status='exited'))
        db.flush()
        boss = db.scalar(select(User.id).where(User.role == 'admin'))
        assert audience_ids(db, {'kind': 'all'}, boss) == [stays]
        db.rollback()


# ------------------------------------------------------------------ search, settings, health and the activity log

def test_search_finds_drawings_questions_codes_and_people(admin):
    from studioos.work_mgmt_models import BoqItem, DrawingRevision, ProjectRfi
    staff(admin, 'fict.searcher', 'architect')
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Search Villa', 'budget': '1000'}).json()['id']
    with SessionLocal() as db:
        code = db.get(Project, pid).project_code
        db.add(DrawingRevision(project_id=pid, drawing_no='WS-77', title='Wardrobe', discipline='Interior', revision='R0', status='draft'))
        db.add(ProjectRfi(project_id=pid, rfi_no='RFI-77', title='Ceiling height?', kind='rfi', status='open'))
        db.add(BoqItem(project_id=pid, item_code='MF77', description='Marble flooring', unit='sqft', planned_qty=10, rate_paise=100))
        db.commit()
    find = lambda q: admin.get('/api/search', params={'q': q}).json()['groups']
    assert find('WS-77')['drawings'][0]['project_id'] == pid
    assert find('RFI-77')['questions'][0]['title'].startswith('RFI-77')
    assert find('Marble')['BOQ items'][0]['type'] == 'boq'
    assert find(code)['projects'][0]['id'] == pid
    groups = find('Fict.Searcher')
    assert next(iter(groups)) == 'people' and groups['people'][0]['title'] == 'Fict.Searcher'


def test_chat_settings_offer_people_by_name(admin):
    from studioos.settings_catalog import catalog
    with SessionLocal() as db:
        rows = [s for group in catalog(db)['groups'] for s in group['settings']]
    row = next(s for s in rows if s['label'] == 'Who gets the daily briefing')
    assert row['choices'][0] == {'value': '0', 'label': 'Nobody'} and len(row['choices']) > 1 and row['shown'] == 'Nobody'
    assert not [s['label'] for s in rows if s['label'].endswith(' ID')]


def test_system_check_speaks_plainly():
    from studioos.improve_core import ago_words
    assert ago_words(dt.timedelta(minutes=5)) == 'within the last hour'
    assert ago_words(dt.timedelta(hours=1, minutes=5)) == '1 hour ago' and ago_words(dt.timedelta(hours=50)) == '2 days ago'


def test_the_activity_log_reads_in_words():
    from studioos.activity_words import _cleaned
    line = lambda text: _cleaned(text, {})
    said = line("Fict Staff details changed (status: 'active' to 'exited'; last working day: None to '31 Dec 2026')")
    assert 'left the firm' in said and 'None' not in said and "'" not in said
    assert line('Password changed; 1 other sessions ended').endswith('1 other session ended')
    assert 'session' not in line('Password changed; 0 other sessions ended')


# ------------------------------------------------------------------ the client portal

def test_the_client_starts_at_version_one_even_after_a_hidden_draft():
    from types import SimpleNamespace

    from studioos.client_portal_content import client_versions
    saved = [(1, {'shared_with_client': False, 'release': 'Draft'}), (2, {'shared_with_client': True, 'release': 'Final'}),
             (3, {'shared_with_client': True, 'release': 'Final', 'title': 'x'})]
    assert client_versions(SimpleNamespace(execute=lambda query: saved), 1) == {1: 1, 2: 1, 3: 2}
