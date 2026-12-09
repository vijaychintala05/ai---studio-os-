"""Four read-only chat lookups about purchasing and the BOQ. They use the same numbers as the screens (po_billed_paise),
see only the projects the person may see, and are for the roles that may see purchase rates. Fictional data only."""
from types import SimpleNamespace

from sqlalchemy import select

from studioos.chat_actions import ACTIONS, actions_for, run_ai_action
from studioos.db import SessionLocal, User
from tests.conftest import approved_form, write
from tests.test_po_boq_link import _boq
from tests.test_po_owner_approval import L, _supplier
from tests.test_v018_time_app import staff
from tests.test_v098_universal_accounting import finance_setup, project, propose, save


def _ask(user_id, fields):
    with SessionLocal() as db:
        return run_ai_action(db, db.get(User, user_id), 'purchase_and_boq_read', fields, 1)


def _admin_id(admin):
    return admin.get('/api/auth/me').json()['user']['id']


def _po(admin, entity, sid, pid, number, lines):
    total = sum(x['qty'] * x['unit_rate_paise'] for x in lines)
    return save(admin, propose(admin, 'finance_po', {'entity_id': entity, 'supplier_id': sid, 'project_id': pid,
                                                      'po_number': number, 'amount_paise': total, 'lines': lines}))


def _world(admin):
    pid, entity = project(admin), finance_setup(admin)
    sid = _supplier(admin, 'Fictional Veneer House')
    boq = _boq(admin, pid, planned=100)
    _po(admin, entity, sid, pid, 'FICT-R-1', [L('18mm plywood', 40, 150000, boq_item_id=boq)])
    _po(admin, entity, sid, pid, 'FICT-R-2', [L('Plywood 18 mm', 20, 155000, boq_item_id=boq)])
    _po(admin, entity, sid, pid, 'FICT-R-3', [L('18mm plywood', 10, 160000, boq_item_id=boq)])
    _po(admin, entity, sid, pid, 'FICT-R-4', [L('Plywood 18 mm', 5, 170000, boq_item_id=boq)])
    return pid, entity, sid, boq


def test_the_action_is_listed_only_for_the_roles_that_see_purchase_rates(admin):
    action = next(a for a in ACTIONS if a['key'] == 'purchase_and_boq_read')
    assert action['kind'] == 'read' and set(action['roles']) == {'admin', 'manager', 'accounts'}
    assert any(a['key'] == 'purchase_and_boq_read' for a in actions_for(SimpleNamespace(role='accounts')))
    assert not any(a['key'] == 'purchase_and_boq_read' for a in actions_for(SimpleNamespace(role='site_engineer')))


def test_boq_balance_counts_orders_against_the_quantity_and_the_allowance(admin):
    pid, *_ = _world(admin)
    text = _ask(_admin_id(admin), {'report': 'boq_balance', 'project': 'Fictional Project A'})['text']
    assert 'PLY-18' in text and '75 ordered of 100' in text and '25 left' in text and '8% allowance' in text


def test_last_rates_lists_the_latest_three_for_the_same_item_however_it_is_written(admin):
    _world(admin)
    text = _ask(_admin_id(admin), {'report': 'last_rates', 'item': '18mm plywood'})['text']
    assert text.count('FICT-R-') == 3 and 'FICT-R-1' not in text           # the three latest: R-4, R-3, R-2
    assert '₹1,700' in text and '₹1,600' in text and '₹1,550' in text and 'Fictional Veneer House' in text
    assert 'FICT-R-4' in _ask(_admin_id(admin), {'report': 'last_rates', 'item': 'plywood'})['text']   # a part of the name works


def test_open_orders_and_supplier_exposure_use_the_billed_so_far_of_the_screens(admin):
    pid, _, sid, _ = _world(admin)
    text = _ask(_admin_id(admin), {'report': 'open_orders'})['text']
    assert 'Fictional Project A' in text and 'FICT-R-1' in text and '4 orders' in text
    text = _ask(_admin_id(admin), {'report': 'supplier_exposure', 'supplier': 'Fictional Veneer House'})['text']
    assert 'Fictional Veneer House' in text and 'Fictional Project A' in text and 'FICT-R-4' in text


def test_missing_or_unknown_inputs_are_asked_for_never_guessed(admin):
    _world(admin)
    uid = _admin_id(admin)
    assert 'Which project' in _ask(uid, {'report': 'boq_balance'})['text']
    assert 'Which item' in _ask(uid, {'report': 'last_rates'})['text']
    assert 'Which supplier' in _ask(uid, {'report': 'supplier_exposure'})['text']
    assert 'could not find' in _ask(uid, {'report': 'boq_balance', 'project': 'No Such Project'})['text']
    assert 'could not find' in _ask(uid, {'report': 'supplier_exposure', 'supplier': 'No Such Supplier'})['text']
    assert 'Which report' in _ask(uid, {})['text'] or 'open orders' in _ask(uid, {})['text'].lower()


def test_a_person_sees_only_the_projects_they_may_see(admin):
    _, entity, _, _ = _world(admin)
    other = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional Hidden Project', 'budget': '100000'}).json()['id']
    sid = _supplier(admin, 'Fictional Hidden Supplier')
    _po(admin, entity, sid, other, 'FICT-HIDDEN-1', [L('Teak veneer', 5, 90000)])
    mgr, mgr_id = staff(admin, 'mgr.reads', 'manager')
    try:
        with SessionLocal() as db:
            user = db.get(User, mgr_id)
            from studioos.purchase_reads import open_orders
            everything = open_orders(db, user, None, None)
        assert 'FICT-HIDDEN-1' in everything['text']                     # a manager sees all projects (role matrix)
        accounts, acc_id = staff(admin, 'acc.reads', 'accounts')
        accounts.close()
        # a restricted reader (site engineer, assigned to nothing) is refused by role, and an empty scope shows nothing
        site, site_id = staff(admin, 'site.reads', 'site_engineer')
        site.close()
        refused = _ask(site_id, {'report': 'open_orders'})
        assert 'role does not include' in refused['text'] and 'FICT' not in refused['text']
        with SessionLocal() as db:
            nothing = open_orders(db, db.get(User, site_id), None, None)
        assert 'FICT' not in nothing['text']                              # even called directly, an empty scope shows nothing
    finally:
        mgr.close()
