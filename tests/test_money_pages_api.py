"""What the Money pages need from the server: every expense and one expense in full, bill and invoice details, the
attachments list, a filtered activity log, the bank's own words on a statement line, and a server that keeps answering
while sign-ins wait for the database. Fictional data only."""
import asyncio
import time

import httpx
from sqlalchemy import text

from studioos.bank_feed import parse_bank_csv
from tests.conftest import write
from tests.test_finance_expense import expense_data
from tests.test_integrity_direct_bills import _bill
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_money_document_dates import draft
from tests.test_v018_time_app import staff
from tests.test_v0910_inventory_reconciliation import evidence_doc
from tests.test_v098_universal_accounting import finance_setup, save
from tests.test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def approve(client, response):
    assert response.status_code == 200, response.text
    saved = write(client, 'post', f'/api/tickets/{response.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'})
    assert saved.status_code == 200, saved.text


def test_one_expense_opens_with_its_journal_and_history_and_stays_findable_after_reversal(admin):
    company = finance_setup(admin)
    posted = save(admin, draft(admin, 'finance_expense', expense_data(admin, company, amount_paise=12_345)).json())
    page = admin.get(f'/api/books/expenses/{posted["id"]}/details').json()
    assert page['expense']['amount_paise'] == 12_345 and page['expense']['can_reverse'] is True
    assert page['expense']['has_receipt'] is False and page['expense']['expense_account']
    assert sum(x['amount_paise'] for x in page['journal'] if x['side'] == 'debit') == 12_345
    assert sum(x['amount_paise'] for x in page['journal'] if x['side'] == 'credit') == 12_345
    assert [x['text'] for x in page['history']] == ['Sent for approval', 'Approved and saved']
    assert all(x['by'] and x['at'] for x in page['history'])
    voucher = page['voucher']
    assert voucher['company'] and voucher['amount_words'] == 'Indian Rupees One Hundred Twenty Three and Forty Five Paise Only'

    save(admin, draft(admin, 'finance_reverse_expense', {'expense_id': posted['id'], 'reason': 'Fictional duplicate'}).json())
    assert admin.get('/api/books/expenses').json()['expenses'] == []
    [row] = admin.get('/api/books/expenses?include_reversed=true').json()['expenses']
    assert row['reversed'] is True and row['can_reverse'] is False
    page = admin.get(f'/api/books/expenses/{posted["id"]}/details').json()
    assert page['history'][-1]['text'] == 'Reversed: Fictional duplicate' and len({x['journal_id'] for x in page['journal']}) == 2


def test_expense_page_follows_role_and_project_access(admin):
    company = finance_setup(admin)
    posted = save(admin, draft(admin, 'finance_expense', expense_data(admin, company)).json())
    site, _ = staff(admin, 'fictional-exp-page-site', 'site_engineer')
    assert site.get(f'/api/books/expenses/{posted["id"]}/details').status_code == 403
    assert admin.get('/api/books/expenses/999999/details').status_code == 404
    assert admin.get('/api/books/expenses/inbox-matches?entity_id=' + str(company)).status_code == 200   # the older address is not read as an expense number


def test_a_person_sees_only_expenses_of_their_projects(admin, monkeypatch):
    company = finance_setup(admin)
    posted = save(admin, draft(admin, 'finance_expense', expense_data(admin, company)).json())
    monkeypatch.setattr('studioos.books_routes.visible_project_ids', lambda db, user: set())
    assert admin.get('/api/books/expenses?include_reversed=true').json()['expenses'] == []
    assert admin.get(f'/api/books/expenses/{posted["id"]}/details').status_code == 404
    assert admin.get(f'/api/books/attachments/entries?entity_id={company}').json()['entries'] == []


def test_bill_details_and_attachment_entries_name_supplier_dates_lines_and_project(admin):
    entity, vendor, account, _, project = _setup_company_and_vendor(admin)
    approve(admin, write(admin, 'post', '/api/books/bills', {
        'entity_id': entity, 'supplier_id': vendor, 'invoice_number': 'FICT-DET-1', 'bill_date': '2026-11-10',
        'due_date': '2026-12-10', 'payment_terms_days': 30, 'amount_paise': 50_000,
        'lines': [{'account_id': account, 'project_id': project, 'description': 'Fictional ply', 'amount_paise': 50_000}]}))
    [bill] = admin.get('/api/books/bills-list').json()['bills']
    assert bill['project_ids'] == [project] and bill['project']
    details = admin.get(f'/api/books/bills/{bill["id"]}/payment-history').json()['details']
    assert details['party_id'] == vendor and details['party_name'] == bill['supplier_name']
    assert (details['date'], details['due_date'], details['subtotal_paise']) == ('2026-11-10', '2026-12-10', 50_000)
    assert details['lines'][0]['description'] == 'Fictional ply' and details['lines'][0]['project'] == bill['project']
    [entry] = admin.get(f'/api/books/attachments/entries?entity_id={entity}').json()['entries']
    assert (entry['kind'], entry['id'], entry['who'], entry['reference'], entry['amount_paise'], entry['files']) == (
        'direct_bill', bill['id'], bill['supplier_name'], 'FICT-DET-1', 50_000, 0)


