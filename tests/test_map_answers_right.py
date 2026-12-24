"""The AI's map gives right answers (check of 24 Dec 2026). Fictional data only.

* leave: the AI's copy reads approved leave from the place of record, not only from the retired table;
* suppliers: the AI is given the stored kind ("vendor"), so a search for suppliers finds them;
* questions: "What issues are open?" is answered and never drafts a new issue; "Issue GFC drawings" is not a site issue;
* ONTOLOGY.md lists every value of the work-management lists.
"""
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos import data_workspace as dw
from studioos.db import ApprovalTicketItem, Party, SessionLocal, User
from studioos.record_logic import issue_means_send_out
from studioos.time_models import WorkLeave
from studioos.work_mgmt_models import LeaveRequest
from .conftest import approved_form, write
from .test_data_workspace import world  # noqa: F401  (fixture and fictional data)
from .test_v0100_one_graph import install

PROJECT = 'Fictional Question Villa'


def _workspace(username):
    with SessionLocal() as db:
        return dw.build(db, db.scalar(select(User).where(User.username == username)))


def _add_leave():
    """One row of every state, for the site engineer and for the manager."""
    from datetime import datetime, timezone
    with SessionLocal() as db:
        site, manager = (db.scalar(select(User.id).where(User.username == name)) for name in ('site.dw', 'manager.dw'))
        for day, status in (('2026-12-01', 'approved'), ('2026-12-02', 'pending'), ('2026-12-03', 'rejected'), ('2026-12-04', 'cancelled')):
            db.add(LeaveRequest(user_id=site, kind='sick', from_date=day, to_date=day, status=status, reason='Fictional private reason'))
        db.add(LeaveRequest(user_id=manager, kind='leave', from_date='2026-12-05', to_date='2026-12-05', status='approved', half_day='first'))
        db.add(WorkLeave(user_id=site, start_date='2026-12-06', end_date='2026-12-06', kind='leave',
                         retired_at=datetime.now(timezone.utc)))
        db.commit()


def test_the_ai_reads_approved_leave_from_the_place_of_record(world):  # noqa: F811
    _add_leave()
    ws = _workspace('admin')
    try:
        rows = dw.query(ws, 'SELECT start_date, kind, half_day FROM work_leave ORDER BY start_date')['rows']
        # 2026-11-19 is the older row of the fixture; the cancelled older row and the unapproved requests are not leave.
        assert rows == [['2026-11-19', 'leave', None], ['2026-12-01', 'sick', None], ['2026-12-05', 'leave', 'first']]
        assert 'Fictional private reason' not in repr(ws.conn.execute('SELECT * FROM work_leave').fetchall())
    finally:
        ws.close()


def test_a_person_still_reads_only_their_own_leave(world):  # noqa: F811
    _add_leave()
    ws = _workspace('site.dw')
    try:
        assert [r[0] for r in dw.query(ws, 'SELECT start_date FROM work_leave ORDER BY start_date')['rows']] == ['2026-11-19', '2026-12-01']
    finally:
        ws.close()


def test_an_older_leave_row_has_no_number_that_could_cancel_someone_elses_leave(world):  # noqa: F811
    """Chat cancels leave by its leave_requests number. Both tables count from 1, so an old row's number named another leave."""
    _add_leave()
    ws = _workspace('admin')
    try:
        numbers = dict(dw.query(ws, 'SELECT start_date, id FROM work_leave')['rows'])
        assert numbers['2026-11-19'] is None
        with SessionLocal() as db:
            assert db.get(LeaveRequest, numbers['2026-12-01']).from_date == '2026-12-01'
    finally:
        ws.close()


def test_the_ai_is_given_the_stored_kind_of_a_supplier(world):  # noqa: F811
    with SessionLocal() as db:
        db.add(Party(kind='vendor', name='Fictional Tiles Co'))
        db.commit()
    ws = _workspace('admin')
    try:
        parties = next(t for t in dw.describe(ws) if t['table'] == 'parties')
        kinds = {v['value']: v['label'] for v in next(c for c in parties['columns'] if c['name'] == 'kind')['values']}
        assert kinds['vendor'] == 'Supplier' and kinds['client'] == 'Client'
        assert any('vendor' in fact for fact in parties['facts'])
        suppliers = [k for k, label in kinds.items() if 'upplier' in label]
        found = dw.query(ws, 'SELECT name FROM parties WHERE kind IN (%s)' % ', '.join(f"'{k}'" for k in suppliers))['rows']
        assert found == [['Fictional Tiles Co']]
    finally:
        ws.close()


def _chat(client, message):
    r = write(client, 'post', '/api/chat', {'message': message, 'session_id': '', 'provider': 'demo'})
    assert r.status_code == 200, r.text
    return r.json()


def _drafted():
    with SessionLocal() as db:
        return [(i.after_data or {}).get('type_key') for i in db.scalars(select(ApprovalTicketItem)) if i.item_type == 'metadata_record']


def test_a_question_that_names_an_issue_is_answered_and_drafts_nothing(admin):
    install(admin, 'work')
    assert approved_form(admin, 'post', '/api/projects', {'name': PROJECT, 'budget': '500000'}).status_code == 200
    for question in (f'What issues are open at {PROJECT}?', 'Which snags are still open?', f'Any blocker on {PROJECT}?',
                     'Which milestones are delayed?'):
        reply = _chat(admin, question)
        assert _drafted() == [], (question, reply['reply'])
        assert reply['reply'].strip()
    _chat(admin, f'Snag at {PROJECT}: tiles cracked')            # an entry is still drafted
    assert _drafted() == ['work_issue']


@pytest.mark.parametrize('message,verb', [
    ('Issue GFC drawings for Fictional Villa by Friday', True), ('Please issue the invoice to Fictional Client', True),
    ('Issue at Fictional Villa: tiles cracked', False), ('Issue: drawing missing', False), ('Issue drawing mismatch at Fictional Villa', False),
])
def test_issue_as_a_verb_is_not_a_site_issue(message, verb):
    assert issue_means_send_out(message) is verb


def test_the_business_map_lists_every_value_of_the_work_lists():
    from studioos import work_mgmt_models as w
    text = Path(__file__).resolve().parents[1].joinpath('ONTOLOGY.md').read_text(encoding='utf-8')
    section = text.partition('### Work management suite')[2].partition('\n### ')[0]
    for name in ('MILESTONE_STATUSES', 'MILESTONE_PHASES', 'DRAWING_DISCIPLINES', 'DRAWING_STATUSES', 'RFI_KINDS', 'RFI_STATUSES',
                 'BOQ_UNITS', 'LEAVE_KINDS', 'LEAVE_STATUSES'):
        missing = [v for v in getattr(w, name) if f'`{v}`' not in section]
        assert not missing, f'{name} missing from ONTOLOGY.md: {missing}'
