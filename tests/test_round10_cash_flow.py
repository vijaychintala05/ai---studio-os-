"""Round 10: the Cash Flow report leaves out money moved between the studio's own accounts and entries
that were undone in the same period, and shows cash at the start and end. Fictional data only."""
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_m2_bill_form import _setup_company_and_vendor


def _approve(admin, res):
    assert res.status_code == 200, res.text
    ok = write(admin, 'post', f"/api/tickets/{res.json()['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'ok'})
    assert ok.status_code == 200, ok.text
    return ok


def _journal(admin, entity_id, day, debit, credit, amount, ref):
    return _approve(admin, write(admin, 'post', '/api/books/manual-journals', {
        'entity_id': entity_id, 'entry_date': day, 'reference': ref, 'narration': 'Fictional entry ' + ref,
        'lines': [{'account_id': debit, 'side': 'debit', 'amount_paise': amount},
                  {'account_id': credit, 'side': 'credit', 'amount_paise': amount}]}))


def test_cash_flow_skips_own_transfers_and_undone_entries(admin):
    entity_id, _, exp_id, other_exp_id, _ = _setup_company_and_vendor(admin)
    opts = admin.get('/api/books/journal-options').json()
    bank_id = next(a['id'] for a in opts['accounts'] if a['entity_id'] == entity_id and a['kind'] == 'bank')
    with SessionLocal() as db:
        cash = GLAccount(entity_id=entity_id, code='1010', name='Fictional Cash', kind='cash', active=True, posting_allowed=True)
        db.add(cash)
        db.commit()
        cash_id = cash.id

    _journal(admin, entity_id, '2026-10-01', bank_id, other_exp_id, 50_000, 'OPEN')        # cash before the period
    _approve(admin, write(admin, 'post', '/api/books/transfers', {
        'entity_id': entity_id, 'from_account_id': bank_id, 'to_account_id': cash_id,
        'amount_paise': 25_000, 'transfer_date': '2026-11-15', 'reference': 'TRF-OWN'}))
    _journal(admin, entity_id, '2026-11-16', exp_id, bank_id, 10_000, 'PAY')
    _journal(admin, entity_id, '2026-11-17', bank_id, exp_id, 7_000, 'BACK')
    _journal(admin, entity_id, '2026-11-18', exp_id, cash_id, 2_000, 'OOPS')
    listing = admin.get('/api/books/journals-and-transfers').json()
    oops = next(x for x in listing['manual_journals'] if x['reference'] == 'OOPS')
    _approve(admin, write(admin, 'post', '/api/universal/proposals', {
        'kind': 'finance_reverse_manual_journal', 'evidence': 'Fictional mistake',
        'data': {'manual_journal_id': oops['id'], 'reason': 'Entered by mistake'}}))

    cf = admin.get(f'/api/books/reports/cash-flow?entity_id={entity_id}&date_from=2026-11-01&date_to=2026-11-30').json()
    assert cf['inflow_paise'] == 7_000 and cf['outflow_paise'] == 10_000
    assert cf['net_cash_change_paise'] == -3_000
    assert cf['opening_cash_paise'] == 50_000 and cf['closing_cash_paise'] == 47_000
    assert all(row['event_type'] != 'INTERNAL_TRANSFER_POSTED' for row in cf['by_event'])
