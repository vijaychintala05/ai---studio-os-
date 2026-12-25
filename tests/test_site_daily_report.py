"""The daily site report in lines: workers by trade, work done, the plan for the next day, how the last plan went, and corrections.
Fictional data only."""
import datetime as dt
import json

import pytest
from sqlalchemy import func, inspect, select, text

from studioos.db import SessionLocal, SiteReport, engine
from studioos.site_report_facts import open_plan_lines
from studioos.sitework_models import SiteReportDetail, SiteReportLine, SiteReportWorker
from studioos.sitework_rules import _today
from tests.conftest import approved_form
from tests.test_sitework import home, ok, photo, save, site  # noqa: F401  (site is a fixture)
from tests.test_sitework_screen import SW, needs_node, node


def body(pid, date='2026-01-05', **more):
    return {'project_id': pid, 'date': date, 'plan_date': '2026-01-06', 'lines': [{'text': 'Ceiling framing', 'trade': 'Carpenter'}],
            'workers': [{'trade': 'Carpenter', 'count': 4}, {'trade': 'Electrician', 'count': 2}], 'plan': [{'text': 'Fix boards', 'workers_needed': 3}], **more}


def refused(r, words):
    assert r.status_code == 422 and words in r.text, r.text


def plan_ids(site):
    with SessionLocal() as db:
        return [x.id for x in open_plan_lines(db, site['pid'], before=dt.date(2026, 1, 8))]


def test_the_screen_gets_the_plan_that_still_waits(site):
    day = _today() - dt.timedelta(days=1)
    ok(save(site['sup'], 'report', body(site['pid'], day.isoformat(), plan_date=(day + dt.timedelta(days=1)).isoformat())))
    p = home(site['sup'], site['pid'])['project']
    assert [(x['text'], x['planned_on']) for x in p['open_plan']] == [('Fix boards', day.isoformat())] and p['next_day'] > _today().isoformat()


def test_the_total_is_the_sum_and_every_part_can_be_read_back(site):
    sup, pid = site['sup'], site['pid']
    rid = ok(save(sup, 'report', body(pid, materials='Boards', problems='Power cut')))
    with SessionLocal() as db:
        assert db.get(SiteReportDetail, rid).people == 6 == db.scalar(select(func.sum(SiteReportWorker.count)).where(SiteReportWorker.report_id == rid))
        assert db.get(SiteReport, rid).note.splitlines() == ['Work done today: Ceiling framing (Carpenter)', 'People on site: 6 (Carpenter 4, Electrician 2)',
                                                            'Materials received: Boards', 'Delays or problems: Power cut', 'Plan for tomorrow: Fix boards, needs 3 workers']
    row = home(sup, pid)['project']['reports'][0]
    assert row['people'] == 6 and row['by'] and row['can_correct'] and [w['count'] for w in row['workers']] == [4, 2] and row['plan'][0]['text'] == 'Fix boards'


@pytest.mark.parametrize('workers', [None, 'x', [{'count': 0}], [{'count': -1}], [{'count': '4'}], [{'count': True}], [{'count': 1000}], [{'trade': 'Mason'}]])
def test_a_wrong_number_of_workers_is_refused(site, workers):
    refused(save(site['sup'], 'report', body(site['pid'], workers=workers)), 'workers')


def test_the_plan_is_needed_unless_there_is_no_work(site):
    sup, pid = site['sup'], site['pid']
    refused(save(sup, 'report', body(pid, plan=[])), 'why there is no work')
    refused(save(sup, 'report', body(pid, no_work_reason='Holiday')), 'not both')
    refused(save(sup, 'report', body(pid, plan_date='2026-01-05')), 'after the report date')
    refused(save(sup, 'report', body(pid, lines=[])), 'work was done')
    rid = ok(save(sup, 'report', body(pid, plan=[], no_work_reason='Holiday', workers=[], plan_date='2026-01-07')))
    with SessionLocal() as db:
        note = db.get(SiteReport, rid).note
    assert 'People on site: 0' in note and 'Plan for 7 Jan 2026: No work. Holiday' in note


def test_a_report_written_before_this_version_is_still_taken(site):
    old = {'project_id': site['pid'], 'date': '2026-01-05', 'work_done': 'Ceiling framing', 'people': 9}
    ok(save(site['sup'], 'report', old))                                  # it may have waited on a phone: no plan is asked for
    refused(save(site['sup'], 'report', {**old, 'plan': []}), 'work was done')


