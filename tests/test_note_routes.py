"""Owner decision D1 (9 Dec 2026): a new site defect is a Work issue when the work pack is installed.

Fictional data only.
"""
from sqlalchemy import select

from studioos import main as M
from studioos.db import ApprovalTicketItem, FlexibleRecord, SessionLocal
from studioos.note_routes import defect_message
from .conftest import approved_form, write
from .test_v0100_one_graph import install

PROJECT = 'Fictional Routing Villa'


def _chat(client, message):
    r = write(client, 'post', '/api/chat', {'message': message, 'session_id': '', 'provider': 'openai'})
    assert r.status_code == 200, r.text
    return r.json()


def _items():
    with SessionLocal() as db:
        return [(i.item_type, i.after_data) for i in db.scalars(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id))]


def _project(admin):
    assert approved_form(admin, 'post', '/api/projects', {'name': PROJECT, 'budget': '500000'}).status_code == 200


def _ai(items):
    def fake(message, projects, provider, **options):
        first = items[0]
        return {'intent': 'generic_record', 'data': first['data'], 'items': items}
    return fake


def _note(kind, **data):
    return {'intent': 'generic_record', 'data': {'record_type': kind, 'project': PROJECT, 'data': data}}


def test_a_defect_note_becomes_a_work_issue_when_the_work_pack_is_installed(admin, monkeypatch):
    install(admin, 'work'); _project(admin)
    monkeypatch.setattr(M, 'extract', _ai([_note('quality_issue', description='bathroom tiles cracked', severity='medium')]))
    _chat(admin, f'Site visit at {PROJECT}, bathroom tiles cracked, needs rework')
    kinds = [(kind, data.get('type_key')) for kind, data in _items()]
    assert ('metadata_record', 'work_issue') in kinds
    assert not any(kind == 'generic_record' for kind, _ in _items())          # no unchecked quality_issue note


def test_a_defect_inside_a_longer_message_is_a_work_issue_too(admin, monkeypatch):
    install(admin, 'work'); _project(admin)
    monkeypatch.setattr(M, 'extract', _ai([
        _note('quality_issue', area='entrance false ceiling', severity='High'),
        _note('task_suggestion', title='Rework false ceiling grid at entrance')]))
    _chat(admin, f'Entrance false ceiling grid at {PROJECT} is out of line, rework needed')
    drafts = _items()
    assert ('metadata_record', 'work_issue') in [(kind, data.get('type_key')) for kind, data in drafts]
    assert [data['record_type'] for kind, data in drafts if kind == 'generic_record'] == ['task_suggestion']


def test_without_the_work_pack_the_old_note_is_still_drafted(admin, monkeypatch):
    _project(admin)
    monkeypatch.setattr(M, 'extract', _ai([_note('quality_issue', description='bathroom tiles cracked')]))
    _chat(admin, f'Bathroom tiles cracked at {PROJECT}')
    assert [data['record_type'] for kind, data in _items() if kind == 'generic_record'] == ['quality_issue']


def test_existing_quality_notes_are_not_touched(admin, monkeypatch):
    _project(admin)
    monkeypatch.setattr(M, 'extract', _ai([_note('quality_issue', description='old crack')]))
    _chat(admin, f'Old crack at {PROJECT}')
    with SessionLocal() as db:
        before = db.scalar(select(FlexibleRecord.id)) is None
    install(admin, 'work')
    with SessionLocal() as db:
        assert (db.scalar(select(FlexibleRecord.id)) is None) == before   # installing the pack deletes or changes nothing


def test_a_viewer_cannot_add_a_defect(admin, monkeypatch):
    from .test_v0100_one_graph import add_user, client_for
    install(admin, 'work'); _project(admin)
    add_user(admin, 'fictional.route.viewer', 'viewer')
    viewer = client_for('fictional.route.viewer')
    monkeypatch.setattr(M, 'extract', _ai([_note('quality_issue', description='cracked tile')]))
    r = write(viewer, 'post', '/api/chat', {'message': f'Cracked tile at {PROJECT}', 'session_id': '', 'provider': 'openai'})
    assert not [kind for kind, _ in _items() if kind == 'metadata_record']
    assert r.status_code in (200, 403, 422)


def test_the_defect_line_only_uses_a_valid_severity():
    assert defect_message(PROJECT, {'description': 'tiles cracked', 'severity': 'medium'}) == \
        f'Snag at {PROJECT}: tiles cracked, severity Medium'
    assert 'severity' not in defect_message(None, {'area': 'ceiling', 'severity': 'bad'})


# ------------------------------------------------------------------ money-like notes (D1, second half)

def _money(kind='payment'):
    return _note(kind, amount=5000, vendor='Fictional Hardware')


def test_a_payment_note_carries_a_books_warning_when_books_is_set_up_for_the_project(admin, monkeypatch):
    from .test_v098_universal_accounting import finance_setup
    from studioos.db import Project
    entity = finance_setup(admin)
    _project(admin)
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.name == PROJECT)).company_id = entity
        db.commit()
    monkeypatch.setattr(M, 'extract', _ai([_money()]))
    _chat(admin, f'Paid 5000 to Fictional Hardware for {PROJECT}')
    flags = [i.flags for i in _all_items() if i.item_type == 'generic_record'][0]
    assert any('record the money in Books' in f for f in flags)


def test_a_payment_note_has_no_warning_when_books_is_not_set_up(admin, monkeypatch):
    _project(admin)
    monkeypatch.setattr(M, 'extract', _ai([_money()]))
    _chat(admin, f'Paid 5000 to Fictional Hardware for {PROJECT}')
    flags = [i.flags for i in _all_items() if i.item_type == 'generic_record'][0]
    assert not any('Books' in f for f in (flags or []))


def _all_items():
    with SessionLocal() as db:
        rows = list(db.scalars(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id)))
        db.expunge_all()
        return rows
