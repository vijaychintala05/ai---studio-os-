"""Site work on the server: on unless a manager switches it off, a snag is fixed by one person and checked by another, checklists keep the version they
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


def test_every_project_starts_switched_on_and_only_a_manager_switches_it(site):
    sup, admin = site['sup'], site['admin']
    assert home(admin, site['other'])['project']['on'] is True          # nobody ever touched the switch here
    ok(save(admin, 'snag', {'project_id': site['other'], 'title': 'Fictional first-day snag', 'place': 'Hall'}))
    ok(save(admin, 'setting', {'project_id': site['pid'], 'enabled': False}))
    assert home(sup, site['pid'])['project'] == {'id': site['pid'], 'name': 'Juniper Villa Site', 'on': False}
    assert save(sup, 'snag', {'project_id': site['pid'], 'title': 'Gap'}).status_code == 422
    assert photo(sup, site['pid'], 'snag', 1, owner_id=1).status_code == 409
    assert save(sup, 'setting', {'project_id': site['pid'], 'enabled': True}).status_code == 403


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
    names = {'site_settings', 'site_snags', 'site_snag_events', 'site_check_templates', 'site_checks', 'site_check_answers', 'site_report_details', 'site_photos', 'site_report_workers', 'site_report_lines',
             'drawing_site_use', 'drawing_use_log', 'drawing_pins', 'drawing_pin_reviews', 'drawing_lineups', 'photo_markups'}
    fresh = {n: {c['name'] for c in inspect(engine).get_columns(n)} for n in names}
    with engine.begin() as conn:
        for name in ('site_report_lines', 'site_report_workers', 'photo_markups', 'drawing_pin_reviews', 'drawing_pins', 'drawing_lineups', 'drawing_use_log', 'drawing_site_use', 'site_check_answers', 'site_checks', 'site_check_templates', 'site_snag_events', 'site_snags', 'site_settings', 'site_report_details', 'site_photos'):
            conn.execute(text(f'DROP TABLE {name}'))
        conn.execute(text('DELETE FROM schema_migrations WHERE version >= 108'))
    apply_migrations(engine)
    assert {n: {c['name'] for c in inspect(engine).get_columns(n)} for n in names} == fresh
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION


# ---------------------------------------------------------------- drawings

def sheet_pdf(x=100, pages=1):
    from io import BytesIO

    from reportlab.pdfgen.canvas import Canvas
    out = BytesIO()
    c = Canvas(out, pagesize=(1190, 842))
    for _ in range(pages):
        c.rect(x, 600, 100, 100, stroke=0, fill=1)
        c.showPage()
    c.save()
    return out.getvalue()


@pytest.fixture
def drawings(site, tmp_path, monkeypatch):
    from tests.test_intake_document_files import _up, propose as intake, save as keep
    monkeypatch.setenv('STUDIOOS_INTAKE_DIR', str(tmp_path / 'files' / 'intake'))
    admin, pid = site['admin'], site['pid']

    def revision(name, x, no='A-101', project=pid):
        upload = _up(admin, f'{name}.pdf', sheet_pdf(x, 2)).json()
        doc = keep(admin, intake(admin, 'intake_file_accept', {'intake_id': upload['id'], 'name': f'{name}.pdf', 'project_id': project}))['id']
        r = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': project, 'drawing_no': no, 'title': 'Ceiling plan', 'revision': name, 'status': 'approved', 'document_id': doc})
        assert r.status_code == 200, r.text
        return r.json()['drawing']['id']
    return {**site, 'revision': revision, 'r1': revision('R1', 100), 'r2': revision('R2', 700, 'a-101  ')}


def use(client, d, rid):
    return save(client, 'drawing_use', {'project_id': d['pid'], 'drawing_id': rid})


def test_one_revision_is_in_use_and_the_older_one_reads_replaced(drawings):
    d, admin, pid = drawings, drawings['admin'], drawings['pid']
    assert use(d['sup'], d, d['r1']).status_code == 403
    ok(use(d['mgr'], d, d['r1']))
    assert use(d['mgr'], d, d['r1']).status_code == 422                                     # already in use
    ok(use(d['mgr'], d, d['r2']))
    group = home(d['sup'], pid)['project']['drawings']
    assert len(group) == 1 and group[0]['in_use_id'] == d['r2']                             # "a-101" and "A-101" are one drawing
    assert {r['id']: (r['in_use'], r['replaced']) for r in group[0]['revisions']} == {d['r2']: (True, False), d['r1']: (False, True)}
    from studioos.sitework_models import DrawingUseLog
    with SessionLocal() as db:
        assert [(x.drawing_id, x.replaced_id) for x in db.scalars(select(DrawingUseLog).order_by(DrawingUseLog.id))] == [(d['r1'], None), (d['r2'], d['r1'])]
    patch = lambda rid, **v: write(admin, 'patch', f'/api/work-mgmt/drawings/{rid}', v)     # noqa: E731
    assert patch(d['r2'], status='draft').status_code == 409                                # the one in use is settled
    assert patch(d['r2'], notes='Seen by the client').status_code == 200
    r3 = d['revision']('R3', 300)
    assert patch(r3, status='issued_gfc').status_code == 409                                # the older form cannot go round the rule


def test_an_architect_asks_and_a_manager_decides(drawings):
    d = drawings
    arch, arch_id = staff(d['admin'], 'arch.site', 'architect')
    try:
        assert write(d['admin'], 'put', f"/api/projects/{d['pid']}/members", {'user_ids': [d['sup_id'], arch_id]}).status_code == 200
        asked = use(arch, d, d['r1'])
        assert asked.status_code == 200 and asked.json()['saved'] is False
        first = home(arch, d['pid'])['project']['drawings'][0]
        assert first['in_use_id'] is None and any(r['asked'] for r in first['revisions'])
        done = write(d['mgr'], 'post', f"/api/tickets/{asked.json()['ticket_id']}/approve-and-save", {})
        assert done.status_code == 200, done.text
        assert home(arch, d['pid'])['project']['drawings'][0]['in_use_id'] == d['r1']
    finally:
        arch.close()


def test_the_older_drawing_form_is_unchanged_while_site_work_is_off(drawings):
    d, admin = drawings, drawings['admin']
    ok(save(admin, 'setting', {'project_id': d['pid'], 'enabled': False}))
    assert write(admin, 'patch', f"/api/work-mgmt/drawings/{d['r1']}", {'status': 'issued_gfc'}).status_code == 200


def test_pins_never_move_by_themselves(drawings):
    d, sup, pid = drawings, drawings['sup'], drawings['pid']
    ok(use(d['mgr'], d, d['r1']))
    place = lambda x: {'drawing_id': d['r1'], 'page': 1, 'x': x, 'y': 20000}  # noqa: E731
    a, b, c = (ok(save(sup, 'snag', {'project_id': pid, 'title': f'Pin {n}', 'pin': place(n * 1000)})) for n in range(3))
    assert save(sup, 'snag', {'project_id': pid, 'title': 'Bad', 'pin': {**place(1), 'x': 100001}}).status_code == 422
    assert save(sup, 'pin', {'project_id': pid, 'record_id': a, 'pin': place(5)}).status_code == 422                # one place for each drawing
    ok(use(d['mgr'], d, d['r2']))
    newest = next(r for r in home(sup, pid)['project']['drawings'][0]['revisions'] if r['in_use'])
    assert newest['pins'] == [] and [p['snag_id'] for p in newest['review']] == [a, b, c]
    ids = {p['snag_id']: p['id'] for p in newest['review']}
    decide = {'project_id': pid, 'drawing_id': d['r2'], 'decisions': [{'pin_id': ids[a], 'decision': 'same'},
              {'pin_id': ids[b], 'decision': 'move', 'page': 1, 'x': 70000, 'y': 30000}, {'pin_id': ids[c], 'decision': 'leave'}]}
    ok(save(sup, 'pin_review', decide))
    after = next(r for r in home(sup, pid)['project']['drawings'][0]['revisions'] if r['in_use'])
    assert after['review'] == [] and [(p['snag_id'], p['x']) for p in after['pins']] == [(a, 0), (b, 70000)]
    assert save(sup, 'pin_review', decide).status_code == 422                                # already decided
    old = next(r for r in home(sup, pid)['project']['drawings'][0]['revisions'] if not r['in_use'])
    assert len(old['pins']) == 3                                                              # the older sheet still shows where they were


def test_pages_are_served_only_to_the_project_and_a_comparison_can_be_lined_up(drawings):
    d, sup, admin = drawings, drawings['sup'], drawings['admin']
    base = f"/api/site/drawings/{d['r1']}"
    sheet = sup.get(base + '/sheet', params={'page': 2})
    assert sheet.status_code == 200, sheet.text
    assert sheet.json()['pages'] == 2 and sheet.json()['levels'][-1]['w'] == 6000
    tile = sup.get(base + '/tile', params={'page': 2, 'level': 0, 'col': 0, 'row': 0})
    assert tile.status_code == 200 and tile.content[:4] == b'\x89PNG'
    assert sup.get(base + '/sheet', params={'page': 3}).status_code == 422
    assert sup.get(base + '/tile', params={'page': 1, 'level': 0, 'col': 99, 'row': 0}).status_code == 404
    both = {'against': d['r2']}
    first = sup.get(base + '/sheet', params=both)
    assert first.status_code == 200 and first.json()['fit'] is None
    points = [[0.1, 0.1], [0.9, 0.9], [0.1, 0.1], [0.8, 0.9]]
    line = {'project_id': d['pid'], 'drawing_id': d['r1'], 'other_id': d['r2'], 'page': 1, 'other_page': 1}
    assert save(sup, 'lineup', {**line, 'points': [[0.1, 0.1], [0.1, 0.1], [0, 0], [1, 1]]}).status_code == 422
    ok(save(sup, 'lineup', {**line, 'points': points}))
    second = sup.get(base + '/sheet', params=both).json()
    assert second['fit'] == points and second['key'] != first.json()['key']
    off, _ = staff(admin, 'off.site', 'site_engineer')
    try:
        for path in ('/sheet', '/tile?level=0&col=0&row=0'):
            assert off.get(base + path).status_code == 404
    finally:
        off.close()


# ---------------------------------------------------------------- drawing over a photo

ARROW = {'t': 'arrow', 'c': 0, 'p': [100, 100, 500, 400]}


def test_a_drawing_is_kept_beside_the_photo_and_never_changes_it(site):
    sup, mgr, pid = site['sup'], site['mgr'], site['pid']
    rid = report_snag(site)
    sent = photo(sup, pid, 'snag', 40, owner_id=rid, slot='before', markup={'height': 750, 'shapes': [ARROW]}).json()
    before = sup.get(sent['url']).content
    shown = lambda: home(sup, pid)['project']['snags'][0]['photos'][0]['markup']  # noqa: E731
    assert shown() == {'height': 750, 'shapes': [ARROW]}
    mark = lambda who, shapes, kind='snag', pic=None, height=750: write(who, 'post', '/api/site/markups', {'photo_kind': kind, 'photo_id': pic or sent['id'], 'markup': {'height': height, 'shapes': shapes}})  # noqa: E731
    word = {'t': 'text', 'c': 1, 'p': [10, 20], 's': ' Seal this gap '}
    assert mark(mgr, [ARROW, word]).status_code == 200
    assert shown()['shapes'][1]['s'] == 'Seal this gap' and sup.get(sent['url']).content == before
    for bad in ([{**ARROW, 't': 'script'}], [{**ARROW, 'c': 9}], [{**ARROW, 'p': [0, 0, 1001, 5]}], [{**ARROW, 'p': [0, 0, 5, 751]}], [{**ARROW, 'p': [1.5, 0, 2, 2]}],
                [{**word, 's': 'x' * 61}], [{**ARROW, 's': 'words'}], [{**ARROW, 'extra': 1}], [ARROW] * 41, 'none'):
        assert mark(sup, bad).status_code == 422, bad
    assert mark(sup, []).status_code == 200 and shown() is None                                  # taken away again; the earlier ones stay in history
    from studioos.sitework_models import PhotoMarkup
    with SessionLocal() as db:
        assert db.scalar(select(func.count(PhotoMarkup.id))) == 3
    assert photo(sup, pid, 'snag', 41, owner_id=rid, slot='after').status_code == 200
    ok(save(sup, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'fixed'}))
    ok(save(mgr, 'snag_step', {'project_id': pid, 'record_id': rid, 'step': 'verified'}))
    assert mark(sup, [ARROW]).status_code == 409                                                  # a verified snag is settled
    off, _ = staff(site['admin'], 'off.mark', 'site_engineer')
    try:
        assert mark(off, [ARROW]).status_code == 404
    finally:
        off.close()


# ---------------------------------------------------------------- the list on paper

def words_of(pdf):
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(pdf) as doc:
        return '\n'.join(page.get_textpage().get_text_range() for page in doc)


def test_the_snag_list_as_a_pdf(site):
    sup, pid = site['sup'], site['pid']
    rid = report_snag(site, detail='Left side only')
    report_snag(site, title='Second one')
    assert photo(sup, pid, 'snag', 60, owner_id=rid, slot='before', markup={'height': 1000, 'shapes': [ARROW, {'t': 'text', 'c': 1, 'p': [5, 50], 's': 'Here'}]}).status_code == 200
    get = lambda who=sup, **q: who.get('/api/site/snags.pdf', params={'project_id': pid, **q})  # noqa: E731
    short, full = get(), get(photos=True)
    assert short.status_code == full.status_code == 200 and short.headers['content-type'] == 'application/pdf'
    assert 'Shutter gap' in words_of(short.content) and 'Second one' in words_of(short.content)
    text = words_of(full.content)
    assert 'Left side only' in text and 'Before' in text
    assert 'Nothing is on this list' in words_of(get(show='done').content) and get(show='nonsense').status_code == 422
    assert sup.get('/api/site/snags.pdf', params={'project_id': site['other']}).status_code == 404
    acc, _ = staff(site['admin'], 'acc.pdf', 'accounts')
    try:
        assert get(acc).status_code == 403
    finally:
        acc.close()


def test_the_weekly_list_goes_to_managers_once_and_to_nobody_outside(site):
    import datetime as dt

    from studioos.business_notices import weekly_snag_lists
    from studioos.db import NotificationEvent
    report_snag(site, due_date='2026-01-01')
    monday = dt.date(2026, 1, 5)
    with SessionLocal() as db:
        assert weekly_snag_lists(db, monday + dt.timedelta(days=1)) == 0
        assert weekly_snag_lists(db, monday) == 2 and weekly_snag_lists(db, monday) == 0          # the manager and the owner, once
        rows = db.scalars(select(NotificationEvent).where(NotificationEvent.title == 'The weekly snag list is ready')).all()
        assert {r.recipient_id for r in rows} & {site['sup_id']} == set() and '1 open snag, 1 overdue' in rows[0].body
        assert rows[0].link == '/#/sitework'                       # opening a PDF in place of the app would leave an iPhone with no way back
        db.rollback()
