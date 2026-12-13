"""A bank reconciliation statement for a past date treats a match made with a later statement line as not yet
cleared on that date (fictional data only).

A payment booked on 1 January that reached the bank on 3 January is an uncleared payment on 2 January. Before, once
it was matched it dropped out of the uncleared list for every date, so the statement for 2 January showed a
difference that was not really there (Zoho's reconciliation for a past date counts it as uncleared)."""
from tests.conftest import write
from tests.test_finance_intake import imported, setup
from tests.test_v0140_intake_app import _up
from tests.test_v098_universal_accounting import propose, save


def _matched_with_a_later_statement_line(admin, tmp_path, monkeypatch):
    entity = setup(admin, tmp_path, monkeypatch)
    raw = (b'recipe,date,reference,project,amount,item,party,settlement,gst_rate,gst_type,gst_mode\n'
           b'expense,2026-01-01,FX-L1,Fictional Project A,1.19,transport,,bank,0,intra,none\n')
    source = _up(admin, 'fictional-late-money.csv', raw).json()
    draft = imported(admin, source['id'], entity)
    saved = write(admin, 'post', f'/api/tickets/{draft["ticket_id"]}/approve-and-save', {})
    assert saved.status_code == 200, saved.text
    journal = saved.json()['committed_records'][0]['journal_id']
    bank = admin.get(f'/api/finance-ledger/banks/{entity}').json()[0]['id']
    source = _up(admin, 'fictional-late-bank.csv', b'date,reference,signed_amount_paise\n2026-01-03,FX-L1,-119\n').json()
    save(admin, propose(admin, 'intake_file_accept', {'intake_id': source['id'], 'name': 'Fictional late statement'}))
    draft = imported(admin, source['id'], entity, 'bank_statement', bank)
    saved = write(admin, 'post', f'/api/tickets/{draft["ticket_id"]}/approve-and-save', {})
    assert saved.status_code == 200, saved.text
    line = saved.json()['committed_records'][0]['id']
    r = write(admin, 'post', f'/api/finance-ledger/banks/{bank}/reconciliation-draft',
              {'matches': [{'statement_line_id': line, 'journal_id': journal}]})
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {}).status_code == 200
    return bank, journal


def test_a_payment_cleared_after_the_date_is_still_uncleared_on_that_date(admin, tmp_path, monkeypatch):
    bank, journal = _matched_with_a_later_statement_line(admin, tmp_path, monkeypatch)
    on_the_2nd = admin.get(f'/api/books/banks/{bank}/brs?as_of=2026-01-02').json()
    assert [p['journal_id'] for p in on_the_2nd['uncleared_payments']] == [journal]
    assert on_the_2nd['reconciled'] is True and on_the_2nd['difference_paise'] == 0, on_the_2nd
    on_the_3rd = admin.get(f'/api/books/banks/{bank}/brs?as_of=2026-01-03').json()
    assert on_the_3rd['uncleared_payments'] == [] and on_the_3rd['reconciled'] is True, on_the_3rd
