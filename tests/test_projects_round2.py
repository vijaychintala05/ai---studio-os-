"""Projects round 2: site reports, the Projects list, project money, snags and the client portal (fictional data only).

Each test names the problem it guards. The server tests start from a fresh database; the screen tests read the page
scripts, and run small pieces of them under node where that is enough."""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from studioos.chart_of_accounts import local_today
from studioos.db import FlexibleRecord, Project, SessionLocal, SiteReport
from tests.conftest import approved_form, write

STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'
NODE = shutil.which('node')


def _js(name):
    return (STATIC / name).read_text(encoding='utf-8')


def _node(script):
    if not NODE:
        pytest.skip('node is not installed')
    return subprocess.run([NODE, '-e', script], capture_output=True, text=True, check=True).stdout.strip()


def _fn(source, start, end):
    return source[source.index(start):source.index(end)]


def _project(admin, name='Fictional Round Two Villa', **extra):
    r = approved_form(admin, 'post', '/api/projects', {'name': name, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def _set(pid, **values):
    with SessionLocal() as db:
        p = db.get(Project, pid)
        for k, v in values.items():
            setattr(p, k, v)
        db.commit()


def _snag(pid, title, **data):
    with SessionLocal() as db:
        r = FlexibleRecord(record_type='work_issue', project_id=pid, data={'title': title, 'issue_status': 'Open', **data})
        db.add(r)
        db.commit()
        return r.id


def _report(admin, pid, note='Work done today: Fictional brickwork', **extra):
    return write(admin, 'post', '/api/site-reports', {'project_id': pid, 'note': note, 'direct_save': True, **extra})


# --- Site reports ---------------------------------------------------------------------------------------------

def test_a_site_report_can_be_written_for_an_earlier_day(admin):
    p = _project(admin)
    day = (local_today() - dt.timedelta(days=2)).isoformat()
    r = _report(admin, p['id'], date=day)
    assert r.status_code == 200, r.text
    rows = [x for x in admin.get('/api/site-reports').json() if x['project_id'] == p['id']]
    assert rows[0]['report_date'] == day


def test_a_site_report_cannot_be_dated_after_today_or_with_a_made_up_date(admin):
    p = _project(admin)
    later = (local_today() + dt.timedelta(days=1)).isoformat()
    r = _report(admin, p['id'], date=later)
    assert r.status_code in (400, 422)
    assert 'cannot be dated after today' in r.text
    r = _report(admin, p['id'], date='2026-02-30')
    assert r.status_code in (400, 422)
    assert 'Enter the report date as a calendar date.' in r.text


def test_a_blank_site_note_gets_a_plain_message_not_a_server_error(admin):
    p = _project(admin)
    r = _report(admin, p['id'], note='     ')
    assert r.status_code == 422
    assert 'Write what happened on site before saving the report.' in r.text


def test_the_site_report_form_asks_for_the_day_and_counts_people_in_whole_numbers():
    js = _js('app.js')
    form = js[js.index("if(type==='site')return formSection('Where and when',projectSelect"):]
    form = form[:form.index("return '';")]
    assert 'name="date" type="date" required' in form and 'max="${localTodayIso()}"' in form
    people = form[form.index('id="f-people_on_site"'):]
    assert 'step="1"' in people[:people.index('>')]


def test_the_project_page_lists_site_reports_by_their_date_and_shows_more_than_five(admin):
    p = _project(admin)
    today = local_today()
    with SessionLocal() as db:
        for n in range(8):
            db.add(SiteReport(project_id=p['id'], note=f'Fictional day {n}', report_date=(today - dt.timedelta(days=n)).isoformat()))
        db.add(SiteReport(project_id=p['id'], note='Fictional late entry for an old day', report_date=(today - dt.timedelta(days=20)).isoformat()))
        db.commit()
    site = admin.get(f"/api/projects/{p['id']}/page").json()['data']['site']
    assert site['total'] == 9 and len(site['items']) == 9
    assert site['items'][0]['note'] == 'Fictional day 0'
    assert site['items'][-1]['note'] == 'Fictional late entry for an old day'    # written last, but for the oldest day


def test_a_long_site_note_is_cut_with_an_ellipsis(admin):
    p = _project(admin)
    with SessionLocal() as db:
        db.add(SiteReport(project_id=p['id'], note='Fictional word ' * 60, report_date=local_today().isoformat()))
        db.commit()
    note = admin.get(f"/api/projects/{p['id']}/page").json()['data']['site']['items'][0]['note']
    assert note.endswith('…') and len(note) <= 301 and not note.endswith(' …')


def test_the_site_tab_says_when_only_the_latest_reports_are_shown():
    js = _js('projectpage.js')
    assert 'Showing the latest ${d.items.length} of ${Number(d.total)} reports.' in js


def test_a_deleted_projects_site_reports_leave_the_site_reports_screen(admin):
    p = _project(admin, name='Fictional Gone Villa')
    assert _report(admin, p['id']).status_code == 200
    _set(p['id'], deleted_at=dt.datetime.now(dt.timezone.utc))
    assert all(x['project_id'] != p['id'] for x in admin.get('/api/site-reports').json())


# --- Snags ----------------------------------------------------------------------------------------------------

def test_the_project_page_shows_the_snags_due_soonest_and_says_how_many_are_shown(admin):
    p = _project(admin)
    for n in range(12):
        _snag(p['id'], f'Fictional later snag {n}', severity='Low', due_date='2099-01-01')
    _snag(p['id'], 'Fictional late snag', severity='Low', due_date='2020-01-01')
    _snag(p['id'], 'Fictional undated snag', severity='Critical')
    snags = admin.get(f"/api/projects/{p['id']}/page").json()['data']['snags']
    assert snags['open'] == 14 and snags['shown'] == 10
    assert snags['items'][0]['title'] == 'Fictional late snag'
    assert 'Fictional undated snag' not in [x['title'] for x in snags['items']]
    js = _js('projectpage.js')
    assert 'showing the ${Number(d.shown || d.items.length)} due soonest' in js


def test_my_work_opens_a_snag_on_the_site_and_snags_tab():
    src = (Path(__file__).resolve().parents[1] / 'studioos' / 'mywork_routes.py').read_text(encoding='utf-8')
    snag_part = src[src.index("item_id=f'snag:{r.id}'"):]
    snag_part = snag_part[:snag_part.index('impact=')]
    assert "'tab': 'site'" in snag_part and "'tab': 'snags'" not in snag_part


def test_home_leaves_out_snags_of_a_deleted_project(admin):
    p = _project(admin, name='Fictional Removed Villa')
    _snag(p['id'], 'Fictional urgent snag', severity='Critical')
    _set(p['id'], deleted_at=dt.datetime.now(dt.timezone.utc))
    from studioos import home_routes
    with SessionLocal() as db:
        assert all(r.project_id != p['id'] for r, _ in home_routes._snags(db, None))


def test_search_leaves_out_a_deleted_projects_snags_and_reports_and_says_task_status_plainly(admin):
    p = _project(admin, name='Fictional Search Villa')
    _snag(p['id'], 'Fictional zebra crack')
    assert _report(admin, p['id'], note='Fictional zebra crossing marked').status_code == 200
    t = approved_form(admin, 'post', '/api/tasks', {'project_id': p['id'], 'title': 'Fictional zebra drawing'})
    assert t.status_code == 200, t.text
    with SessionLocal() as db:
        from studioos.db import Task
        task = db.get(Task, t.json()['id'])
        task.status = 'in_progress'
        db.commit()
    groups = admin.get('/api/search', params={'q': 'zebra'}).json()['groups']
    assert any(x['title'] == 'Fictional zebra drawing' and x['detail'].endswith('· in progress') for x in groups['tasks'])
    _set(p['id'], deleted_at=dt.datetime.now(dt.timezone.utc))
    groups = admin.get('/api/search', params={'q': 'zebra'}).json()['groups']
    assert not groups.get('snags') and not groups.get('site')


# --- The Projects list ----------------------------------------------------------------------------------------

def test_a_closed_project_is_marked_closed_on_the_projects_list(admin):
    open_p = _project(admin, name='Fictional Open Villa')
    done_p = _project(admin, name='Fictional Finished Villa')
    _set(done_p['id'], stage='Completed')
    rows = {r['id']: r for r in admin.get('/api/projects/register').json()['projects']}
    assert rows[done_p['id']]['closed'] is True and rows[open_p['id']]['closed'] is False


PL_HARNESS = """
const esc = s => String(s ?? ''); const pill = (t, c) => `[${t}|${c}]`; const inr = n => 'Rs' + n; const customLines = () => ''; const peopleButton = () => '';
const PL_STATUS = {delayed: ['Delayed', 'critical', 0], at_risk: ['At risk', 'warn', 1], on_track: ['On track', 'good', 2]};
"""


def test_a_closed_project_never_needs_attention_and_shows_its_last_site_report():
    js = _js('projectlist.js')
    body = _fn(js, 'function plDays', 'function plLoad')
    out = _node(PL_HARNESS + body + """
const data = {today: '2026-12-13', stages: []};
const late = {status: 'delayed', tasks: 3, open: 2, overdue: 2, snags: 0, closed: true, last_report: '2026-12-09'};
const live = {status: 'delayed', tasks: 3, open: 2, overdue: 2, snags: 0, closed: false, last_report: '2026-12-09'};
console.log(JSON.stringify([plRow({id: 1, name: 'A'}, late, null, data), plRow({id: 2, name: 'B'}, live, null, data)]));
""")
    closed_row, open_row = json.loads(out)
    assert 'data-pl-attention="0"' in closed_row and '[Closed|gray]' in closed_row
    assert 'data-pl-attention="1"' in open_row and 'Site report 4 days ago' in open_row
    assert 'i?.closed ? 3' in js                                   # closed projects sort after every open one


# --- Project money --------------------------------------------------------------------------------------------

def test_a_purchase_order_shows_how_much_is_billed_not_a_fixed_approved():
    js = _js('projectpage.js')
    fn = _fn(js, 'function ppPoBilling', 'const PP_TITLES')
    out = _node(fn + """
console.log([ppPoBilling({amount_paise: 1000, billed_paise: 0}), ppPoBilling({amount_paise: 1000, billed_paise: 400}),
  ppPoBilling({amount_paise: 1000, billed_paise: 1000})].join('|'));""")
    assert out == 'Not billed yet|Partly billed|Fully billed'
    assert '<td>Approved</td>' not in js


def test_project_money_labels_are_plain():
    js = _js('projectpage.js')
    for old in ('PO Committed', 'Supplier Bills', 'Client Invoiced'):
        assert old not in js
    assert 'Ordered from suppliers (POs)' in js and 'Invoiced to the client' in js
    assert 'Add site expense (up to ₹5,000)' in js


def test_the_plain_task_table_uses_readable_dates_and_status_words():
    js = _js('projectpage.js')
    assert "esc(t.due || '—')" not in js and "pill(t.status, 'gray')" not in js
    assert "pill(statusWords(t.status), 'gray')" in js


# --- Client portal --------------------------------------------------------------------------------------------

def test_the_staff_portal_shows_checklist_days_and_times_plainly():
    js = _js('portal_admin.js')
    assert "'due ' + esc(dayText(x.due_date))" in js
    assert 'message(s)' not in js
    when = js[js.index('const paWhen'):js.index('/* Re-draw')]
    out = _node(when + "console.log(JSON.stringify([paWhen(undefined), paWhen('nonsense'), paWhen('2026-12-13T14:44:05Z').includes(':05'), paCount(1, 'message', 'messages'), paCount(3, 'message', 'messages')]));")
    assert json.loads(out) == ['', '', False, '1 message', '3 messages']


def test_the_client_portal_shows_due_days_plainly_and_never_invalid_date():
    js = _js('portal.js')
    assert "meta.push('Due ' + day(a.due_date))" in js
    fns = js[js.index('  function when(iso)'):js.index('  function size(n)')]
    out = _node(fns + "console.log(JSON.stringify([when(undefined), when('2026-12-13T14:44:05Z').includes(':05'), day('2026-12-20')]));")
    assert json.loads(out) == ['', False, '20 Dec 2026']
