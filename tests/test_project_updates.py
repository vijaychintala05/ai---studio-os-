"""Written project updates, pinned projects and the waiting-on-client list. Fictional data only."""
import pytest
from sqlalchemy import select, text

from studioos.db import Audit, Base, SessionLocal
from studioos.work_models import ProjectUpdate
from tests.conftest import write
from tests.test_books_ageing_due_date import _invoice
from tests.test_books_balance_consistency import _setup_with_chart
from tests.test_client_portal_content import _deliverable, _doc, pack, real_file  # noqa: F401
from tests.test_personal_tasks_and_panel import _make_logged_in_user


def _project(admin, name='Fictional Courtyard House'):
    from tests.test_client_portal_foundation import _setup
    return _setup(admin)[0]


def _post(client, pid, done='Fictional tiles chosen', health='at_risk', next_step='Order them'):
    return write(client, 'post', f'/api/projects/{pid}/updates', {'health': health, 'done': done, 'next_step': next_step})


def test_update_is_saved_listed_newest_first_and_shown_on_the_register(admin):
    pid = _project(admin)
    assert _post(admin, pid, 'First', 'on_track').status_code == 200
    assert _post(admin, pid, 'Second').status_code == 200
    got = admin.get(f'/api/projects/{pid}/updates').json()
    assert [u['done'] for u in got['updates']] == ['Second', 'First'] and got['can_post'] is True
    row = next(p for p in admin.get('/api/projects/register').json()['projects'] if p['id'] == pid)
    assert row['update']['health_words'] == 'At risk' and 'pinned' not in row
    books = _make_logged_in_user(admin, 'fict_books_updates', 'accounts', 'Fictional Books')
    seen = books.get(f'/api/projects/{pid}/updates').json()
    assert seen['updates'] == [] and seen['can_read'] is False
    assert all('update' not in p for p in books.get('/api/projects/register').json()['projects'])
    with SessionLocal() as db:
        assert db.scalars(select(Audit).where(Audit.entity_type == 'project_update')).all()
    assert _post(admin, pid, '   ').status_code == 422


def test_an_update_is_permanent_and_the_ai_cannot_write_one(admin):
    pid = _project(admin)
    saved = _post(admin, pid).json()
    for source in ('chat:test', 'api:POST /api/projects/1/updates'):
        with SessionLocal() as db:
            db.info['write_source'] = source
            db.get(ProjectUpdate, saved['id']).done = 'Rewritten'
            with pytest.raises(PermissionError):
                db.flush()


def test_only_people_on_the_project_and_the_right_roles(admin):
    pid = _project(admin)
    site = _make_logged_in_user(admin, 'fict_site_updates', 'site_engineer', 'Fictional Site')
    assert site.get(f'/api/projects/{pid}/updates').status_code == 404            # not on the project: it is not confirmed
    assert _post(site, pid).status_code == 404
    uid = next(u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fict_site_updates')
    assert write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]}).status_code == 200
    assert site.get(f'/api/projects/{pid}/updates').json()['can_post'] is False
    assert _post(site, pid).status_code == 403
    assert site.get(f'/api/projects/{pid}/waiting').json() == {}                  # no client files and no money for this role


def test_pin_belongs_to_one_person(admin):
    pid = _project(admin)
    for _ in range(2):
        assert write(admin, 'put', f'/api/projects/{pid}/pin', {'pinned': True}).status_code == 200
    assert admin.get(f'/api/projects/{pid}/updates').json()['pinned'] is True
    other = _make_logged_in_user(admin, 'fict_pin_manager', 'manager', 'Fictional Manager')
    assert other.get(f'/api/projects/{pid}/updates').json()['pinned'] is False
    assert write(admin, 'put', f'/api/projects/{pid}/pin', {'pinned': False}).status_code == 200
    assert admin.get(f'/api/projects/{pid}/updates').json()['pinned'] is False


