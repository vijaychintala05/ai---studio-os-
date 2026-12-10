"""Owner decision D4 (9 Dec 2026): 'Other' is always an option, and milestone phase is a governed list. Fictional data only."""
import json
from pathlib import Path

from sqlalchemy import select

from studioos.db import SessionLocal
from studioos.work_mgmt_models import DRAWING_DISCIPLINES, MILESTONE_PHASES, ProjectMilestone
from tests.conftest import write
from tests.test_work_management import _make_project


def test_other_is_in_every_governed_list_that_must_have_it():
    assert 'Other' in DRAWING_DISCIPLINES and 'Other' in MILESTONE_PHASES
    assert MILESTONE_PHASES == ('Concept', 'Design', 'GFC', 'Execution', 'Handover', 'Other')


def test_a_milestone_phase_must_come_from_the_list_and_is_saved_in_its_proper_case(admin):
    pid = _make_project('Fictional Phase Villa')
    bad = write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'x', 'phase': 'Whatever'})
    assert bad.status_code == 422 and 'Phase must be one of' in bad.text
    ok = write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Frame', 'phase': 'gfc'})
    assert ok.status_code == 200 and ok.json()['milestone']['phase'] == 'GFC'
    default = write(admin, 'post', '/api/work-mgmt/milestones', {'project_id': pid, 'title': 'Default phase'})
    assert default.json()['milestone']['phase'] == 'Design'


def test_an_older_milestone_with_free_text_phase_still_lists(admin):
    pid = _make_project('Fictional Old Phase Villa')
    with SessionLocal() as db:
        db.add(ProjectMilestone(project_id=pid, title='Old', phase='Snagging round', status='planned', progress_pct=0))
        db.commit()
    rows = admin.get('/api/work-mgmt/milestones').json()['milestones']
    assert any(m['phase'] == 'Snagging round' for m in rows)


def test_a_drawing_can_be_filed_under_other(admin):
    pid = _make_project('Fictional Drawing Villa')
    r = write(admin, 'post', '/api/work-mgmt/drawings', {'project_id': pid, 'drawing_no': 'OTH-1', 'title': 'Misc detail', 'discipline': 'Other'})
    assert r.status_code == 200, r.text


def test_the_starter_chart_has_an_other_expenses_account():
    chart = json.loads((Path(__file__).parent.parent / 'studioos' / 'finance_standards' / 'india_interiors.json').read_text())
    other = [a for a in chart['accounts'] if a['code'] == 'OTHER_EXPENSES']
    assert len(other) == 1 and other[0]['parent'] == 'INDIRECT_EXPENSES' and other[0]['kind'] == 'expense'
    assert len({a['code'] for a in chart['accounts']}) == len(chart['accounts'])      # no duplicate codes
