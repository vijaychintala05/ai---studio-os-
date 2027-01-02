"""Owner decision D6 (9 Dec 2026): a Manager reviews records filed under Other each month; the Admin approves new categories.

Fictional data only."""
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
import subprocess

import pytest

from sqlalchemy import select

from studioos.chart_of_accounts import local_date
from studioos.db import SessionLocal
from studioos.other_review import review
from studioos.work_mgmt_models import DrawingRevision, ProjectMilestone
from tests.conftest import write
from tests.test_work_management import _make_project
from tests.test_v018_time_app import staff

NOW = datetime.now(timezone.utc)
MONTH = local_date(NOW).strftime('%Y-%m')   # the studio's month: it differs from UTC in the first hours of the 1st (IST)


def _file(project_id, title, discipline='Other', when=NOW):
    with SessionLocal() as db:
        db.add(DrawingRevision(project_id=project_id, drawing_no=f'FICT-{title[:6]}-{abs(hash(title)) % 999}', title=title,
                               discipline=discipline, revision='R0', status='draft', created_at=when))
        db.commit()


def test_the_month_lists_other_records_and_offers_a_category_for_repeated_words(admin):
    pid = _make_project('Fictional Other Review Villa')
    for t in ('Tiles layout detail', 'Tiles trim detail', 'Tiles border detail', 'Door schedule'):
        _file(pid, t)
    _file(pid, 'Structural note', discipline='Structural')                # not Other: not listed
    r = admin.get(f'/api/work-mgmt/other-review?month={MONTH}').json()
    assert r['total'] == 4 and [l['list'] for l in r['lists']] == ['Drawing discipline']
    assert {'word': 'tiles', 'count': 3} in r['words']
    assert any('"tiles"' in s and 'Admin' in s for s in r['suggestions'])
    assert 'Structural note' not in str(r['lists'])


def test_other_months_are_not_mixed_in_and_a_bad_month_is_refused(admin):
    pid = _make_project('Fictional Other Month Villa')
    _file(pid, 'Old detail', when=datetime(2020, 1, 5, tzinfo=timezone.utc))
    assert admin.get(f'/api/work-mgmt/other-review?month={MONTH}').json()['total'] == 0
    assert admin.get('/api/work-mgmt/other-review?month=2020-01').json()['total'] == 1
    assert admin.get('/api/work-mgmt/other-review?month=2020-13').status_code == 422


def test_milestones_filed_under_other_are_listed_too(admin):
    pid = _make_project('Fictional Other Phase Villa')
    with SessionLocal() as db:
        db.add(ProjectMilestone(project_id=pid, title='Vastu ceremony', phase='Other', status='planned', progress_pct=0))
        db.commit()
    lists = admin.get(f'/api/work-mgmt/other-review?month={MONTH}').json()['lists']
    assert [l['list'] for l in lists] == ['Milestone phase'] and lists[0]['items'][0]['text'] == 'Vastu ceremony'


def test_only_manager_and_admin_may_review(admin):
    pid = _make_project('Fictional Other Scope Villa')
    _file(pid, 'Hidden detail')
    for username, role in (('fict.site.other', 'site_engineer'), ('fict.arch.other', 'architect')):
        c, _ = staff(admin, username, role)
        try:
            assert c.get('/api/work-mgmt/other-review').status_code == 403
        finally:
            c.close()
    manager, _ = staff(admin, 'fict.mgr.other', 'manager')
    try:
        assert manager.get(f'/api/work-mgmt/other-review?month={MONTH}').status_code == 200
    finally:
        manager.close()


def test_review_is_read_only(admin):
    pid = _make_project('Fictional Other Readonly Villa')
    _file(pid, 'Misc detail')
    with SessionLocal() as db:
        before = db.scalar(select(DrawingRevision.discipline).where(DrawingRevision.title == 'Misc detail'))
        review(db, db.scalar(select(__import__('studioos.db', fromlist=['User']).User)), MONTH)
        assert db.scalar(select(DrawingRevision.discipline).where(DrawingRevision.title == 'Misc detail')) == before == 'Other'


def test_studio_timezone_determines_the_month_of_other_records(admin, monkeypatch):
    monkeypatch.setenv('STUDIOOS_TIMEZONE', 'Asia/Kolkata')
    pid = _make_project('Fictional Month Boundary')
    _file(pid, 'Fictional late March detail', when=datetime(2026, 3, 31, 18, 29, tzinfo=timezone.utc))
    _file(pid, 'Fictional first April detail', when=datetime(2026, 3, 31, 18, 30, tzinfo=timezone.utc))
    for month, title in [('2026-03', 'Fictional late March detail'), ('2026-04', 'Fictional first April detail')]:
        response = admin.get(f'/api/work-mgmt/other-review?month={month}')
        assert response.status_code == 200
        data = response.json()
        assert data['total'] == 1
        assert data['lists'][0]['items'][0]['text'] == title


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is not installed')
def test_other_review_can_retry_the_chosen_month_without_showing_wrong_records():
    static = Path(__file__).resolve().parents[1] / 'studioos/static/work_mgmt.js'
    source = static.read_text(encoding='utf-8')
    helpers = source[source.index('let wmOtherSeq'):source.index('function workMgmtView')]
    script = r'''
const state = {view: 'workmgmt', wm: {tab: 'otherreview'}};
const localMonthIso = () => '2026-12';
const dayText = iso => ({'2026-11-01': '1 Nov 2026', '2026-12-01': '1 Dec 2026'})[iso] || iso;
const roleIn = group => group === 'APPROVER_ROLES';
const render = () => {};
const esc = value => String(value ?? '');
let asked = [], fail = false;
const api = async url => {
    const month = url.split('=')[1];
    asked.push(month);
    if (fail) throw new Error('Fictional timeout');
    return {month, total: 1, lists: [{list: 'Drawing', count: 1, items: [{text: 'Review record ' + month}]}]};
};
''' + helpers + r'''
(async () => {
    await wmLoadOther();
    const current = wmOtherReviewTab();
    fail = true;
    await wmLoadOther('2026-11');
    const failed = wmOtherReviewTab();
    fail = false;
    await wmLoadOther();
    const retried = wmOtherReviewTab();
    console.log(JSON.stringify({current, failed, retried, asked}));
})();
'''
    result = subprocess.run(['node', '-'], input=script, capture_output=True, text=True, check=True)
    states = json.loads(result.stdout)
    assert states['asked'] == ['2026-12', '2026-11', '2026-11']
    assert 'Review record 2026-12' in states['current']
    assert 'Nothing to review' not in states['current']
    assert 'Try again' in states['failed']
    assert 'Review record 2026-12' not in states['failed']
    assert 'Review record 2026-11' in states['retried']
