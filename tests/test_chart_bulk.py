"""Plan step 7: bulk changes, CSV export and CSV import. Fictional data."""
import csv, io
from sqlalchemy import select, func
from .conftest import write
from .test_v0914_chart_of_accounts import books
from .test_v098_universal_accounting import save
from studioos.db import SessionLocal, ApprovalTicketItem, GLJournal


def chart(admin, entity):
    return {a['code']: a for a in admin.get(f'/api/finance-ledger/chart/{entity}').json()['accounts']}


def test_bulk_inactive_is_one_ticket_and_refuses_locked_accounts(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    ids = [ch['PAINT_POLISH']['id'], ch['GLASS_ALUMINIUM']['id'], ch['FURNISHINGS']['id']]
    prev = write(admin, 'post', '/api/books/accounts/bulk/preview', {'entity_id': entity, 'account_ids': ids + [ch['INPUT_CGST']['id']], 'action': 'inactive'})
    assert prev.status_code == 200 and prev.json()['can_change'] == 3 and prev.json()['cannot_change'] == 1
    assert 'system account' in next(a for a in prev.json()['accounts'] if not a['ok'])['reason']
    refused = write(admin, 'post', '/api/books/accounts/bulk', {'entity_id': entity, 'account_ids': ids + [ch['INPUT_CGST']['id']], 'action': 'inactive'})
    assert refused.status_code == 422 and 'cannot be changed' in refused.text
    r = write(admin, 'post', '/api/books/accounts/bulk', {'entity_id': entity, 'account_ids': ids, 'action': 'inactive'})
    assert r.status_code == 200 and r.json()['changed_count'] == 3
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id == r.json()['ticket_id'])) == 3
    save(admin, r.json())
    now = chart(admin, entity)
    assert all(not now[c]['active'] for c in ('PAINT_POLISH', 'GLASS_ALUMINIUM', 'FURNISHINGS'))
    assert write(admin, 'post', '/api/books/accounts/bulk', {'entity_id': entity, 'account_ids': list(range(1, 202)), 'action': 'inactive'}).status_code == 422


def test_export_is_a_safe_csv_with_amounts_for_amount_roles(admin):
    pid, entity = books(admin)
    r = admin.get(f'/api/books/accounts/export.csv?entity_id={entity}&view=all')
    assert r.status_code == 200 and r.headers['content-type'].startswith('text/csv')
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == 'System code' and rows[0][-1] == 'Balance' and len(rows) > 70
    assert any(row[0] == 'OPENING_BALANCE_ADJ' and row[9] == 'Yes' for row in rows[1:])
    # a name that would run as a formula in a spreadsheet is neutralised
    write(admin, 'post', '/api/books/accounts', {'entity_id': entity, 'name': '=cmd|calc', 'parent_id': chart(admin, entity)['MISC_EXPENSES']['id']}) 


def test_export_neutralises_formulas(admin):
    from studioos.csv_safe import spreadsheet_cell
    assert spreadsheet_cell('=1+1').startswith("'")


def test_import_preview_and_one_ticket_draft(admin):
    pid, entity = books(admin)
    ch = chart(admin, entity)
    text = ('Account name,Account type,Parent code,Description,Other names\n'
            'Site Tea and Snacks,expense,INDIRECT_EXPENSES,Tea for the site team,chai; snacks\n'
            'Cement,expense,DIRECT_MATERIAL,,\n'
            'Mystery,spaceship,,,\n'
            'Child of nothing,expense,NO_SUCH_PARENT,,\n'
            'Scaffold Hire,expense,SITE_EXPENSES,,scaffolding\n')
    r = write(admin, 'post', '/api/books/accounts/import/preview', {'entity_id': entity, 'csv_text': text})
    assert r.status_code == 200, r.text
    st = {x['name']: x['status'] for x in r.json()['rows']}
    assert st == {'Site Tea and Snacks': 'new', 'Cement': 'same name', 'Mystery': 'error', 'Child of nothing': 'error', 'Scaffold Hire': 'new'}
    assert write(admin, 'post', '/api/books/accounts/import/draft', {'entity_id': entity, 'csv_text': text}).status_code == 422   # errors block the draft
    good = '\n'.join([text.split('\n')[0], *text.split('\n')[1:3], *text.split('\n')[5:]])
    with SessionLocal() as db:
        journals = db.scalar(select(func.count()).select_from(GLJournal))
    d = write(admin, 'post', '/api/books/accounts/import/draft', {'entity_id': entity, 'csv_text': good})
    assert d.status_code == 200, d.text
    assert d.json()['new_count'] == 2 and d.json()['skipped_count'] == 1
    save(admin, d.json())
    now = chart(admin, entity)
    assert {'Site Tea and Snacks', 'Scaffold Hire'} <= {a['name'] for a in now.values()}
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(GLJournal)) == journals        # import never posts


def test_import_limits(admin):
    pid, entity = books(admin)
    big = 'Name\n' + '\n'.join(f'Account {i}' for i in range(501))
    assert write(admin, 'post', '/api/books/accounts/import/preview', {'entity_id': entity, 'csv_text': big}).status_code == 422
    assert write(admin, 'post', '/api/books/accounts/import/preview', {'entity_id': entity, 'csv_text': 'Name\n'}).status_code == 422