def test_waiting_lists_files_awaiting_approval(admin, pack, real_file):  # noqa: F811
    pid = _project(admin)
    values = {'title': 'Fictional kitchen render', 'kind': 'Render', 'file': _doc(pid), 'release': 'Final',
              'shared_with_client': True, 'needs_client_approval': True}
    from tests.test_v098_universal_accounting import propose, save
    save(admin, propose(admin, 'metadata_record', {'type_key': 'client_deliverable', 'project_id': pid, 'values': values}))
    _deliverable(admin, pid, _doc(pid, n=2), 'Shared, no approval asked')
    got = admin.get(f'/api/projects/{pid}/waiting').json()
    assert [a['title'] for a in got['approvals']] == ['Fictional kitchen render'] and got['approvals'][0]['since']
    assert got['payments'] == []


def test_waiting_lists_unpaid_invoices_for_money_roles_only(admin):
    entity, pid, _ = _setup_with_chart(admin)
    client = write(admin, 'post', '/api/books/parties', {'kind': 'client', 'name': 'Fictional Client'})
    cid = client.json()['id'] if client.status_code == 200 and 'id' in client.json() else None
    if cid is None:
        from studioos.db import Party
        with SessionLocal() as db:
            party = Party(kind='client', name='Fictional Waiting Client'); db.add(party); db.commit(); cid = party.id
    owed = _invoice(admin, entity, cid, pid, 'WAIT-1', invoice_days_ago=10, due_in=-3)
    got = admin.get(f'/api/projects/{pid}/waiting').json()
    assert [(p['number'], p['owed_paise']) for p in got['payments']] == [('WAIT-1', owed)]
    architect = _make_logged_in_user(admin, 'fict_arch_wait', 'architect', 'Fictional Architect')
    uid = next(u['id'] for u in admin.get('/api/users').json() if u['username'] == 'fict_arch_wait')
    write(admin, 'put', f'/api/projects/{pid}/members', {'user_ids': [uid]})
    assert 'payments' not in architect.get(f'/api/projects/{pid}/waiting').json()


def test_sensy_reads_what_the_screens_show(admin):
    from studioos.db import User
    from studioos.mcp_routes import TOOLS
    pid = _project(admin)
    closed = _project_closed(admin)
    assert _post(admin, pid, 'Fictional slab poured', 'off_track').status_code == 200
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.username == 'admin'))
        listed = TOOLS['list_projects'].handler(db, owner, {})['structuredContent']
        everything = TOOLS['list_projects'].handler(db, owner, {'include_closed': True})['structuredContent']
        status = TOOLS['get_project_status'].handler(db, owner, {'project': 'Villa One'})['structuredContent']
    assert closed not in [p['name'] for p in listed['projects']] and listed['closed_not_listed'] == 1
    assert closed in [p['name'] for p in everything['projects']]
    assert status['latest_update']['done'] == 'Fictional slab poured' and status['waiting_on_client'] == {'approvals': [], 'payments': []}


def _project_closed(admin, name='Fictional Closed Cafe'):
    from studioos.db import Project
    with SessionLocal() as db:
        db.add(Project(name=name, stage='Handover and closure'))
        db.commit()
    return name


def test_upgrade_adds_the_two_tables(tmp_path, monkeypatch):
    from studioos.migrations import apply_migrations
    from tests.test_v72_task_panel_schema import isolated_engine, table_shape

    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    with isolated_engine(tmp_path, 'updates') as engine:
        apply_migrations(engine)
        names = ('project_updates', 'project_pins')
        with engine.begin() as c:
            expected = {n: table_shape(c, n) for n in names}
            for n in names:
                Base.metadata.tables[n].drop(c)
            c.execute(text('DELETE FROM schema_migrations WHERE version>=120'))
        apply_migrations(engine)
        apply_migrations(engine)
        with engine.connect() as c:
            assert {n: table_shape(c, n) for n in names} == expected
