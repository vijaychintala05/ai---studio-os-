"""Regression tests for usability evaluation findings F-01 through F-15 (fictional data only)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from studioos import db as dbm
from studioos.demo_extractor import interpret
from studioos.providers import offline_parse
from .conftest import write
from .test_v098_universal_accounting import finance_setup

ROOT = Path(__file__).resolve().parent.parent


def test_f01_and_f08_sales_options_ar_fallback_and_state_code_without_gstin(admin: TestClient):
    company = finance_setup(admin)
    with dbm.SessionLocal() as db:
        c = dbm.Party(name='Fictional Telangana Client', kind='client', state_code='36', gstin='', phone='9876500001')
        db.add(c)
        ar = db.scalar(select(dbm.GLAccount).where(
            dbm.GLAccount.entity_id == company,
            dbm.GLAccount.name == 'Accounts Receivable',
        ))
        if ar is not None:
            ar.name = 'Trade Debtors'
            ar.kind = 'debtor'
        else:
            db.add(dbm.GLAccount(
                entity_id=company, code='AR_TEST_1', name='Trade Debtors',
                kind='debtor', active=True, posting_allowed=True,
            ))
        db.commit()
        client_id = c.id

    r = admin.get('/api/sales/options')
    assert r.status_code == 200, r.text
    body = r.json()
    comp = next(x for x in body['companies'] if x['id'] == company)
    assert comp['accounts']['receivable'] is not None
    found = next(x for x in body['clients'] if x['id'] == client_id)
    assert set(found.keys()) == {'id', 'name', 'state_code', 'payment_terms_days'}
    assert found['state_code'] == '36'


def test_f02_update_task_persists_new_subtasks_without_duplicates(admin: TestClient):
    r = write(admin, 'post', '/api/tasks', {
        'title': 'Fictional Parent Task',
        'task_type': 'personal',
        'direct_save': True,
    })
    assert r.status_code == 200, r.text
    with dbm.SessionLocal() as db:
        parent = db.scalar(select(dbm.Task).where(dbm.Task.title == 'Fictional Parent Task').order_by(dbm.Task.id.desc()))
        assert parent is not None
        task_id = parent.id

    u1 = write(admin, 'patch', f'/api/tasks/{task_id}', {
        'title': 'Fictional Parent Task',
        'subtasks': ['Fictional Subtask Alpha', 'Fictional Subtask Beta'],
        'direct_save': True,
    })
    assert u1.status_code == 200, u1.text

    u2 = write(admin, 'patch', f'/api/tasks/{task_id}', {
        'title': 'Fictional Parent Task',
        'subtasks': ['Fictional Subtask Alpha', 'Fictional Subtask Gamma'],
        'direct_save': True,
    })
    assert u2.status_code == 200, u2.text

    from studioos.task_panel import TaskStructure
    with dbm.SessionLocal() as db:
        child_ids = list(db.scalars(select(TaskStructure.task_id).where(
            TaskStructure.parent_task_id == task_id,
        )))
        children = list(db.scalars(select(dbm.Task).where(
            dbm.Task.id.in_(child_ids),
            dbm.Task.deleted_at.is_(None),
        ).order_by(dbm.Task.id)))
        titles = [t.title for t in children]
    assert titles == ['Fictional Subtask Alpha', 'Fictional Subtask Beta', 'Fictional Subtask Gamma']


def test_f07_client_party_page_includes_client_statement_and_profile(admin: TestClient):
    finance_setup(admin)
    with dbm.SessionLocal() as db:
        c = dbm.Party(
            name='Fictional Statement Client', kind='client',
            state_code='36', email='billing@fictional.example', phone='9876500002',
        )
        db.add(c)
        db.commit()
        cid = c.id

    r = admin.get(f'/api/books/parties/{cid}')
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['party']['state_code'] == '36'
    assert body['party']['email'] == 'billing@fictional.example'
    assert 'client_statement' in body
    assert 'invoices' in body['client_statement']


def test_f03_and_f09_demo_extractor_single_word_vendor_and_clean_entities():
    parties = [
        {'id': 1, 'name': 'SingleWordVendor', 'kind': 'vendor'},
        {'id': 2, 'name': 'Fictional Client One', 'kind': 'client'},
    ]
    projects = [{'id': 1, 'name': 'Fictional Villa'}]

    res_client = interpret(
        'Create a new client named Fictional Studio Client with phone 9876543210',
        projects, parties,
    )
    assert res_client['intent'] == 'create_client'
    assert res_client['data']['name'] == 'Fictional Studio Client'
    assert res_client['data']['phone'] == '9876543210'

    res_vendor = interpret(
        'Create a new vendor named Fictional Timber Co with phone 9876501122',
        projects, parties,
    )
    assert res_vendor['intent'] == 'create_vendor'
    assert res_vendor['data']['name'] == 'Fictional Timber Co'
    assert res_vendor['data']['phone'] == '9876501122'

    res_proj = interpret(
        'Create a new project named Fictional Loft for Fictional Client One in Hyderabad',
        projects, parties,
    )
    assert res_proj['intent'] == 'create_project'
    assert res_proj['data']['name'] == 'Fictional Loft'
    assert res_proj['data']['client'] == 'Fictional Client One'
    assert res_proj['data']['location'] == 'Hyderabad'

    res_task = interpret(
        'Create a task titled Check lighting layout for Fictional Villa, assign it to Priya Nair, and set the due date to 2026-12-20',
        projects, parties,
    )
    assert res_task['intent'] == 'create_task'
    assert res_task['data']['title'] == 'Check lighting layout'
    assert res_task['data']['assignee'] == 'Priya Nair'
    assert res_task['data']['due_date'] == '2026-12-20'


def test_f10_team_capacity_includes_completed_tasks(admin: TestClient):
    r = admin.get('/api/work-mgmt/capacity')
    assert r.status_code == 200, r.text
    rows = r.json()['capacity']
    assert rows
    assert all('completed_tasks' in row for row in rows)


def test_f13_offline_parse_tasks_assigned_to_person():
    parsed = offline_parse('Show tasks assigned to Priya Nair', [], [])
    assert parsed['intent'] == 'query_tasks'
    assert parsed['data']['assignee'] == 'Priya Nair'


def test_f14_and_f15_sense_review_rows_formats_bps_and_enums():
    js = (ROOT / 'studioos' / 'static' / 'sense_ux.js').read_text(encoding='utf-8')
    start = js.index('function senseReviewRows')
    end = js.index('async function senseOfferImmediateReview')
    fn_src = js[start:end]
    app = (ROOT / 'studioos' / 'static' / 'app.js').read_text(encoding='utf-8')
    year_src = app[app.index('function yearBudgetFacts'):]
    year_src = year_src[:year_src.index('\n}\n') + 3]
    script = (
        'const esc = s => String(s); const inr = n => "₹" + n;\n'
        + year_src + fn_src
        + '\nconsole.log(JSON.stringify(senseReviewRows([{item_type: "finance_expense", '
        + 'after: {amount_paise: 150000, markup_bps: 1000, billable: true, scope: "not_decided"}}])));'
    )
    out = subprocess.check_output(['node', '-e', script], text=True, cwd=str(ROOT))
    html = json.loads(out)
    assert '10%' in html
    assert '1000' not in html
    assert 'Not decided' in html
    assert 'Yes' in html
