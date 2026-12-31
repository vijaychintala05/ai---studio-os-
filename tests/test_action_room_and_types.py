"""The chat action list is never cut mid-way, and a record type the firm already uses is not designed again. Fictional data."""
import json

from studioos.db import RecordType, SessionLocal
from studioos.new_types import fit_review
from studioos.providers import ACTION_CAP, action_list_json


def test_a_long_action_list_stays_whole():
    actions = {'chat_actions': [{'key': f'fictional_action_{i}', 'label': 'Fictional label ' * 3, 'kind': 'draft',
                                 'example': 'A fictional example sentence that is rather long ' * 3} for i in range(60)]}
    text = action_list_json(actions)
    assert len(text) <= ACTION_CAP
    assert [a['key'] for a in json.loads(text)['chat_actions']] == [a['key'] for a in actions['chat_actions']]
    short = {'chat_actions': actions['chat_actions'][:2]}
    assert json.loads(action_list_json(short)) == short


def test_an_existing_record_type_is_found_by_name(admin):
    with SessionLocal() as db:
        db.add(RecordType(key='fictional_visitor_pass', title='Visitor pass', status='active', design={}))
        db.flush()
        fit = fit_review(db, 'Start tracking visitor pass')
        assert fit['decision'] == 'existing_fit', fit
        assert fit['near_fits'][0]['record_type'] == 'fictional_visitor_pass'
        other = fit_review(db, 'Start tracking parking pass')       # one shared word is not the same kind
        assert all(c.get('record_type') != 'fictional_visitor_pass' for c in other['near_fits'])
        db.rollback()
