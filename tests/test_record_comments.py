"""Comments and @mentions on custom records. Fictional data only."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos.db import FlexibleRecord, NotificationEvent, SessionLocal

from .conftest import write
from .test_v0100_one_graph import add_user, client_for, install
from .test_v098_universal_accounting import project, propose, save


def test_comment_tells_only_people_who_can_open_the_record(admin):
    install(admin, 'work')
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    add_user(admin, 'asha.rao', 'site_engineer')          # not on the project
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': {
        'title': 'Fictional lift', 'owner': ravi, 'severity': 'Low', 'issue_status': 'Open'}}))['id']
    url = f'/api/universal/records/work_issue/{rid}/comments'
    r = write(admin, 'post', url, {'body': '@ravi.kumar. please look, @asha.rao'})
    assert r.status_code == 200, r.text
    assert len(r.json()['told']) == 1
    with SessionLocal() as db:
        events = db.scalars(select(NotificationEvent).where(NotificationEvent.kind == 'record_mention')).all()
        assert [e.recipient_id for e in events] == [ravi] and 'please look' not in events[0].body
    assert [c['body'] for c in client_for('ravi.kumar').get(url).json()['comments']] == ['@ravi.kumar. please look, @asha.rao']
    outsider = client_for('asha.rao')
    assert outsider.get(url).status_code == 404
    assert write(outsider, 'post', url, {'body': 'hello'}).status_code == 404
    assert write(admin, 'post', url, {'body': '   '}).status_code == 422


def test_a_follower_is_told_and_can_stop(admin):
    install(admin, 'work')
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': {
        'title': 'Fictional stair', 'owner': ravi, 'severity': 'Low', 'issue_status': 'Open'}}))['id']
    base = f'/api/universal/records/work_issue/{rid}'
    mine = client_for('ravi.kumar')
    assert write(mine, 'put', base + '/follow', {'following': True}).status_code == 200
    assert mine.get(base + '/comments').json()['following'] is True

    def told():
        with SessionLocal() as db:
            return [e.recipient_id for e in db.scalars(select(NotificationEvent).where(NotificationEvent.kind == 'record_followed'))]

    assert write(admin, 'post', base + '/comments', {'body': 'Checked on site'}).status_code == 200
    assert told() == [ravi]
    assert write(mine, 'put', base + '/follow', {'following': False}).status_code == 200
    assert write(admin, 'post', base + '/comments', {'body': 'Again'}).status_code == 200
    assert told() == [ravi]


def test_a_locked_record_cannot_be_changed_until_unlocked(admin):
    install(admin, 'work')
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    values = {'title': 'Fictional door', 'owner': ravi, 'severity': 'Low', 'issue_status': 'Open'}
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': values}))['id']
    base = f'/api/universal/records/work_issue/{rid}'
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    assert write(client_for('ravi.kumar'), 'put', base + '/lock', {'locked': True}).status_code == 403
    assert write(admin, 'put', base + '/lock', {'locked': True}).status_code == 200
    change = {'kind': 'metadata_record_update', 'evidence': 'fictional test evidence', 'data': {
        'type_key': 'work_issue', 'record_id': rid, 'expected_version': 1, 'project_id': pid,
        'values': {**values, 'severity': 'High'}}}
    refused = write(admin, 'post', '/api/universal/proposals', change)
    assert refused.status_code == 422 and 'locked' in refused.text
    with SessionLocal() as db:
        db.get(FlexibleRecord, rid).data = {**values, 'severity': 'High'}
        with pytest.raises(ValueError, match='locked'):
            db.commit()
    assert write(admin, 'put', base + '/lock', {'locked': False}).status_code == 200
    assert write(admin, 'post', '/api/universal/proposals', change).status_code == 200


def test_merging_fills_only_empty_fields():
    if not shutil.which('node'):
        pytest.skip('node not installed')
    src = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'universal.js').read_text(encoding='utf-8')
    body = src[src.index('function uMergedValues('):src.index('/* What belongs to one record beside its boxes')]
    out = subprocess.run(['node', '-e', body + "console.log(JSON.stringify(uMergedValues({a:'keep',b:'',n:0},{a:'other',b:'filled',c:2,n:9})))"],
                         capture_output=True, text=True, timeout=30, check=True)
    assert json.loads(out.stdout) == {'a': 'keep', 'b': 'filled', 'n': 0, 'c': 2}


def test_days_at_each_stage():
    from datetime import datetime, timedelta

    from studioos.record_social import stage_durations
    day = datetime(2026, 12, 1)
    history = {1: [(day, 'Open'), (day + timedelta(days=2), 'Done')], 2: [(day, 'Open')]}
    got = stage_durations(history, 'issue_status', day + timedelta(days=4))
    assert got == {'Open': {'records': 2, 'average_days': 3.0, 'longest_days': 4.0}, 'Done': {'records': 1, 'average_days': 2.0, 'longest_days': 2.0}}


def test_a_private_note_is_only_for_its_writer(admin):
    install(admin, 'work')
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': {
        'title': 'Fictional window', 'owner': ravi, 'severity': 'Low', 'issue_status': 'Open'}}))['id']
    url = f'/api/universal/records/work_issue/{rid}/my-note'
    mine = client_for('ravi.kumar')
    assert write(mine, 'put', url, {'body': 'Ask about the hinge'}).status_code == 200
    assert mine.get(url).json() == {'body': 'Ask about the hinge'}
    assert admin.get(url).json() == {'body': ''}
    assert 'hinge' not in admin.get('/api/export').text
    assert write(mine, 'put', url, {'body': ''}).status_code == 200 and mine.get(url).json() == {'body': ''}


def test_own_records_only_is_off_until_the_admin_turns_it_on(admin):
    install(admin, 'work')
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    values = {'title': 'Fictional beam', 'owner': ravi, 'severity': 'Low', 'issue_status': 'Open'}
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'work_issue', 'project_id': pid, 'values': values}))['id']
    change = {'kind': 'metadata_record_update', 'evidence': 'fictional test evidence', 'data': {
        'type_key': 'work_issue', 'record_id': rid, 'expected_version': 1, 'project_id': pid,
        'values': {**values, 'severity': 'High'}}}
    other = client_for('ravi.kumar')
    assert other.get('/api/universal/edit-rule').json() == {'own_only': False, 'can_change': False}
    assert write(other, 'put', '/api/universal/edit-rule', {'own_only': True}).status_code == 403
    assert write(admin, 'put', '/api/universal/edit-rule', {'own_only': True}).status_code == 200
    refused = write(other, 'post', '/api/universal/proposals', change)
    assert refused.status_code == 422 and 'created this record' in refused.text
    assert write(admin, 'post', '/api/universal/proposals', change).status_code == 200


def test_a_change_by_someone_who_cannot_see_an_amount_keeps_it(admin):
    save(admin, propose(admin, 'metadata_type', {'key': 'fictional_order', 'title': 'Fictional order', 'fields': [
        {'name': 'order_status', 'type': 'enum', 'options': ['Open', 'Done'], 'required': True},
        {'name': 'price', 'type': 'money', 'required': False}]}))
    pid = project(admin)
    ravi = add_user(admin, 'ravi.kumar', 'architect')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [ravi]})
    price = {'amount': '1500.00', 'currency': 'INR'}
    rid = save(admin, propose(admin, 'metadata_record', {'type_key': 'fictional_order', 'project_id': pid,
                                                         'values': {'order_status': 'Open', 'price': price}}))['id']
    mine = client_for('ravi.kumar')
    url = f'/api/universal/records/fictional_order/{rid}'
    assert mine.get(url).json()['values'] == {'order_status': 'Open'}
    asked = write(mine, 'post', '/api/universal/proposals', {'kind': 'metadata_record_update', 'evidence': 'fictional test evidence',
                  'data': {'type_key': 'fictional_order', 'record_id': rid, 'expected_version': 1, 'project_id': pid,
                           'values': {'order_status': 'Done'}}})
    assert asked.status_code == 200 and '1500' not in asked.text
    save(admin, asked.json())
    assert admin.get(url).json()['values'] == {'order_status': 'Done', 'price': price}
    # Someone who can see the amount can still clear it.
    save(admin, propose(admin, 'metadata_record_update', {'type_key': 'fictional_order', 'record_id': rid, 'expected_version': 2,
                                                          'project_id': pid, 'values': {'order_status': 'Done'}}))
    assert admin.get(url).json()['values'] == {'order_status': 'Done'}


def test_the_record_form_sends_linked_items_as_numbers_and_keeps_times():
    if not shutil.which('node'):
        pytest.skip('node not installed')
    src = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'universal.js').read_text(encoding='utf-8')
    body = src[src.index('function uLocalTime('):src.index("/* Put one record's values")]
    out = subprocess.run(['node', '-e', body + "const t='2026-12-31T04:30:00+00:00';"
                          "console.log(new Date(uLocalTime(t)).toISOString()===new Date(t).toISOString(),uLocalTime('x')==='')"],
                         capture_output=True, text=True, timeout=30, check=True, env={'TZ': 'Asia/Kolkata', 'PATH': os.environ['PATH']})
    assert out.stdout.split() == ['true', 'true']
    assert "f.primitive==='reference'" in src and "values[f.key]=Number(raw);}   // a linked" in src
