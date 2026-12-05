"""Search Quick Look can open a site report older than the 50 the timeline shows. Fictional data only."""
from sqlalchemy import select
from studioos.db import SessionLocal, SiteReport
from .conftest import approved_form
from .test_v094_review_fixes import user


def _add_reports(project_id):
    with SessionLocal() as db:
        oldest = SiteReport(project_id=project_id, note='Fictional archival tiling report')
        db.add(oldest)
        db.flush()
        oldest_id = oldest.id
        db.add_all(SiteReport(project_id=project_id, note=f'Fictional timeline report {i}') for i in range(50))
        db.commit()
    return oldest_id


def test_an_older_report_is_added_only_when_asked_for(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Archive Site'}).json()['id']
    oldest = _add_reports(pid)
    plain = admin.get('/api/site-reports').json()
    assert len(plain) == 50 and oldest not in [row['id'] for row in plain]
    asked = admin.get(f'/api/site-reports?include={oldest}').json()
    assert len(asked) == 51 and asked[-1]['id'] == oldest and asked[-1]['note'] == 'Fictional archival tiling report'
    newest = plain[0]['id']
    assert len(admin.get(f'/api/site-reports?include={newest}').json()) == 50   # already shown: no duplicate
    assert len(admin.get('/api/site-reports?include=999999').json()) == 50      # unknown id adds nothing


def test_asking_for_an_older_report_does_not_skip_project_access(admin):
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Private Site'}).json()['id']
    oldest = _add_reports(pid)
    engineer = user(admin, 'fictional.site.eng', 'site_engineer')   # not assigned to this project
    got = engineer.get(f'/api/site-reports?include={oldest}').json()
    assert oldest not in [row['id'] for row in got]
    with SessionLocal() as db:
        assert db.scalar(select(SiteReport.id).where(SiteReport.id == oldest)) == oldest
