"""Plan 18.1: GST treatment from the supplier profile, and reverse charge on a supplier bill. Fictional data."""
from sqlalchemy import select, func
from studioos.db import GLAccount, GLLine, GLJournal, Party, SessionLocal
from studioos.gst_treatment import supplier_treatment
from studioos.period_models import PartyTaxProfile
from tests.conftest import write
from tests.test_zoho_bookkeeping import _setup_with_chart


def _vendor(name, gstin='', treatment='unregistered'):
    with SessionLocal() as db:
        p = Party(kind='vendor', name=name, gstin=gstin, gst_treatment=treatment)
        db.add(p); db.commit()
        return p.id


def _bill(admin, entity, vendor, acct, **extra):
    base = {'entity_id': entity, 'supplier_id': vendor, 'invoice_number': extra.pop('inv', 'FICT-RCM-1'), 'bill_date': '2026-11-10', 'due_date': '2026-12-10',
            'payment_terms_days': 30, 'amount_paise': 100_000, 'lines': [{'account_id': acct, 'description': 'Fictional freight', 'amount_paise': 100_000}]}
    return write(admin, 'post', '/api/books/bills', {**base, **extra})


def test_treatment_follows_the_newest_profile_by_date():
    vid = _vendor('Fictional Carrier')
    with SessionLocal() as db:
        assert supplier_treatment(db, vid, '2026-11-10')['registration'] == 'unregistered'
        db.add_all([PartyTaxProfile(party_id=vid, registration_type='composition', effective_from='2026-05-01', created_by='t'),
                    PartyTaxProfile(party_id=vid, registration_type='regular', effective_from='2026-09-01', created_by='t')])
        db.commit()
        assert supplier_treatment(db, vid, '2026-06-01')['registration'] == 'composition'
        t = supplier_treatment(db, vid, '2026-11-10')
        assert t['registration'] == 'regular' and t['can_charge_gst'] and not t['reverse_charge_possible']
        assert supplier_treatment(db, vid, '2026-01-01')['registration'] == 'unregistered'


def test_reverse_charge_posts_matching_input_and_output_tax(admin):
    entity, _p, _v = _setup_with_chart(admin)
    acct = [a for a in admin.get('/api/books/bill-options').json()['accounts'] if a['entity_id'] == entity][0]['id']
    vid = _vendor('Fictional Carrier')
    t = admin.get(f'/api/books/suppliers/{vid}/gst-treatment?date=2026-11-10').json()
    assert t['reverse_charge_possible'] and not t['can_charge_gst'] and t['reverse_charge_kinds']
    assert _bill(admin, entity, vid, acct, rcm_kind='nonsense').status_code == 422
    r = _bill(admin, entity, vid, acct, rcm_kind='gta_unregistered', supply_type='inter')
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f"/api/tickets/{r.json()['ticket_id']}/approve-and-save", {}).status_code == 200
    with SessionLocal() as db:
        codes = {c: a for c, a in db.execute(select(GLAccount.code, GLAccount.id).where(GLAccount.entity_id == entity))}
        def net(code, side):
            return db.scalar(select(func.coalesce(func.sum(GLLine.amount_paise), 0)).where(GLLine.account_id == codes[code], GLLine.side == side))
        assert net('INPUT_IGST', 'debit') == 5_000 and net('OUTPUT_IGST', 'credit') == 5_000   # 5% of 1,000.00
    g = admin.get(f'/api/books/reports/gstr3b?entity_id={entity}&date_from=2026-11-01&date_to=2026-11-30').json()
    assert g['has_activity']
    # a plain bill with no reverse charge posts no GST lines
    assert _bill(admin, entity, vid, acct, inv='FICT-RCM-2').status_code == 200


def test_reverse_charge_and_composition_refuse_wrong_input(admin):
    entity, _p, _v = _setup_with_chart(admin)
    acct = [a for a in admin.get('/api/books/bill-options').json()['accounts'] if a['entity_id'] == entity][0]['id']
    vid = _vendor('Fictional Carrier B')
    taxed = {'amount_paise': 118_000, 'lines': [{'account_id': acct, 'description': 'x', 'amount_paise': 100_000, 'tax_rate_bps': 1800}]}
    r = _bill(admin, entity, vid, acct, rcm_kind='gta_unregistered', **taxed)
    assert r.status_code == 422 and 'reverse charge' in r.text.lower()
    comp = _vendor('Fictional Composition Dealer', gstin='29ABCDE1234F1ZW', treatment='composition')
    r = _bill(admin, entity, comp, acct, inv='FICT-C-1', **taxed)
    assert r.status_code == 422 and 'composition' in r.text.lower(), r.text
