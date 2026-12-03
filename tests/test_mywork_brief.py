"""Tests for the unified daily greeting & brief (My Work, Chat, chat_alerts, rhythm_morning, optional AI).
All names, projects and figures are fictional."""
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import select

from studioos import ai_gateway as GW
from studioos import ai_wiring, chat_alerts, mywork_core as core, mywork_routes, rhythm
from studioos.db import AiCallLog, ChatMessage, Config, SessionLocal, SummaryDelivery, Task, User
from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for

TODAY = dt.date(2026, 12, 3)
STATIC = Path(__file__).resolve().parents[1] / 'studioos' / 'static'


def test_greeting_by_local_hour_edges():
    assert core.greeting_for_hour('Asha Rao', 8) == 'Good morning, Asha.'
    assert core.greeting_for_hour('Asha Rao', 11) == 'Good morning, Asha.'
    assert core.greeting_for_hour('Asha Rao', 12) == 'Good afternoon, Asha.'
    assert core.greeting_for_hour('Asha Rao', 16) == 'Good afternoon, Asha.'
    assert core.greeting_for_hour('Asha Rao', 17) == 'Good evening, Asha.'
    assert core.greeting_for_hour('Asha Rao', 22) == 'Good evening, Asha.'


def test_brief_lines_differ_by_role_and_empty_day():
    site_item = core.make_work_item(
        item_id='site_report:today', title="Submit today's site report", work_type='site_report',
        expected_outcome='Log site report', project_id=1, project_name='Fictional Villa',
        responsible_person='Ravi', assigned_by='', priority='high', due_date=TODAY.isoformat(),
        status='open', next_action='Log site report', today=TODAY,
    )
    b_site = core.daily_brief('Ravi', [site_item], TODAY, 9, 'site_engineer', site_report_missing=True)
    assert any("site report is not in yet" in l['text'].lower() for l in b_site['lines'])

    money_item = core.make_work_item(
        item_id='cost:1', title='Cost approval: Tiles', work_type='money_approval',
        expected_outcome='Approve', project_id=1, project_name='Fictional Villa',
        responsible_person='Meera', assigned_by='Ravi', priority='high', due_date='',
        status='open', next_action='Approve', today=TODAY, can_decide=True, amount_paise=12500000,
    )
    b_acc = core.daily_brief('Meera', [money_item], TODAY, 9, 'accounts')
    assert any('₹1,25,000' in l['text'] for l in b_acc['lines'])

    dr_item = core.make_work_item(
        item_id='drawing:1', title='Revise drawing A-101', work_type='drawing_revision',
        expected_outcome='Upload revised drawing', project_id=1, project_name='Fictional Villa',
        responsible_person='Asha', assigned_by='Manager', priority='high', due_date='',
        status='open', next_action='Review', today=TODAY,
    )
    b_arch = core.daily_brief('Asha', [dr_item], TODAY, 9, 'architect')
    assert any('drawing' in l['text'].lower() and 'revision' in l['text'].lower() for l in b_arch['lines'])

    upcoming = core.make_work_item(
        item_id='task:9', title='Fictional site handover', work_type='task',
        expected_outcome='Done', project_id=1, project_name='Fictional Villa',
        responsible_person='Asha', assigned_by='', priority='medium', due_date='2026-12-10',
        status='open', next_action='Start', today=TODAY,
    )
    b_empty_next = core.daily_brief('Asha', [upcoming], TODAY, 9, 'architect')
    assert 'Next up: Fictional site handover on 2026-12-10' in b_empty_next['headline']

    b_clear = core.daily_brief('Asha', [], TODAY, 9, 'architect')
    assert b_clear['headline'] == 'Your list is clear.'


