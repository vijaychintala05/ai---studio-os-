"""Plan 17.4: yearly budgets, copy with a rise, multi-month report, project compare, old reports on the runner. Fictional data."""
import pytest
from studioos import budget_tools as bt
from tests.conftest import approved_form, write
from tests.test_zoho_bookkeeping import _setup_with_chart


def test_year_and_copy_maths():
    out = bt.year_payloads(1, 2, 2026, annual_paise=1_000_001)
    assert len(out) == 12 and sum(p['budget_paise'] for p in out) == 1_000_001 and out[0]['year_month'] == '2026-04' and out[-1]['year_month'] == '2027-03'
    assert out[0]['fiscal_year'] == '2026-27'
    with pytest.raises(ValueError):
        bt.year_payloads(1, 2, 2026, annual_paise=5, monthly_paise=[1] * 12)
    with pytest.raises(ValueError):
        bt.year_payloads(1, 2, 2026, monthly_paise=[0] * 12)
    assert bt.months_between('2026-04-01', '2026-06-30') == ['2026-04', '2026-05', '2026-06']
    with pytest.raises(ValueError):
        bt.months_between('2020-01-01', '2026-12-31')


def test_year_budget_ticket_copy_and_report(admin):
    entity, _p, _v = _setup_with_chart(admin)
    accts = [a for a in admin.get('/api/books/journal-options').json()['accounts'] if a['entity_id'] == entity and a['kind'] in ('expense', 'cost')] \
        or [a for a in admin.get('/api/books/journal-options').json()['accounts'] if a['entity_id'] == entity]
    aid = accts[0]['id']
    r = write(admin, 'post', '/api/books/account-budgets/year', {'entity_id': entity, 'account_id': aid, 'start_year': 2026, 'annual_paise': 1_200_000})
    assert r.status_code == 200 and r.json()['budget_count'] == 12, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    rep = admin.get(f'/api/books/reports/run?kind=budget_vs_actual&entity_id={entity}&date_from=2026-04-01&date_to=2027-03-31')
    assert rep.status_code == 200, rep.text
    row = [x for x in rep.json()['rows'] if x['account_id'] == aid][0]
    assert row['budget_paise'] == 1_200_000 and len(rep.json()['by_month']) == 12
    c = write(admin, 'post', '/api/books/account-budgets/copy-year', {'entity_id': entity, 'from_year': 2026, 'to_year': 2027, 'rise_bps': 1000})
    assert c.status_code == 200 and c.json()['budget_count'] == 12
    assert write(admin, 'post', f"/api/tickets/{c.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    rep2 = admin.get(f'/api/books/reports/run?kind=budget_vs_actual&entity_id={entity}&date_from=2027-04-01&date_to=2028-03-31').json()
    assert [x for x in rep2['rows'] if x['account_id'] == aid][0]['budget_paise'] == 1_320_000
    assert write(admin, 'post', '/api/books/account-budgets/copy-year', {'entity_id': entity, 'from_year': 2026, 'to_year': 2026}).status_code == 422
    assert write(admin, 'post', '/api/books/account-budgets/copy-year', {'entity_id': entity, 'from_year': 2030, 'to_year': 2031}).status_code == 422
    # the old routes now run on the runner and keep their figures
    for path in ('ap-ageing', 'ar-ageing'):
        o = admin.get(f'/api/books/reports/{path}?entity_id={entity}')
        assert o.status_code == 200 and o.json()['report']['kind'] == path.replace('-', '_')
    assert admin.get(f'/api/books/reports/run.pdf?entity_id={entity}&kind=ap_ageing').content[:4] == b'%PDF'
    assert admin.get(f'/api/books/reports/gstr1?entity_id={entity}&date_from=2026-04-01&date_to=2026-06-30').status_code == 200


def test_compare_two_projects(admin):
    from studioos.db import Project, SessionLocal
    from sqlalchemy import select
    entity, _p, _v = _setup_with_chart(admin)
    ids = []
    for name in ('Fictional Compare A', 'Fictional Compare B'):
        assert approved_form(admin, 'post', '/api/projects', {'name': name, 'budget': '1000000'}).status_code == 200
        with SessionLocal() as db:
            ids.append(db.scalar(select(Project.id).where(Project.name == name)))
    r = admin.get(f'/api/books/reports/run?kind=pnl&entity_id={entity}&date_from=2026-04-01&date_to=2026-06-30&compare_projects={ids[0]},{ids[1]}')
    assert r.status_code == 200, r.text
    assert [x['project_id'] for x in r.json()['compare_projects']] == ids
    assert admin.get(f'/api/books/reports/run?kind=pnl&entity_id={entity}&date_from=2026-04-01&date_to=2026-06-30&compare_projects={ids[0]}').status_code == 422
    assert admin.get(f'/api/books/reports/run?kind=trial_balance&entity_id={entity}&compare_projects={ids[0]},{ids[1]}').status_code == 422
    assert admin.get(f'/api/books/reports/run?kind=pnl&entity_id={entity}&compare_projects=a,b').status_code == 422


def test_project_budgets_are_separate_from_company_budgets(admin):
    from studioos.db import Project, SessionLocal
    from sqlalchemy import select
    entity, _p, _v = _setup_with_chart(admin)
    accounts = admin.get('/api/books/journal-options').json()['accounts']
    aid = next(a['id'] for a in accounts if a['entity_id'] == entity and a['kind'] == 'expense')
    assert approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Budget Project', 'budget': '1000000'}).status_code == 200
    with SessionLocal() as db:
        pid = db.scalar(select(Project.id).where(Project.name == 'Fictional Budget Project'))
        # the project must belong to the company before it can carry a budget there
        db.get(Project, pid).company_id = entity
        db.commit()
    r = write(admin, 'post', '/api/books/account-budgets/year', {'entity_id': entity, 'account_id': aid, 'start_year': 2026, 'annual_paise': 2_400_000, 'project_id': pid})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    base = f'/api/books/reports/run?kind=budget_vs_actual&entity_id={entity}&date_from=2026-04-01&date_to=2027-03-31'
    proj = admin.get(base + f'&project_id={pid}').json()
    assert [x for x in proj['rows'] if x['account_id'] == aid][0]['budget_paise'] == 2_400_000 and proj['project_id'] == pid
    assert not [x for x in admin.get(base).json()['rows'] if x['account_id'] == aid]     # the company budget is untouched
    c = write(admin, 'post', '/api/books/account-budgets/copy-year', {'entity_id': entity, 'from_year': 2026, 'to_year': 2027, 'rise_bps': 500, 'project_id': pid})
    assert c.status_code == 200 and c.json()['budget_count'] == 12
