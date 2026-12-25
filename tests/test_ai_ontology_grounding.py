"""The AI's grounding in the business map: what it is shown, and what happens to what it answers.

Found in the 9 Dec 2026 audit (AI_ONTOLOGY_AUDIT.md). Fictional data only.
"""
import json

from sqlalchemy import select

from studioos import main as M
from studioos.db import ApprovalTicketItem, NewTypeInbox, SessionLocal, User
from studioos.ontology_context import build_ai_context
from studioos.providers import REFERENCE_CAP, ontology_prompt
from .conftest import approved_form, write
from .test_v0100_one_graph import install

PROJECT = 'Fictional Grounding Villa'


def _chat(client, message):
    r = write(client, 'post', '/api/chat', {'message': message, 'session_id': '', 'provider': 'openai'})
    assert r.status_code == 200, r.text
    return r.json()


def _items():
    with SessionLocal() as db:
        return [(i.item_type, i.after_data) for i in db.scalars(select(ApprovalTicketItem).order_by(ApprovalTicketItem.id))]


def _setup(admin):
    install(admin, 'work')
    assert approved_form(admin, 'post', '/api/projects', {'name': PROJECT, 'budget': '500000'}).status_code == 200


# ------------------------------------------------------------------ 1. an AI answer naming a pack type

def _fake_ai(record_type):
    def fake(message, projects, provider, **options):
        return {'intent': 'generic_record',
                'data': {'record_type': record_type, 'project': PROJECT,
                         'data': {'title': 'Bathroom tiles cracked', 'severity': 'High', 'issue_type': 'Defect'}}}
    return fake


def test_ai_answer_naming_a_pack_type_becomes_a_draft_of_that_type_not_a_new_type(admin, monkeypatch):
    """Before the fix, StudioOS said 'I don't have a place to store this yet' and started designing a new type."""
    _setup(admin)
    monkeypatch.setattr(M, 'extract', _fake_ai('work_issue'))
    reply = _chat(admin, f'Bathroom tiles are cracked at {PROJECT}, severity High, a defect')
    assert 'holding_item' not in reply, reply['reply']
    with SessionLocal() as db:
        assert db.scalar(select(NewTypeInbox.id)) is None             # nothing parked as a "new kind of record"
    drafted = [(kind, data) for kind, data in _items() if kind == 'metadata_record']
    assert len(drafted) == 1 and drafted[0][1]['type_key'] == 'work_issue'
    values = drafted[0][1]['values']
    assert values.get('severity') == 'High' and values.get('issue_type') == 'Defect'   # read against the type's own lists
    assert not any(kind == 'generic_record' for kind, _ in _items())


def test_ai_answer_may_name_the_type_by_its_title_or_alias(admin, monkeypatch):
    _setup(admin)
    monkeypatch.setattr(M, 'extract', _fake_ai('snag'))                  # 'snag' is an approved alias of work_issue
    _chat(admin, f'Bathroom tiles are cracked at {PROJECT}, severity High')
    assert [data['type_key'] for kind, data in _items() if kind == 'metadata_record'] == ['work_issue']


def test_a_viewer_still_cannot_add_a_pack_record_through_the_ai(admin, monkeypatch):
    from .test_v0100_one_graph import add_user, client_for
    _setup(admin)
    add_user(admin, 'fictional.viewer', 'viewer')
    viewer = client_for('fictional.viewer')
    monkeypatch.setattr(M, 'extract', _fake_ai('work_issue'))
    reply = _chat(viewer, f'Bathroom tiles are cracked at {PROJECT}')
    assert 'cannot add records' in reply['reply']
    assert not [kind for kind, _ in _items() if kind == 'metadata_record']


# ------------------------------------------------------------------ 2. what the AI is shown

def _reference_json(prompt):
    head = prompt.split('Approved categories and record types', 1)[1].split('):\n', 1)[1]
    return json.loads(head.split('\nChat actions for this user')[0])


def test_ai_sees_every_shipped_pack_type_and_every_governed_list_as_valid_json(admin):
    """Before the fix the JSON was cut at 4,000 characters: work_issue, the SOP types and every Schema v72 list were lost."""
    for pack in ('work', 'people', 'sops', 'client_portal'):
        install(admin, pack)
    with SessionLocal() as db:
        boss = db.scalar(select(User).where(User.username == 'admin'))
        context = build_ai_context(db, boss, None)
    reference = _reference_json(ontology_prompt(context, lambda value: value))     # parses: never cut inside the JSON
    shown = {rt['key']: rt for rt in reference['record_types']}
    assert set(shown) == {rt['key'] for rt in context['record_types']}
    assert all('fields' in rt for rt in shown.values()), 'every shipped type keeps its field details'
    issue = {f['name']: f['options'] for f in shown['work_issue']['fields'] if isinstance(f, dict)}
    assert 'Defect' in issue['issue_type'] and 'Other' in issue['issue_type'] and 'High' in issue['severity']
    for key in ('file_categories', 'drawing_disciplines', 'drawing_statuses', 'milestone_statuses', 'rfi_kinds',
                'boq_units', 'leave_kinds', 'document_statuses'):
        assert reference[key] == context[key], key
    assert not any(k.endswith('_more') for k in reference)


def test_too_many_types_drop_details_first_then_whole_names_never_half_json():
    many = {'file_categories': ['Drawing', 'Other'],
            'record_types': [{'key': f'fictional_type_{i}', 'title': f'Fictional type {i}', 'aliases': [],
                              'fields': [{'name': f'field_{j}', 'type': 'text'} for j in range(12)]} for i in range(400)]}
    reference = _reference_json(ontology_prompt(many, lambda value: value))
    assert reference['file_categories'] == ['Drawing', 'Other']
    shown = reference['record_types']
    assert 0 < len(shown) < 400 and reference['record_types_more'] == 400 - len(shown)
    assert len(json.dumps(shown, separators=(',', ':'))) <= REFERENCE_CAP
    assert [rt['key'] for rt in shown] == [f'fictional_type_{i}' for i in range(len(shown))]
