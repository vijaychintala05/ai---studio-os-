"""Round 10: a quote number belongs to one client. Reusing it for another client must not file the new quote as a
revision of someone else's. Fictional data only."""
from studioos.db import Party, SessionLocal
from tests.conftest import write
from tests.test_quote_accept_checks import _approve, _two_versions


def test_a_quote_number_cannot_be_reused_for_another_client(admin):
    entity_id, base, _ = _two_versions(admin)
    with SessionLocal() as db:
        other = Party(kind='client', name='Fictional Other Client', phone='9876500012')
        db.add(other)
        db.commit()
        other_id = other.id
    res = write(admin, 'post', '/api/sales/quotes', {**base, 'client_id': other_id, 'project_id': None})
    assert res.status_code == 422, res.text
    assert 'FICT-QT-ACC' in res.text and 'another client' in res.text


def test_a_revision_for_the_same_client_still_works(admin):
    entity_id, base, _ = _two_versions(admin)
    assert _approve(admin, write(admin, 'post', '/api/sales/quotes', {**base, 'quote_date': '2026-11-12'})).status_code == 200
    versions = sorted(q['version'] for q in admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes'])
    assert versions == [1, 2]
