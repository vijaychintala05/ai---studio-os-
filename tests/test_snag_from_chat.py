"""A snag said in chat becomes the Site work snag, with its room, trade, contractor and owner matched by name. Scripted model, fictional data."""
import json

import pytest
from sqlalchemy import func, select

from studioos import agent_drafts, snag_draft
from studioos.db import FlexibleRecord, SessionLocal, User
from studioos.sitework_models import SiteSnag
from tests.conftest import write
from tests.test_agent_chat_wiring import _tickets
from tests.test_agent_work_notes import _approve, _newest_item, _text, drafts, model  # noqa: F401  (fixtures)
from tests.test_sitework import site  # noqa: F401  (fixture)
from tests.test_snags_in_reports import _contractor
from tests.test_v098_universal_accounting import save


def _area(site, kind, name):  # noqa: F811
    from studioos.work_models import ProjectArea
    r = write(site['admin'], 'post', '/api/work/propose', {'kind': 'work_area', 'data': {
        'project_id': site['pid'], 'kind': kind, 'name': name, 'zone': '', 'archived': False}})
    assert r.status_code == 200, r.text
    save(site['admin'], r.json())
    with SessionLocal() as db:
        return db.scalar(select(ProjectArea.id).where(ProjectArea.project_id == site['pid'], ProjectArea.kind == kind, ProjectArea.name == name))


def _snag(args):
    return {'type': 'tool_use', 'id': 't1', 'name': 'propose_report_snag', 'input': args}


def _snags():
    with SessionLocal() as db:
        return db.scalar(select(func.count(SiteSnag.record_id)))


def test_a_snag_said_in_chat_is_saved_only_on_approval_and_like_the_screen(site, model, drafts):  # noqa: F811
    replies, _ = model
    party = _contractor(site)
    room, trade = _area(site, 'room', 'Kitchen'), _area(site, 'trade', 'Tiling')
    replies.append({'content': [_snag({'project_id': site['pid'], 'title': 'Cracked floor tile',
                                       'severity': 'high', 'room': 'kitchen', 'trade': 'tiling', 'contractor': 'ABC Fictional',
                                       'owner': 'me', 'due_date': '2030-01-05'})]})
    replies.append(_text('I drafted the snag for you to approve.'))
    before = _snags()
    r = write(site['mgr'], 'post', '/api/chat', {'message': 'Report a snag: cracked floor tile in the kitchen at Juniper Villa Site, ABC Fictional to fix'})
    assert r.status_code == 200, r.text
    kind, data, ticket_id = _newest_item()
    assert kind == 'sitework_snag'
    assert data == {'project_id': site['pid'], 'title': 'Cracked floor tile', 'severity': 'High', 'room_id': room, 'trade_id': trade,
                    'contractor_id': party, 'owner': site['mgr_id'], 'due_date': '2030-01-05'}
    assert _snags() == before                       # nothing is saved before approval
    _approve(site['admin'], ticket_id)           # today's approval rule: the owner
    with SessionLocal() as db:
        side = db.scalar(select(SiteSnag).order_by(SiteSnag.record_id.desc()))
        assert (side.place, side.trade, side.contractor_id) == ('Kitchen', 'Tiling', party)
        assert db.get(FlexibleRecord, side.record_id).data['issue_status'] == 'Open'


def test_a_contractor_who_is_not_on_the_project_is_asked_about(site, model, drafts):  # noqa: F811
    replies, bodies = model
    replies.append({'content': [_snag({'project_id': site['pid'], 'title': 'Loose handle',
                                       'contractor': 'Fictional Nobody Works'})]})
    replies.append(_text('That contractor is not on this project. Shall I report it without one?'))
    tickets = _tickets()
    assert write(site['mgr'], 'post', '/api/chat', {'message': 'Report a snag: loose handle, Fictional Nobody Works'}).status_code == 200
    assert _tickets() == tickets and 'not on this project' in json.dumps(bodies[-1]['messages'][-1])


def test_names_are_matched_in_that_project_only_and_nothing_said_is_lost(site):  # noqa: F811
    with SessionLocal() as db:
        engineer = db.get(User, site['sup_id'])
        kept = snag_draft.settle(db, engineer, {'project_id': site['pid'], 'title': 'Damp patch', 'room': 'Pump room', 'trade': 'Waterproofing'})
        assert kept['place'] == 'Pump room' and kept['detail'] == 'Trade: Waterproofing'
        with pytest.raises(ValueError, match='one of your projects'):
            snag_draft.settle(db, engineer, {'project_id': site['other'], 'title': 'Hidden'})
        with pytest.raises(ValueError, match='How serious'):
            snag_draft.settle(db, engineer, {'project_id': site['pid'], 'title': 'Damp', 'severity': 'terrible'})


@pytest.mark.parametrize('message,opens', [('Report a snag: loose tile', True), ('Snag: loose tile in the hall', True),
                                           ('Show open snags', False), ('How many defects are open?', False)])
def test_only_a_plain_request_opens_the_snag_form(message, opens):
    assert bool(agent_drafts.forms_asked_for(message)) is opens
