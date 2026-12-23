"""Site work on the server: off until switched on, a snag is fixed by one person and checked by another, checklists keep the version they
were done with, a report keeps its separate fields, nothing is saved twice, and people see only their own projects. Fictional data."""
import pytest
from sqlalchemy import func, select

from studioos.db import (ApprovalTicket, FlexibleRecord, SessionLocal, SiteReport, UniversalRecordRevision, engine)
from studioos.sitework_models import SiteCheckAnswer, SitePhoto, SiteSnagEvent
from tests.conftest import approved_form, write
from tests.test_snag_photos import b64, png
from tests.test_v0100_one_graph import install
from tests.test_v018_time_app import staff

N = iter(range(10 ** 6))


def save(client, kind, data, key=None):
    return write(client, 'post', '/api/site/save', {'kind': kind, 'data': data, 'request_key': key or f'fictional-key-{next(N)}'})


def ok(r):
    assert r.status_code == 200, r.text
    assert r.json()['saved'] is True, r.json()
    return r.json()['id']


def photo(client, pid, kind, seed, **more):
    return write(client, 'post', '/api/site/photos', {'project_id': pid, 'owner_kind': kind, 'filename': 'p.png', 'base64': b64(png(seed)), **more})


@pytest.fixture
def site(admin):
    install(admin, 'work')
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Juniper Villa Site', 'budget': '1000'}).json()['id']
    other = approved_form(admin, 'post', '/api/projects', {'name': 'Cedar Hidden Site', 'budget': '1000'}).json()['id']
    sup, sup_id = staff(admin, 'sup.site', 'site_engineer')
    mgr, mgr_id = staff(admin, 'mgr.site', 'manager')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [sup_id]}).status_code == 200
    ok(save(mgr, 'setting', {'project_id': pid, 'enabled': True}))
    yield {'pid': pid, 'other': other, 'sup': sup, 'sup_id': sup_id, 'mgr': mgr, 'mgr_id': mgr_id, 'admin': admin}
    sup.close()
    mgr.close()


def home(client, pid):
    r = client.get('/api/site/home', params={'project_id': pid})
    assert r.status_code == 200, r.text
    return r.json()


def status(rid):
    with SessionLocal() as db:
        return db.get(FlexibleRecord, rid).data['issue_status']


def report_snag(site, **more):
    return ok(save(site['sup'], 'snag', {'project_id': site['pid'], 'title': 'Shutter gap', 'severity': 'High', **more}))


def test_every_project_starts_switched_off_and_only_a_manager_switches_it(site):
    sup, admin = site['sup'], site['admin']
    ok(save(admin, 'setting', {'project_id': site['pid'], 'enabled': False}))
    assert home(sup, site['pid'])['project'] == {'id': site['pid'], 'name': 'Juniper Villa Site', 'on': False}
    assert save(sup, 'snag', {'project_id': site['pid'], 'title': 'Gap'}).status_code == 422
    assert photo(sup, site['pid'], 'snag', 1, owner_id=1).status_code == 409
    assert save(sup, 'setting', {'project_id': site['pid'], 'enabled': True}).status_code == 403
    assert home(admin, site['other'])['project']['on'] is False


def test_a_snag_is_fixed_by_one_person_and_checked_by_another(site):
    sup, mgr, pid = site['sup'], site['mgr'], site['pid']
    rid = report_snag(site, detail='Left side', place='Master bedroom', due_date='2030-01-05')
    step = lambda who, name, **k: save(who, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': name, **k})  # noqa: E731
    no_photo = step(sup, 'fixed')
    assert no_photo.status_code == 422 and 'photo' in no_photo.text
    assert photo(sup, pid, 'snag', 2, owner_id=rid, slot='after').status_code == 200
    ok(step(sup, 'fixed', note='Planed and refitted'))
    assert status(rid) == 'Resolved'
    assert step(sup, 'verified').status_code == 403                     # a supervisor never checks
    assert step(mgr, 'sent_back').status_code == 422                    # a reason is needed
    ok(step(mgr, 'sent_back', note='Still 2 mm open'))
    assert status(rid) == 'In progress' and home(sup, pid)['project']['snags'][0]['sent_back'] == 'Still 2 mm open'
    again = step(sup, 'fixed')
    assert again.status_code == 422 and 'photo' in again.text           # the old photo does not show the new fix
    assert photo(sup, pid, 'snag', 3, owner_id=rid, slot='after').status_code == 200
    ok(step(sup, 'fixed'))
    ok(step(mgr, 'verified'))
    assert status(rid) == 'Closed'
    assert photo(sup, pid, 'snag', 4, owner_id=rid, slot='after').status_code == 409      # a verified snag's photos are settled
    assert step(mgr, 'verified').status_code == 422                     # already done
    ok(step(mgr, 'reopened', note='Opened again after rain'))
    assert status(rid) == 'Open'
    detail = sup.get(f'/api/site/snags/{rid}').json()
    assert [s['step'] for s in detail['steps']] == ['reported', 'fixed', 'sent_back', 'fixed', 'verified', 'reopened']
    assert detail['snag']['place'] == 'Master bedroom' and detail['has_after_photo'] is False
    with SessionLocal() as db:
        assert db.scalar(select(func.count(UniversalRecordRevision.id)).where(UniversalRecordRevision.record_id == rid)) == 6
        assert db.scalar(select(func.count(ApprovalTicket.id)).where(ApprovalTicket.status != 'committed')) == 0     # nothing is left waiting


def test_nobody_checks_a_snag_they_fixed_themselves(site):
    mgr, pid = site['mgr'], site['pid']
    rid = report_snag(site)
    assert photo(mgr, pid, 'snag', 5, owner_id=rid, slot='after').status_code == 200
    ok(save(mgr, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'fixed'}))
    own = save(mgr, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'verified'})
    assert own.status_code == 422 and 'Somebody else' in own.text
    ok(save(site['admin'], 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'verified'}))


