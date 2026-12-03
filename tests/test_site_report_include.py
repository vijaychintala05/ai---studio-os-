"""An older site report can be asked for by number, within the projects the person may see."""
from studioos.db import SessionLocal, SiteReport

from .conftest import approved_form


def test_an_older_site_report_is_added_when_asked_for(admin):
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Archive Site'}).json()
    with SessionLocal() as db:
        oldest = SiteReport(project_id=project['id'], note='Fictional archival report')
        db.add(oldest)
        db.flush()
        record_id = oldest.id
        db.add_all(SiteReport(project_id=project['id'], note=f'Fictional report {n}') for n in range(50))
        db.commit()
    assert record_id not in [r['id'] for r in admin.get('/api/site-reports').json()]
    rows = admin.get(f'/api/site-reports?include={record_id}').json()
    assert rows[-1]['id'] == record_id and len(rows) == 51