def test_the_next_report_says_how_the_plan_went_once(site):
    sup, pid = site['sup'], site['pid']
    ok(save(sup, 'report', body(pid, plan=[{'text': 'Fix boards', 'trade': 'Carpenter'}, {'text': 'Wiring'}])))
    first, second = plan_ids(site)
    after = lambda rows, **more: body(pid, '2026-01-06', plan_date='2026-01-07', lines=rows, **more)  # noqa: E731
    refused(save(sup, 'report', after([{'plan_line_id': first, 'outcome': 'not_done'}])), 'Reason')
    refused(save(sup, 'report', after([{'plan_line_id': first}])), 'each planned line')
    refused(save(sup, 'report', after([{'text': 'x', 'outcome': 'done'}])), 'each planned line')
    refused(save(sup, 'report', after([{'plan_line_id': first, 'outcome': 'done'}, {'plan_line_id': first, 'outcome': 'done'}])), 'plan')
    rid = ok(save(sup, 'report', after([{'plan_line_id': first, 'outcome': 'done'}, {'plan_line_id': second, 'outcome': 'not_done', 'reason': 'No cable'}],
                                       plan=[{'text': 'Wiring', 'plan_line_id': second}])))
    with SessionLocal() as db:
        note = db.get(SiteReport, rid).note
    assert 'Work done today: Fix boards (Carpenter)' in note and 'Planned but not done: Wiring (No cable)' in note
    carried = plan_ids(site)
    assert len(carried) == 1 and carried[0] not in (first, second)
    again = ok(save(sup, 'report', after([{'plan_line_id': first, 'outcome': 'done'}])))       # a second phone answered it too: kept, not linked
    with SessionLocal() as db:
        assert db.scalar(select(SiteReportLine).where(SiteReportLine.report_id == again, SiteReportLine.kind == 'today')).plan_line_id is None


def test_a_correction_takes_the_place_of_the_old_report(site):
    sup, mgr, pid = site['sup'], site['mgr'], site['pid']
    old = ok(save(sup, 'report', body(pid)))
    assert photo(sup, pid, 'report', 8, owner_id=old).status_code == 200
    new = ok(save(sup, 'report', body(pid, workers=[{'trade': 'Mason', 'count': 5}], replaces_id=old)))
    rows = home(sup, pid)['project']['reports']
    assert [(r['id'], r['people'], len(r['photos'])) for r in rows] == [(new, 5, 1)]
    assert [r['id'] for r in sup.get('/api/site-reports').json()] == [new]
    assert len(plan_ids(site)) == 1
    with SessionLocal() as db:
        assert db.get(SiteReport, old).deleted_at and db.get(SiteReportDetail, old).people == 6              # still there as history
    refused(save(sup, 'report', body(pid, replaces_id=old)), 'already corrected')
    by_manager = ok(save(mgr, 'report', body(pid, replaces_id=new)))
    refused(save(sup, 'report', body(pid, replaces_id=by_manager)), 'Ask a manager')
    line = plan_ids(site)[0]
    ok(save(sup, 'report', body(pid, '2026-01-06', plan_date='2026-01-07', lines=[{'plan_line_id': line, 'outcome': 'done'}])))
    refused(save(mgr, 'report', body(pid, replaces_id=by_manager)), 'later report')


def test_a_correction_keeps_the_answers_to_the_last_plan(site):
    sup, pid = site['sup'], site['pid']
    ok(save(sup, 'report', body(pid)))
    line = plan_ids(site)[0]
    answer = body(pid, '2026-01-06', plan_date='2026-01-07', lines=[{'plan_line_id': line, 'outcome': 'done'}])
    first = ok(save(sup, 'report', answer))
    second = ok(save(sup, 'report', {**answer, 'replaces_id': first}))
    with SessionLocal() as db:
        assert db.scalar(select(SiteReportLine).where(SiteReportLine.report_id == second, SiteReportLine.kind == 'today')).plan_line_id == line
    assert line not in plan_ids(site)


def test_nothing_from_another_project_can_be_named(site):
    admin, sup, pid, other = site['admin'], site['sup'], site['pid'], site['other']
    task = approved_form(admin, 'post', '/api/tasks', {'project_id': other, 'title': 'Hidden task'}).json()['id']
    ok(save(admin, 'report', body(other)))
    with SessionLocal() as db:
        hidden = db.scalar(select(SiteReportLine.id).where(SiteReportLine.project_id == other, SiteReportLine.kind == 'tomorrow'))
        report = db.scalar(select(SiteReport.id).where(SiteReport.project_id == other))
    refused(save(sup, 'report', body(pid, lines=[{'text': 'x', 'task_id': task}])), 'task')
    refused(save(sup, 'report', body(pid, lines=[{'text': 'x', 'room_id': 9999}])), 'room')
    refused(save(sup, 'report', body(pid, lines=[{'plan_line_id': hidden, 'outcome': 'done'}])), 'plan')
    refused(save(sup, 'report', body(pid, plan=[{'text': 'x', 'plan_line_id': hidden}])), 'plan')
    refused(save(sup, 'report', body(pid, workers=[{'count': 1, 'contractor_id': 9999}])), 'contractor')
    refused(save(sup, 'report', body(pid, replaces_id=report)), 'this project')
    assert save(sup, 'report', body(other)).status_code == 404
    mine = approved_form(admin, 'post', '/api/tasks', {'project_id': pid, 'title': 'Tile the bath'}).json()['id']
    assert {'id': mine, 'name': 'Tile the bath'} in home(sup, pid)['project']['tasks'] and 'Hidden task' not in json.dumps(home(sup, pid))
    ok(save(sup, 'report', body(pid, lines=[{'text': 'x', 'task_id': mine}])))
    assert next(t for t in admin.get('/api/tasks').json() if t['id'] == mine)['status'] == 'open'      # a report never closes a task