def test_sending_the_same_save_twice_saves_it_once(site):
    data = {'project_id': site['pid'], 'title': 'Skirting joint open'}
    first, second = save(site['sup'], 'snag', data, 'same-key-0001'), save(site['sup'], 'snag', data, 'same-key-0001')
    assert ok(first) == ok(second)
    assert save(site['sup'], 'snag', {**data, 'title': 'Something else'}, 'same-key-0001').status_code == 409
    assert len(home(site['sup'], site['pid'])['project']['snags']) == 1


def test_a_photo_can_name_its_snag_by_the_key_it_was_saved_with(site):
    sup, pid = site['sup'], site['pid']
    early = photo(sup, pid, 'snag', 6, owner_key='later-key-0001', slot='before')
    assert early.status_code == 425                                     # not saved yet: the phone keeps the photo and tries again
    rid = ok(save(sup, 'snag', {'project_id': pid, 'title': 'Tile chipped'}, 'later-key-0001'))
    sent = photo(sup, pid, 'snag', 6, owner_key='later-key-0001', slot='before')
    assert sent.status_code == 200 and sent.json()['owner_id'] == rid
    assert photo(sup, pid, 'snag', 6, owner_key='later-key-0001', slot='before').json()['id'] == sent.json()['id']       # sent twice, kept once
    assert photo(site['mgr'], pid, 'snag', 6, owner_key='later-key-0001').status_code == 425                            # a key is personal


def test_a_checklist_keeps_its_version_and_a_failed_line_makes_one_snag(site):
    sup, mgr, pid = site['sup'], site['mgr'], site['pid']
    lines = ['Level checked', 'Joints filled', 'Light cut-outs match the drawing']
    assert save(sup, 'checklist', {'name': 'False ceiling', 'items': lines}).status_code == 403
    tid = ok(save(mgr, 'checklist', {'name': 'False ceiling', 'trade': 'Ceiling', 'items': lines}))
    assert save(sup, 'check', {'project_id': pid, 'template_id': tid, 'answers': [{'item': 1, 'result': 'fail'}]}).status_code == 422   # say what is wrong
    cid = ok(save(sup, 'check', {'project_id': pid, 'template_id': tid, 'place': 'Living room',
                                 'answers': [{'item': 0, 'result': 'pass'}, {'item': 1, 'result': 'fail', 'note': 'Open near the beam'}]}))
    ok(save(mgr, 'checklist', {'name': 'false  Ceiling', 'items': ['Only one line now']}))
    project = home(sup, pid)['project']
    assert [(t['version'], t['items']) for t in project['checklists']] == [(2, ['Only one line now'])]
    check = project['checks'][0]
    assert check['version'] == 1 and [i['result'] for i in check['items']] == ['pass', 'fail', '']
    made = {'project_id': pid, 'title': 'Open near the beam', 'source': 'check', 'source_id': cid, 'source_item': 1}
    rid = ok(save(sup, 'snag', made))
    assert save(sup, 'snag', made).status_code == 422
    assert save(sup, 'snag', {**made, 'source_item': 0}).status_code == 422                    # a passed line is not a snag
    ok(save(sup, 'check', {'project_id': pid, 'check_id': cid, 'answers': [{'item': 1, 'result': 'pass', 'note': ''}]}))
    line = home(sup, pid)['project']['checks'][0]['items'][1]
    assert line['result'] == 'pass' and line['snag_id'] == rid
    with SessionLocal() as db:
        assert db.scalar(select(func.count(SiteCheckAnswer.id)).where(SiteCheckAnswer.item_no == 1)) == 2      # the first answer is still there
    assert photo(sup, pid, 'check', 7, owner_id=cid, item_no=1).status_code == 200


