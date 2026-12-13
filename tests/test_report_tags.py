"""Plan step 23: reporting tags. Fictional data."""
from tests.conftest import write
from tests.test_bank_reconciliation_batch import prepared


def _ok(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200


def test_define_assign_and_report_by_tag(admin, tmp_path, monkeypatch):
    bank, _, jr = prepared(admin, tmp_path, monkeypatch)
    ent = next(e['id'] for e in admin.get('/api/finance-ledger/entities').json()
               if any(b['id'] == bank for b in admin.get(f'/api/finance-ledger/banks/{e["id"]}').json()))
    assert write(admin, 'post', '/api/books/tags', {'entity_id': ent, 'name': 'Region', 'options': ['North', 'North']}).status_code == 422
    _ok(admin, write(admin, 'post', '/api/books/tags', {'entity_id': ent, 'name': 'Region', 'options': ['North', 'South']}))
    tag = admin.get(f'/api/books/tags?entity_id={ent}').json()['tags'][0]
    assert tag['options'] == ['North', 'South']
    jid = next(iter(jr.values())).id if hasattr(next(iter(jr.values())), 'id') else next(iter(jr.values()))
    assert write(admin, 'post', '/api/books/tags/assign', {'entity_id': ent, 'tag_id': tag['id'], 'option': 'East', 'journal_ids': [jid]}).status_code == 422
    _ok(admin, write(admin, 'post', '/api/books/tags/assign', {'entity_id': ent, 'tag_id': tag['id'], 'option': 'North', 'journal_ids': [jid]}))
    r = admin.get(f'/api/books/reports/run?kind=pnl_by_tag&entity_id={ent}&tag=Region')
    assert r.status_code == 200, r.text
    assert [o['option'] for o in r.json()['options']] == ['North', 'South', 'Untagged']
    assert admin.get(f'/api/books/reports/run?kind=pnl_by_tag&entity_id={ent}&tag=Nope').status_code == 422
    for n in range(2, 7):
        r = write(admin, 'post', '/api/books/tags', {'entity_id': ent, 'name': f'Tag{n}', 'options': ['A']})
        if n <= 5:
            _ok(admin, r)
    assert r.status_code == 422 and '5' in r.text
