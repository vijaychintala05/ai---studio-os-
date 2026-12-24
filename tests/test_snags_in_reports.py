"""A snag's contractor, place and trade (kept by Site work beside the record) reach reports, questions, chat lookups and the
AI's data copy, under the same access rules. Fictional data."""
from sqlalchemy import select

from studioos import chat_query, data_workspace, views_wiring
from studioos import graph_query as gq
from studioos.db import SessionLocal, User

from .test_project_parties import _draft
from .test_sitework import report_snag, site  # noqa: F401  (site is a fixture)
from .test_v098_universal_accounting import save, vendor


def _contractor(site):  # noqa: F811
    party = vendor(site['admin'])
    link = _draft(site['admin'], 'add_project_party', {'project_id': site['pid'], 'party_id': party, 'role': 'contractor'})
    assert link.status_code == 200, link.text
    save(site['admin'], link.json())
    return party


def _two_snags(site):  # noqa: F811
    party = _contractor(site)
    kitchen = report_snag(site, title='Shutter gap', place='Kitchen', contractor_id=party, detail='Left side')
    bedroom = report_snag(site, title='Paint patch', place='Master bedroom')
    return kitchen, bedroom


def _user(db, name):
    return db.scalar(select(User).where(User.username == name))


def test_a_question_narrows_snags_by_place_and_contractor(site):  # noqa: F811
    _two_snags(site)
    with SessionLocal() as db:
        manager = _user(db, 'mgr.site')
        kitchen = views_wiring.ask(db, manager, 'Show snags in the kitchen', use_ai=False)
        assert kitchen['status'] == 'ok' and kitchen['total_rows'] == 1 and 'not_used' not in kitchen
        assert 'Shutter gap' in str(kitchen['result']['rows']) and 'without a place' in kitchen['words']
        theirs = views_wiring.ask(db, manager, 'Show snags by ABC Fictional Suppliers', use_ai=False)
        assert theirs['total_rows'] == 1 and 'Shutter gap' in str(theirs['result']['rows'])
        # a place nobody has recorded is still said to be unused, not silently ignored
        garden = views_wiring.ask(db, manager, 'Show snags in the garden', use_ai=False)
        assert garden['not_used'] == ['garden'] and garden['total_rows'] == 2
        grouped = views_wiring.ask(db, manager, 'How many snags by contractor?', use_ai=False)
        assert grouped['status'] == 'ok' and 'ABC Fictional Suppliers' in str(grouped['result']['rows'])


def test_issues_by_supplier_counts_the_site_contractor(site):  # noqa: F811
    _two_snags(site)
    with SessionLocal() as db:
        report = next(r for r in gq.available_packs()['work']['pack']['reports'] if r['key'] == 'issues_by_supplier')
        result = gq.run_report(db, _user(db, 'mgr.site'), report)
        assert 'ABC Fictional Suppliers' in str(result['rows']) and result['matched'] == 1


def test_the_chat_lookup_and_the_ai_copy_show_what_site_work_saved(site):  # noqa: F811
    _two_snags(site)
    with SessionLocal() as db:
        engineer = _user(db, 'sup.site')
        result, _ = chat_query.query(db, engineer, {'type': 'work_issue', 'fields': ['title', 'place', 'contractor'],
                                                    'filters': [{'path': 'place', 'op': 'contains', 'value': 'kitchen'}]})
        assert result['matched'] == 1 and 'ABC Fictional Suppliers' in str(result['rows'])
        workspace = data_workspace.build(db, engineer)
        try:
            found = data_workspace.query(workspace, "SELECT title, contractor, site_detail FROM record_work_issue WHERE place = 'Kitchen'")
            assert 'ABC Fictional Suppliers' in str(found) and 'Left side' in str(found)
        finally:
            workspace.close()
        # somebody who is not on the project sees neither the snag nor where it is
        outsider = User(username='outsider.fict', display_name='Outsider', role='site_engineer', active=True, password_hash='x')
        db.add(outsider)
        db.flush()
        empty = data_workspace.build(db, outsider)
        try:
            assert data_workspace.query(empty, 'SELECT COUNT(*) FROM record_work_issue')['rows'][0][0] == 0
        finally:
            empty.close()
        from studioos import snag_facts
        from studioos.access import visible_project_ids
        assert snag_facts.known_values(db, visible_project_ids(db, outsider)) == {'place': [], 'trade': [], 'contractor': []}
        db.rollback()