def test_the_same_send_saves_once_and_the_rows_need_a_ticket(site):
    first = save(site['sup'], 'report', body(site['pid']), key='fictional-same-key')
    assert ok(first) == ok(save(site['sup'], 'report', body(site['pid']), key='fictional-same-key'))
    with SessionLocal() as db:
        assert db.scalar(select(func.count(SiteReportWorker.id))) == 2
        db.info['write_source'] = 'api:POST /api/site/save'
        db.add(SiteReportWorker(report_id=1, project_id=site['pid'], count=5))
        with pytest.raises(PermissionError):
            db.flush()
        db.rollback()


def test_an_older_database_gets_the_new_columns(admin):
    from studioos.migrations import apply_migrations
    fresh = {c['name'] for c in inspect(engine).get_columns('site_report_details')}
    with engine.begin() as conn:
        conn.execute(text('DROP INDEX ux_site_report_replaces'))
        for name in ('plan_date', 'no_work_reason', 'replaces_id'):
            conn.execute(text(f'ALTER TABLE site_report_details DROP COLUMN {name}'))
        conn.execute(text('DELETE FROM schema_migrations WHERE version >= 115'))
    apply_migrations(engine)
    assert {c['name'] for c in inspect(engine).get_columns('site_report_details')} == fresh
    assert any(i['name'] == 'ux_site_report_replaces' and i['unique'] for i in inspect(engine).get_indexes('site_report_details'))


# ---------------------------------------------------------------- the form (in node)

FORM = SW[SW.index('// What the form says, as the data to save.'):SW.index('function swReportForm(')]
FILLED = {'date': '2026-01-05', 'plan_date': '2026-01-06', 'planned': [], 'work': [{'text': 'Framing'}, {}], 'workers': [{'trade': 'Mason', 'count': 3}, {}],
          'nobody': False, 'materials': '', 'problems': '', 'plan': [{'text': 'Boards'}, {}], 'no_work': False, 'no_work_reason': ''}


def form(**more):
    return node(FORM, f"swReportData({json.dumps({**FILLED, **more})},7,'2026-01-05')")


@needs_node
def test_empty_lines_are_left_out_of_what_is_sent():
    assert form()['data'] == {'project_id': 7, 'date': '2026-01-05', 'plan_date': '2026-01-06', 'lines': [{'text': 'Framing'}],
                              'workers': [{'trade': 'Mason', 'count': 3}], 'plan': [{'text': 'Boards'}]}
    assert form(nobody=True)['data']['workers'] == []


@needs_node
@pytest.mark.parametrize('change,why', [({'date': ''}, 'Choose today'), ({'date': '2026-01-06'}, 'Choose today'), ({'work': [{}]}, 'what work was done'), ({'workers': [{}]}, 'Nobody on site'),
                                        ({'workers': [{'trade': 'Mason'}]}, 'for Mason'), ({'plan': [{}]}, 'plan for the next day'), ({'no_work': True}, 'no work'),
                                        ({'plan_date': '2026-01-05'}, 'after the report date'), ({'planned': [{'plan_line_id': 1}]}, 'each planned line'),
                                        ({'planned': [{'plan_line_id': 1, 'outcome': 'partly'}]}, 'not finished')])
def test_the_form_says_what_is_missing(change, why):
    assert why in form(**change)['why']


@needs_node
def test_a_draft_from_before_opens_as_lines():
    got = node(FORM, "swDraftShape({date:'2026-01-05',work_done:'Framing\\nWiring',people:'4',tomorrow:'Boards',problems:'Late'})")
    assert got['work'] == [{'text': 'Framing'}, {'text': 'Wiring'}] and got['workers'] == [{'count': 4}] and got['plan'] == [{'text': 'Boards'}] and got['problems'] == 'Late'
