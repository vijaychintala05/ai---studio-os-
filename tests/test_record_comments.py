"""Comments and @mentions on custom records. Fictional data only."""
from sqlalchemy import select

from studioos.db import NotificationEvent, SessionLocal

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
