"""A purchase order line may name the BOQ item it buys for. The owner then approves an order that takes the total
ordered for that BOQ item above the BOQ quantity plus the wastage allowance (8% by default). Item names are matched
loosely ("Plywood 18 mm" is "18mm plywood") when comparing a rate with the vendor's last rate. Fictional data only."""
import pytest
from sqlalchemy import select

from studioos import po_rules_core as c
from studioos.db import SessionLocal
from studioos.po_rules import reasons_for
from studioos.po_models import PoLine
from tests.conftest import approved_form, write
from tests.test_po_owner_approval import L, _supplier
from tests.test_v018_time_app import staff
from tests.test_v098_universal_accounting import finance_setup, project, propose, save


# ------------------------------------------------------------------ pure rules

def test_item_names_match_however_they_are_written():
    assert c.item_key('Plywood 18 mm') == c.item_key('18mm plywood') == c.item_key('18-MM  Plywood.')
    assert c.item_key('18mm plywood') != c.item_key('8mm plywood')
    assert c.item_key('Cement') != c.item_key('White cement')


def test_boq_allowance_rule():
    last = {}.get
    room = {7: (100.0, 0)}.get                                       # BOQ item 7: 100 planned, nothing ordered yet
    assert c.owner_reasons([L(qty=108, boq_item_id=7)], True, last, room) == []          # exactly the allowance
    assert c.owner_reasons([L(qty=109, boq_item_id=7)], True, last, room) == [
        'quantity above the BOQ for Cement (100 planned, 108 with the 8% allowance)']
    already = {7: (100.0, 100)}.get                                  # 100 already ordered on earlier orders
    assert c.owner_reasons([L(qty=8, boq_item_id=7)], True, last, already) == []
    assert c.owner_reasons([L(qty=9, boq_item_id=7)], True, last, already) != []
    assert c.BOQ_ALLOWANCE_PERCENT == 8


def test_a_line_may_name_a_boq_item_by_number_only():
    c.validate_lines([L(boq_item_id=3)], 400000)
    for bad in (0, -1, '3', 1.5, True):
        with pytest.raises(ValueError, match='BOQ item'):
            c.validate_lines([L(boq_item_id=bad)], 400000)


# ------------------------------------------------------------------ through the app

def _boq(admin, pid, planned=100):
    r = write(admin, 'post', '/api/work-mgmt/boq', {'project_id': pid, 'item_code': 'PLY-18', 'description': '18mm plywood',
                                                      'unit': 'nos', 'planned_qty': planned})
    assert r.status_code == 200, r.text
    return r.json()['boq_item']['id']


def test_orders_against_a_boq_item_need_the_owner_once_they_pass_the_allowance(admin):
    pid, entity = project(admin), finance_setup(admin)
    sid = _supplier(admin, 'Fictional Plywood House')
    boq = _boq(admin, pid)
    mgr, _ = staff(admin, 'mgr.boq', 'manager')
    try:
        def po(n, qty, item='18mm plywood'):
            line = L(item, qty, 150000, boq_item_id=boq)
            return propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': sid, 'project_id': pid,
                                                 'po_number': n, 'amount_paise': qty * 150000, 'lines': [line]})

        def approve_as_manager(p):
            return write(mgr, 'post', f"/api/tickets/{p['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'fictional'})

        save(admin, po('FICT-BOQ-1', 60))                                            # new vendor: the owner approves it
        with SessionLocal() as db:
            assert db.scalar(select(PoLine.boq_item_id).where(PoLine.item == '18mm plywood')) == boq   # the link is kept
        assert approve_as_manager(po('FICT-BOQ-2', 48, 'Plywood 18 mm')).status_code == 200   # 108 of 100: inside 8%
        over = po('FICT-BOQ-3', 1)                                                   # 109 of 100: the owner decides
        assert approve_as_manager(over).status_code == 403                           # the owner decides
        with SessionLocal() as db:
            reasons = reasons_for(db, {'supplier_id': sid, 'lines': [L('18mm plywood', 1, 150000, boq_item_id=boq)]})
        assert reasons == ['quantity above the BOQ for 18mm plywood (100 planned, 108 with the 8% allowance)']
        save(admin, over)
    finally:
        mgr.close()


def test_the_rate_rule_sees_the_same_item_written_differently(admin):
    pid, entity = project(admin), finance_setup(admin)
    sid = _supplier(admin, 'Fictional Board Traders')
    mgr, _ = staff(admin, 'mgr.rate', 'manager')
    try:
        def po(n, item, rate):
            return propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': sid, 'project_id': pid, 'po_number': n,
                                                 'amount_paise': 10 * rate, 'lines': [L(item, 10, rate)]})

        save(admin, po('FICT-RATE-1', '18mm plywood', 150000))
        dearer = po('FICT-RATE-2', 'Plywood 18 mm', 160000)                          # before: no match, so no check
        r = write(mgr, 'post', f"/api/tickets/{dearer['ticket_id']}/approve-and-save", {'confirmed': [], 'note': 'fictional'})
        assert r.status_code == 403
        with SessionLocal() as db:
            assert reasons_for(db, {'supplier_id': sid, 'lines': [L('Plywood 18 mm', 10, 160000)]}) == [
                'rate above the last rate for Plywood 18 mm']
    finally:
        mgr.close()


