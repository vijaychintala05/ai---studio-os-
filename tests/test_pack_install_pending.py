"""A business pack waiting for approval shows as waiting, and cannot look un-proposed. Fictional data only."""
from tests.conftest import write
from tests.gk_harness import needs_node, run


def _work_pack(admin):
    return next(p for p in admin.get('/api/graph/catalog').json()['packs'] if p['key'] == 'work')


def test_catalog_names_the_ticket_a_pack_is_waiting_on(admin):
    pack = _work_pack(admin)
    assert pack['pending_ticket_id'] is None
    made = write(admin, 'post', '/api/universal/proposals', {'kind': 'metadata_pack_install', 'evidence': 'Install work pack',
                 'data': {'pack': 'work', 'version': pack['version'], 'sha256': pack['sha256']}}).json()
    assert _work_pack(admin)['pending_ticket_id'] == made['ticket_id']
    saved = write(admin, 'post', f"/api/tickets/{made['ticket_id']}/approve-and-save", {})
    assert saved.status_code == 200, saved.text
    assert _work_pack(admin)['pending_ticket_id'] is None


@needs_node
def test_a_waiting_pack_offers_review_instead_of_another_install():
    page = run(['graph.js'], r"""
state.g.catalog = {types: [], legacy_types: [], packs: [{key: 'work', title: 'Work management', description: '', version: 2,
  sha256: 'x', installed_version: null, pending_ticket_id: 7, type_titles: [], contents: {relations: 0, reports: 0, workflows: 0}}]};
console.log(JSON.stringify(gPacksView()));
""")
    assert 'Pending approval (#7)' in page
    assert 'data-g="install"' not in page