def test_a_report_keeps_its_fields_and_reads_like_the_older_ones(site):
    sup, pid = site['sup'], site['pid']
    body = {'project_id': pid, 'date': '2026-01-05', 'work_done': 'Ceiling framing', 'people': 9, 'problems': 'Ply was late'}
    assert save(sup, 'report', {**body, 'date': '2999-01-01'}).status_code == 422
    assert save(sup, 'report', {**body, 'people': '9'}).status_code == 422
    rid = ok(save(sup, 'report', body))
    assert photo(sup, pid, 'report', 8, owner_id=rid).status_code == 200
    with SessionLocal() as db:
        assert db.get(SiteReport, rid).note == 'Work done today: Ceiling framing\nPeople on site: 9\nDelays or problems: Ply was late'
    row = home(sup, pid)['project']['reports'][0]
    assert row['people'] == 9 and row['problems'] == 'Ply was late' and len(row['photos']) == 1
    assert any(r['id'] == rid for r in sup.get('/api/site-reports').json())       # the older list shows it too


def test_people_see_and_change_only_their_own_projects(site):
    sup, admin, other = site['sup'], site['admin'], site['other']
    ok(save(admin, 'setting', {'project_id': other, 'enabled': True}))
    hidden = ok(save(admin, 'snag', {'project_id': other, 'title': 'Hidden snag'}))
    assert sup.get('/api/site/home', params={'project_id': other}).status_code == 404
    assert 'Cedar Hidden' not in sup.get('/api/site/home').text
    assert sup.get(f'/api/site/snags/{hidden}').status_code == 404
    assert save(sup, 'snag', {'project_id': other, 'title': 'x'}).status_code == 404
    assert photo(sup, other, 'snag', 9, owner_id=hidden).status_code == 404
    assert photo(sup, site['pid'], 'snag', 9, owner_id=hidden).status_code == 404             # not through another project either
    assert save(sup, 'snag_step', {'project_id': site['pid'], 'record_id': hidden, 'step': 'started'}).status_code == 422
    rid = ok(save(admin, 'report', {'project_id': other, 'date': '2026-01-05', 'work_done': 'x', 'people': 1}))
    pic = photo(admin, other, 'report', 10, owner_id=rid).json()['url']
    assert admin.get(pic).status_code == 200 and sup.get(pic).status_code == 404
    for role in ('accounts', 'viewer'):
        who, _ = staff(admin, f'{role}.site', role)
        try:
            assert who.get('/api/site/home').status_code == 403 and who.get(pic).status_code == 404
        finally:
            who.close()


def test_history_and_photos_cannot_be_rewritten(site):
    rid = report_snag(site)
    ok(save(site['sup'], 'snag_step', {'project_id': site['pid'], 'record_id': rid, 'step': 'started'}))
    with SessionLocal() as db:
        event = db.scalar(select(SiteSnagEvent))
        event.note = 'changed'
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()
    with SessionLocal() as db:
        db.info['write_source'] = 'api:POST /api/site/photos'
        db.add(SitePhoto(project_id=site['pid'], owner_kind='report', owner_id=1, user_id=site['sup_id'], sha256='0' * 64, media_type='image/png', size_bytes=1))
        db.flush()
        db.scalar(select(SitePhoto)).filename = 'other.png'
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()


def test_a_saved_site_change_is_not_undone_from_behind(site):
    report_snag(site)
    with SessionLocal() as db:
        ticket = db.scalar(select(func.max(ApprovalTicket.id)))
    assert write(site['admin'], 'post', f'/api/tickets/{ticket}/reverse', {'reason': 'Fictional'}).status_code in (409, 422)


def test_the_new_tables_come_with_an_upgrade_of_an_older_database(admin):
    from sqlalchemy import inspect, text

    from studioos.migrations import LATEST_VERSION, apply_migrations
    names = {'site_settings', 'site_snags', 'site_snag_events', 'site_check_templates', 'site_checks', 'site_check_answers', 'site_report_details', 'site_photos'}
    fresh = {n: {c['name'] for c in inspect(engine).get_columns(n)} for n in names}
    with engine.begin() as conn:
        for name in ('site_check_answers', 'site_checks', 'site_check_templates', 'site_snag_events', 'site_snags', 'site_settings', 'site_report_details', 'site_photos'):
            conn.execute(text(f'DROP TABLE {name}'))
        conn.execute(text('DELETE FROM schema_migrations WHERE version >= 108'))
    apply_migrations(engine)
    assert {n: {c['name'] for c in inspect(engine).get_columns(n)} for n in names} == fresh
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