def test_a_boq_item_from_another_project_is_refused(admin):
    pid, entity = project(admin), finance_setup(admin)
    sid = _supplier(admin, 'Fictional Other Supplier')
    other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Project B', 'budget': '100000'}).json()['id']
    boq = _boq(admin, other)
    r = write(admin, 'post', '/api/universal/proposals', {'kind': 'finance_po', 'evidence': 'fictional', 'data': {
        'entity_id': entity, 'supplier_id': sid, 'project_id': pid, 'po_number': 'FICT-X-1', 'amount_paise': 150000,
        'lines': [L('18mm plywood', 1, 150000, boq_item_id=boq)]}})
    assert r.status_code == 422 and 'BOQ item' in r.text


# ------------------------------------------------------------------ schema v84

def test_schema_v84_upgraded_matches_fresh_and_keeps_old_lines(tmp_path):
    """A database from before v84 (no boq_item_id) upgrades to the same columns as a fresh one, and old lines survive."""
    from sqlalchemy import create_engine, inspect, text

    from studioos.db import Base
    from studioos.migrations import LATEST_VERSION, apply_migrations

    assert LATEST_VERSION >= 84
    fresh, upgraded = create_engine(f'sqlite:///{tmp_path}/fresh.db'), create_engine(f'sqlite:///{tmp_path}/upgraded.db')
    try:
        Base.metadata.create_all(fresh)
        apply_migrations(fresh)
        Base.metadata.create_all(upgraded)
        with upgraded.begin() as conn:                      # the table as it was before v84, holding one old line
            conn.execute(text('DROP TABLE finance_po_lines'))
            conn.execute(text('CREATE TABLE finance_po_lines (id INTEGER PRIMARY KEY, po_id INTEGER NOT NULL REFERENCES '
                              'finance_purchase_orders(id), item VARCHAR(120) NOT NULL, qty INTEGER NOT NULL, '
                              'unit_rate_paise BIGINT NOT NULL, estimate_qty INTEGER)'))
            conn.execute(text("INSERT INTO finance_po_lines (id, po_id, item, qty, unit_rate_paise) VALUES (1, 1, 'Cement', 10, 40000)"))
            conn.execute(text('DELETE FROM schema_migrations WHERE version >= 84'))
        apply_migrations(upgraded)
        names = lambda e: {c['name'] for c in inspect(e).get_columns('finance_po_lines')}
        assert names(upgraded) == names(fresh) and 'boq_item_id' in names(upgraded)
        with upgraded.connect() as conn:
            assert conn.scalar(text('SELECT MAX(version) FROM schema_migrations')) == LATEST_VERSION
            assert conn.execute(text('SELECT item, qty, unit_rate_paise, boq_item_id FROM finance_po_lines')).all() == [
                ('Cement', 10, 40000, None)]                  # the old line is untouched; the new column is empty
    finally:
        fresh.dispose()
        upgraded.dispose()