def test_ai_brief_rewording_fact_check_and_caching(admin, monkeypatch):
    mywork_routes.reset_brief_cache()
    monkeypatch.setenv('STUDIOOS_ALLOW_LIVE_AI', 'true')
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Cedar Home'}).json()['id']
    approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional kitchen layout', 'assignee': 'admin', 'due_date': '2026-12-01',
    })

    with SessionLocal() as db:
        ai_wiring.save_settings(db, {
            'enabled': True, 'provider': 'openai', 'model': 'gpt-4o-mini',
            'monthly_cap_usd': '5', 'input_usd_per_1m': '0.15', 'output_usd_per_1m': '0.60',
        }, actor='admin')
        db.add(Config(key=mywork_routes.AI_BRIEF_SETTING_KEY, value='true'))
        db.commit()
        user = db.scalar(select(User).where(User.username == 'admin'))
        chat_before = len(db.scalars(select(ChatMessage)).all())
        task_before = len(db.scalars(select(Task)).all())

        # 1. Valid reply -> used and marked 'ai', cached on second call
        good_tr = GW.FakeTransport('You have 1 thing today: 1 overdue. Start with Fictional kitchen layout, Fictional Cedar Home.', 20, 20)
        b1 = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=9, transport=good_tr)
        assert b1['written_by'] == 'ai'
        assert len(good_tr.calls) == 1

        b2 = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=9, transport=good_tr)
        assert b2['written_by'] == 'ai'
        assert len(good_tr.calls) == 1          # cached for same facts_hash

        # 2. Invented number/amount/name -> rejected, falls back to auto, logs 'invalid'
        mywork_routes.reset_brief_cache()
        bad_tr = GW.FakeTransport('You have 99 things today and ₹5,00,000 due for Fictional Phantom Tower.', 20, 20)
        b_bad = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=9, transport=bad_tr)
        assert b_bad['written_by'] == 'auto'
        outcomes = [r.outcome for r in db.scalars(select(AiCallLog).order_by(AiCallLog.id)).all()]
        assert 'invalid' in outcomes

        # 3. Over-long reply (>400 chars) -> falls back to auto
        mywork_routes.reset_brief_cache()
        long_tr = GW.FakeTransport('Start with Fictional kitchen layout. ' * 20, 20, 100)
        b_long = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=9, transport=long_tr)
        assert b_long['written_by'] == 'auto'

        # 4. Transport error -> falls back to auto
        mywork_routes.reset_brief_cache()
        err_tr = GW.FakeTransport('', fail=RuntimeError('boom'))
        b_err = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=9, transport=err_tr)
        assert b_err['written_by'] == 'auto'

        # Read-only guarantee: zero chat messages or tasks added
        assert len(db.scalars(select(ChatMessage)).all()) == chat_before
        assert len(db.scalars(select(Task)).all()) == task_before


def test_chat_alerts_and_rhythm_morning_match_automatic_brief(admin):
    mywork_routes.reset_brief_cache()
    pid = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Pine Studio'}).json()['id']
    approved_form(admin, 'post', '/api/tasks', {
        'project_id': pid, 'title': 'Fictional ceiling detail', 'assignee': 'admin', 'due_date': '2026-11-01',
    })
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == 'admin'))
        auto = mywork_routes.build_brief_for_user(db, user, today=TODAY, hour=8, allow_ai=False)
        cards = chat_alerts.cards_for(db, user, TODAY, {})
        morning_card = next(c for c in cards if c['key'] == 'morning')
        assert morning_card['text'] == auto['text']

        rhythm.run_morning(db, TODAY)
        db.commit()
        delivered = db.scalar(select(SummaryDelivery).where(
            SummaryDelivery.summary_key == 'rhythm_morning',
            SummaryDelivery.user_id == user.id,
            SummaryDelivery.period == TODAY.isoformat(),
        ))
        assert delivered is not None
        assert delivered.text == auto['text']


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_chat_brief_should_show_rules_in_node():
    chat_js = (STATIC / 'chat.js').read_text(encoding='utf-8')
    start = chat_js.index('function briefShouldShow(')
    end = chat_js.index('\n}', start) + 2
    fn_src = chat_js[start:end]
    script = fn_src + """
    console.log(JSON.stringify({
      firstMorning: briefShouldShow('', '2026-12-03', 9, {enabled: true, snoozed: false}, 'architect'),
      alreadySeen: briefShouldShow('2026-12-03', '2026-12-03', 9, {enabled: true, snoozed: false}, 'architect'),
      afterNoon: briefShouldShow('', '2026-12-03', 12, {enabled: true, snoozed: false}, 'architect'),
      snoozed: briefShouldShow('', '2026-12-03', 9, {enabled: true, snoozed: true}, 'architect'),
      disabled: briefShouldShow('', '2026-12-03', 9, {enabled: false, snoozed: false}, 'architect'),
      viewer: briefShouldShow('', '2026-12-03', 9, {enabled: true, snoozed: false}, 'viewer'),
    }));
    """
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    res = json.loads(out.stdout)
    assert res == {
        'firstMorning': True,
        'alreadySeen': False,
        'afterNoon': False,
        'snoozed': False,
        'disabled': False,
        'viewer': False,
    }
