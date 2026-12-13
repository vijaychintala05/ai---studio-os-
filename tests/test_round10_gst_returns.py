"""Round 10: GST return summaries match the ledger. Credit notes lower the tax in GSTR-1, and tax accounts with
number codes (as in an imported chart) land in the right CGST, SGST or IGST column. Fictional data only."""
from studioos.db import GLAccount, SessionLocal

from .test_books_ageing_due_date import _invoice
from .test_client_statement_credit_notes import _credit_note
from .test_v098_universal_accounting import propose, save
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def test_gstr1_tax_totals_subtract_credit_notes(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    _invoice(admin, entity, cid, pid, 'GST-R1-INV', invoice_days_ago=0, due_in=30)
    _credit_note(admin, entity, cid, pid, 'GST-R1-CN', 100_000, 18_000, note_date=_today())
    totals = admin.get(f'/api/books/reports/gstr1?entity_id={entity}').json()['totals']
    assert totals['taxable_paise'] == 900_000
    assert (totals['cgst_paise'], totals['sgst_paise'], totals['igst_paise']) == (72_000, 90_000, 0)
    assert totals['total_tax_paise'] == 162_000
    g3b = admin.get(f'/api/books/reports/gstr3b?entity_id={entity}').json()['outward_tax']
    assert g3b['total_paise'] == totals['total_tax_paise']


def test_gstr3b_splits_tax_accounts_that_have_number_codes(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    with SessionLocal() as db:
        cgst = GLAccount(entity_id=entity, code='2201', name='Output CGST', kind='output_tax', active=True, posting_allowed=True)
        sgst = GLAccount(entity_id=entity, code='2202', name='Output SGST', kind='output_tax', active=True, posting_allowed=True)
        db.add_all([cgst, sgst])
        db.commit()
        cgst_id, sgst_id = cgst.id, sgst.id
    save(admin, propose(admin, 'sales_invoice', {
        'entity_id': entity, 'client_id': cid, 'project_id': pid,
        'invoice_number': 'GST-NUM-1', 'invoice_date': _today(), 'due_date': _today(),
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
        'cgst_account_id': cgst_id, 'sgst_account_id': sgst_id,
        'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
        'lines': [{'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional design fee',
                   'quantity': 1, 'rate_paise': 1_000_000, 'tax_rate_bps': 1800}],
    }))
    out = admin.get(f'/api/books/reports/gstr3b?entity_id={entity}').json()['outward_tax']
    assert (out['cgst_paise'], out['sgst_paise'], out['igst_paise']) == (90_000, 90_000, 0)


def _today():
    from studioos.chart_of_accounts import local_today
    return local_today().isoformat()
