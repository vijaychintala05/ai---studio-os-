"""v101: the firm's item and material list. A supplier bill line can name an item, so the same material is named the same
way on every bill and its cost can be compared across projects. Checked through approvals, as the screens send it.
Fictional data only."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, inspect, select, text

from studioos.db import Base, FinanceDirectBill, FinanceDirectBillLine, FinanceItem, SessionLocal
from studioos.migrations import LATEST_VERSION, apply_migrations
from studioos.work_mgmt_models import BOQ_UNITS

from .conftest import write
from .test_books_projects_one_truth import _new_project, ok
from .test_zoho_bookkeeping import _acc_by_code, _setup_with_chart


def _propose_item(admin, data, kind='finance_item'):
    return write(admin, 'post', '/api/finance-ledger/proposals', {'kind': kind, 'data': data, 'evidence': 'Fictional test'})


def _item(admin, name, unit):
    r = _propose_item(admin, {'name': name, 'unit': unit})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    return next(i for i in admin.get('/api/books/items').json()['items'] if i['name'] == name)


def _bill(admin, entity, vid, number, lines):
    body = {'entity_id': entity, 'supplier_id': vid, 'invoice_number': number, 'bill_date': '2026-04-10',
            'due_date': '2026-05-10', 'payment_terms_days': 30, 'supply_type': 'intra', 'tds_section': '', 'tds_paise': 0,
            'amount_paise': sum(ln['amount_paise'] for ln in lines), 'lines': lines}
    return write(admin, 'post', '/api/books/bills', body)


def test_v101_upgrade_matches_fresh_schema(tmp_path):
    fresh = create_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    apply_migrations(fresh)
    upgraded = create_engine(f"sqlite:///{tmp_path / 'upgraded.db'}")
    Base.metadata.create_all(upgraded)
    with upgraded.begin() as conn:
        conn.execute(text('DROP TABLE finance_items'))
        table = 'finance_direct_bill_lines'      # rebuilt as it was at v100, without the two new columns (empty here)
        keep = ', '.join(c['name'] for c in inspect(conn).get_columns(table) if c['name'] not in ('item_id', 'quantity_milli'))
        conn.execute(text(f'CREATE TABLE old_{table} AS SELECT {keep} FROM {table}'))
        conn.execute(text(f'DROP TABLE {table}'))
        conn.execute(text(f'ALTER TABLE old_{table} RENAME TO {table}'))
        conn.execute(text('DELETE FROM schema_migrations'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) VALUES (100, 'v100', CURRENT_TIMESTAMP)"))
    apply_migrations(upgraded)
    with upgraded.connect() as conn:
        assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION >= 101   # later versions add on top
    fi, ui = inspect(fresh), inspect(upgraded)
    assert set(fi.get_table_names()) == set(ui.get_table_names())
    for tbl in ('finance_items', 'finance_direct_bill_lines'):
        assert {c['name'] for c in fi.get_columns(tbl)} == {c['name'] for c in ui.get_columns(tbl)}, tbl
    assert 'ix_finance_direct_bill_lines_item_id' in {i['name'] for i in ui.get_indexes('finance_direct_bill_lines')}


def test_an_item_is_added_once_changed_by_unit_and_retired_through_approval(admin):
    ply = _item(admin, '18mm BWP plywood', 'sheets')
    assert admin.get('/api/books/items').json()['units'] == list(BOQ_UNITS)
    # The same material spelled another way is the same item, so it can't be added twice.
    again = _propose_item(admin, {'name': '18 mm bwp-Plywood', 'unit': 'sheets'})
    assert again.status_code in (400, 422) and 'already on the item list' in again.text
    bad_unit = _propose_item(admin, {'name': 'Fictional laminate', 'unit': 'boxes'})
    assert bad_unit.status_code in (400, 422) and 'Choose a unit' in bad_unit.text
    # A change keeps the item and makes a new approved version; the list shows only the newest.
    r = _propose_item(admin, {'item_id': ply['id'], 'name': '18mm BWP Plywood', 'unit': 'sqft'})
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    listed = [i for i in admin.get('/api/books/items').json()['items'] if i['name'].lower() == '18mm bwp plywood']
    assert len(listed) == 1 and listed[0]['unit'] == 'sqft'
    r = _propose_item(admin, {'item_id': listed[0]['id']}, kind='finance_item_retire')
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    assert not [i for i in admin.get('/api/books/items').json()['items'] if i['name'].lower() == '18mm bwp plywood']
    with SessionLocal() as db:                    # nothing was edited in place: three approved rows for one key
        assert len(db.scalars(select(FinanceItem).where(FinanceItem.item_key == '18mmbwpplywood')).all()) == 3


def test_a_bill_line_names_an_item_with_a_decimal_quantity_and_costs_compare_by_project(admin):
    entity, _, vid = _setup_with_chart(admin)
    cement = _acc_by_code(entity, 'CEMENT')
    villa = _new_project(admin, 'Fictional Item Villa', company_id=entity)
    flat = _new_project(admin, 'Fictional Item Flat', company_id=entity)
    lam = _item(admin, 'Fictional laminate 1mm', 'sheets')
    line = {'account_id': cement.id, 'description': '', 'tax_rate_bps': 0, 'item_id': lam['id']}
    no_qty = _bill(admin, entity, vid, 'ITEM-0', [{**line, 'project_id': villa, 'amount_paise': 10_000}])
    assert no_qty.status_code in (400, 422) and 'quantity and rate' in no_qty.text
    # 2.5 sheets at Rs 1,200.33 = Rs 3,000.825, rounded to Rs 3,000.83 (half a paisa up), as quotes and invoices round.
    wrong = _bill(admin, entity, vid, 'ITEM-1', [{**line, 'project_id': villa, 'quantity': '2.5',
                                                    'unit_rate_paise': 120_033, 'amount_paise': 300_082}])
    assert wrong.status_code in (400, 422) and 'quantity times unit rate' in wrong.text
    r = _bill(admin, entity, vid, 'ITEM-1', [{**line, 'project_id': villa, 'quantity': 2.5,
                                               'unit_rate_paise': 120_033, 'amount_paise': 300_083}])
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    r = _bill(admin, entity, vid, 'ITEM-2', [{**line, 'project_id': flat, 'quantity': 10,
                                               'unit_rate_paise': 110_000, 'amount_paise': 1_100_000}])
    assert r.status_code == 200, r.text
    ok(admin, r.json()['ticket_id'])
    with SessionLocal() as db:
        bill = db.scalar(select(FinanceDirectBill).where(FinanceDirectBill.invoice_number == 'ITEM-1'))
        ln = db.scalar(select(FinanceDirectBillLine).where(FinanceDirectBillLine.bill_id == bill.id))
        assert (ln.item_id, ln.quantity_milli, ln.quantity, ln.description) == (lam['id'], 2500, 3, 'Fictional laminate 1mm')
    costs = admin.get(f"/api/books/items/{lam['id']}/costs").json()
    by_name = {row['project']: row for row in costs['projects']}
    assert by_name['Fictional Item Villa']['quantity'] == 2.5 and by_name['Fictional Item Villa']['amount_paise'] == 300_083
    assert by_name['Fictional Item Villa']['average_rate_paise'] == 120_033
    assert by_name['Fictional Item Flat']['average_rate_paise'] == 110_000
    tpl = admin.get(f'/api/books/bills/{bill.id}/copy-template').json()['lines'][0]
    assert (tpl['quantity'], tpl['item_id']) == (2.5, lam['id'])


def test_the_bill_form_offers_the_item_list_and_decimal_quantities(admin):
    _setup_with_chart(admin)
    opts = admin.get('/api/books/bill-options').json()
    assert 'items' in opts and opts['units'] == list(BOQ_UNITS)
    js = (Path(__file__).resolve().parent.parent / 'studioos' / 'static' / 'books.js').read_text()
    assert 'name="line_item"' in js and "kind: 'finance_item'" in js and 'bkQtyAmount' in js
    assert '\\d{1,3}' in js                       # up to three decimals, like quotes and invoices
