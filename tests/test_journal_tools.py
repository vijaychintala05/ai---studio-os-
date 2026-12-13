"""Plan 17.3: journal templates, copy, CSV import, planned reversal, print, year-end view. Fictional data."""
from studioos import journal_tools as jt
from studioos.db import FinanceManualJournal, FinanceAutoReversal, SessionLocal
from sqlalchemy import select
from datetime import date
from tests.conftest import write
from tests.test_zoho_bookkeeping import _setup_with_chart


def _accounts(admin, entity):
    r = admin.get('/api/books/journal-options').json()
    pick = [a for a in r['accounts'] if a['entity_id'] == entity and not a.get('control')]
    return pick[0]['id'], pick[1]['id'], pick


def _approve(admin, r):
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200


def test_template_copy_reverse_print_and_import(admin):
    entity, _p, _v = _setup_with_chart(admin)
    a, b, pick = _accounts(admin, entity)
    lines = [{'account_id': a, 'side': 'debit', 'amount_paise': 5_000}, {'account_id': b, 'side': 'credit', 'amount_paise': 5_000}]
    bad = write(admin, 'post', '/api/books/journal-templates', {'entity_id': entity, 'name': 'Fictional accrual', 'lines': [lines[0], {**lines[1], 'amount_paise': 4_000}]})
    assert bad.status_code == 422
    t = write(admin, 'post', '/api/books/journal-templates', {'entity_id': entity, 'name': 'Fictional accrual', 'narration': 'Monthly accrual', 'lines': lines})
    assert t.status_code == 200, t.text
    assert len(admin.get('/api/books/journal-templates').json()['templates']) == 1
    _approve(admin, write(admin, 'post', f"/api/books/journal-templates/{t.json()['id']}/use", {'entry_date': '2026-06-10', 'reference': 'ACR-1', 'request_key': 'fictional-use-0001'}))
    with SessionLocal() as db:
        mj = db.scalars(select(FinanceManualJournal)).first()
        assert mj.total_paise == 5_000 and mj.journal_id
        mid = mj.id
    # copy to a new date
    _approve(admin, write(admin, 'post', f'/api/books/manual-journals/{mid}/copy', {'entry_date': '2026-07-10', 'request_key': 'fictional-copy-0001'}))
    # plan a reversal, then the daily job drafts it
    assert write(admin, 'post', f'/api/books/manual-journals/{mid}/reverse-on', {'reverse_on': '2026-06-10'}).status_code == 422
    assert write(admin, 'post', f'/api/books/manual-journals/{mid}/reverse-on', {'reverse_on': '2026-06-11'}).status_code == 200
    assert write(admin, 'post', f'/api/books/manual-journals/{mid}/reverse-on', {'reverse_on': '2026-06-12'}).status_code == 422
    with SessionLocal() as db:
        assert jt.run_due(db, date(2026, 6, 10)) == 0
        assert jt.run_due(db, date(2026, 6, 11)) == 1
        db.commit()
        assert jt.run_due(db, date(2026, 6, 12)) == 0
        r = db.scalars(select(FinanceAutoReversal)).one()
        assert r.ticket_id
    assert write(admin, 'post', f'/api/tickets/{r.ticket_id}/approve-and-save', {}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(FinanceManualJournal).where(FinanceManualJournal.entry_date == '2026-06-11')) is not None
    pdf = admin.get(f'/api/books/manual-journals/{mid}/print.pdf')
    assert pdf.status_code == 200 and pdf.content[:4] == b'%PDF'
    # import
    code_a, code_b = [x for x in pick if x['id'] == a][0]['code'], [x for x in pick if x['id'] == b][0]['code']
    csv_text = f'date,reference,narration,account,debit,credit\n2026-08-01,IMP-1,Fictional import,{code_a},10.50,\n2026-08-01,IMP-1,,{code_b},,10.50\n'
    pv = write(admin, 'post', '/api/books/manual-journals/import', {'entity_id': entity, 'csv_text': csv_text, 'preview': True})
    assert pv.status_code == 200 and pv.json()['journals'][0]['total_paise'] == 1_050, pv.text
    uneven = csv_text.replace('10.50\n', '10.40\n', 1) if False else csv_text.replace(',,10.50\n', ',,10.40\n')
    assert write(admin, 'post', '/api/books/manual-journals/import', {'entity_id': entity, 'csv_text': uneven, 'preview': True}).status_code == 422
    _approve(admin, write(admin, 'post', '/api/books/manual-journals/import', {'entity_id': entity, 'csv_text': csv_text, 'preview': False, 'batch_key': 'fictional-imp-001'}))
    rep = admin.get(f'/api/books/reports/run?kind=year_end_adjustments&entity_id={entity}')
    assert rep.status_code == 200 and 'adjustments' in rep.json()


def test_year_end_logic():
    assert jt.fiscal_year_end('2026-03-31') == '2026-03-31' and jt.fiscal_year_end('2026-04-01') == '2027-03-31'