def test_activity_log_can_leave_out_sign_ins_and_be_searched(admin):
    finance_setup(admin)
    everything = admin.get('/api/activity?limit=500').json()
    assert any(x['action'] == 'login' for x in everything)
    changes = admin.get('/api/activity?kind=changes&limit=500').json()
    assert changes and not any(x['action'] in ('login', 'ticket_content_fingerprint') for x in changes)
    assert {x['action'] for x in admin.get('/api/activity?kind=sign_in').json()} == {'login'}
    assert admin.get('/api/activity?q=zzfictionalzz').json() == []
    assert admin.get('/api/activity?day_to=2001-01-01').json() == [] and admin.get('/api/activity?day_from=2001-01-01').json()
    assert admin.get('/api/activity?day_from=nonsense').status_code == 422
    assert 'admin' in [p['actor'] for p in admin.get('/api/activity/people').json()]


def test_bank_words_are_kept_beside_the_reference():
    [row] = parse_bank_csv('Date,Reference,Narration,Debit,Credit\n12/11/2026,UTR-77,UPI Fictional Paints,500.00,\n')
    assert row['statement_reference'] == 'UTR-77' and row['narration'] == 'UPI Fictional Paints'
    # The reference decides what was already imported, so which column it comes from must not change.
    [row] = parse_bank_csv('Date,Narration,Chq./Ref.No.,Debit,Credit\n12/11/2026,UPI Fictional Paints,0000123,500.00,\n')
    assert row['statement_reference'] == 'UPI Fictional Paints' and row['narration'] == '0000123'


def test_imported_bank_line_shows_its_description_and_a_rule_reads_it(admin, tmp_path, monkeypatch):
    entity, _, account, _, _ = _setup_company_and_vendor(admin)
    bank = admin.get('/api/books/home').json()['companies'][0]['banks'][0]['id']
    approve(admin, write(admin, 'post', '/api/books/bank-rules', {
        'entity_id': entity, 'bank_id': bank, 'match_text': 'fictional paints', 'direction': 'outflow', 'suggested_account_id': account}))
    approve(admin, write(admin, 'post', f'/api/books/bank-feed/{bank}/import-csv', {
        'csv_text': 'Date,Reference,Narration,Debit,Credit\n12/11/2026,UTR-77,UPI Fictional Paints,500.00,\n',
        'evidence_document_id': evidence_doc(tmp_path, monkeypatch)}))
    [line] = admin.get(f'/api/books/bank-feed/{bank}').json()['uncategorised']
    assert line['statement_reference'] == 'UTR-77' and line['description'] == 'UPI Fictional Paints'
    assert line['rule_suggestion']['suggested_account_id'] == account
    [seen] = admin.get(f'/api/finance-ledger/bank-statement-lines/{bank}').json()['lines']
    assert seen['description'] == 'UPI Fictional Paints'


def test_bank_description_upgrade_matches_a_fresh_database(tmp_path, monkeypatch):
    from studioos.migrations import apply_migrations
    from tests.test_v72_task_panel_schema import isolated_engine, table_shape
    monkeypatch.setattr('studioos.migrations.before_schema_migration', lambda *_: None)
    name = 'finance_bank_statement_lines'
    with isolated_engine(tmp_path, 'bankwords') as engine:
        apply_migrations(engine)
        with engine.begin() as conn:
            expected = table_shape(conn, name)
            conn.execute(text(f'ALTER TABLE {name} DROP COLUMN description'))
            conn.execute(text('DELETE FROM schema_migrations WHERE version>=107'))
        apply_migrations(engine)
        apply_migrations(engine)
        with engine.connect() as conn:
            assert table_shape(conn, name) == expected
            assert conn.scalar(text('SELECT count(*) FROM schema_migrations WHERE version=107')) == 1


def test_the_server_keeps_answering_while_sign_in_waits_for_the_database(client, monkeypatch):
    """A slow or busy database must hold up only the request that waits for it. It used to stop every request."""
    from studioos import main
    real = main.session_from_request

    def slow(request, db):
        time.sleep(0.5)
        return real(request, db)

    monkeypatch.setattr(main, 'session_from_request', slow)

    async def run():
        longest, stop = 0.0, False

        async def heartbeat():
            nonlocal longest
            while not stop:
                began = time.perf_counter()
                await asyncio.sleep(0.01)
                longest = max(longest, time.perf_counter() - began)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://testserver') as http:
            beat = asyncio.create_task(heartbeat())
            answers = await asyncio.gather(*(http.get('/api/tasks') for _ in range(4)))
            stop = True
            await beat
        return longest, {a.status_code for a in answers}

    longest, codes = asyncio.run(run())
    assert codes == {401} and longest < 0.3, longest


def test_contacts_show_what_is_owed_from_the_same_figures_as_bills(admin):
    entity, pid, vid = _setup_with_chart(admin)
    bill = _bill(admin, entity, vid, pid, _acc_by_code(entity, 'CEMENT'), number='CT-ONE')
    owed = next(b for b in admin.get('/api/books/bills-list').json()['bills'] if b['id'] == bill)['owed_paise']
    row = next(c for c in admin.get('/api/books/contacts').json()['contacts'] if c['id'] == vid)
    assert row['kind'] == 'vendor' and row['we_owe_paise'] == owed > 0 and row['owes_us_paise'] == 0


def test_contacts_are_for_people_who_see_amounts(admin):
    finance_setup(admin)
    site, _ = staff(admin, 'fictional-contacts-site', 'site_engineer')
    assert site.get('/api/books/contacts').status_code == 403
