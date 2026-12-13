"""The suggested next invoice, quote or credit note number skips numbers already on drafts waiting for approval
(fictional data only). Before, two invoices drafted one after the other both got the same suggested number, and
the second failed at approval with "Duplicate invoice number"."""
from __future__ import annotations

from .test_books_ageing_due_date import _day
from .test_v098_universal_accounting import propose
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def test_next_invoice_number_skips_a_pending_draft(admin):
    entity, pid, _ = _setup_with_chart(admin)
    cid = _client(admin)
    url = f'/api/sales/summary?entity_id={entity}&include_details=true'
    first = admin.get(url).json()['next_numbers']['invoice']
    propose(admin, 'sales_invoice', {
        'entity_id': entity, 'client_id': cid, 'project_id': pid,
        'invoice_number': first, 'invoice_date': _day(0), 'due_date': _day(30),
        'place_of_supply': 'Karnataka (29)', 'supply_type': 'intra',
        'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
        'cgst_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
        'sgst_account_id': _acc_by_code(entity, 'OUTPUT_SGST').id,
        'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
        'lines': [{'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional design fee',
                   'quantity': 1, 'rate_paise': 1_000_000, 'tax_rate_bps': 1800}],
    })
    second = admin.get(url).json()['next_numbers']['invoice']
    assert second != first and second.rsplit('/', 1)[0] == first.rsplit('/', 1)[0], (first, second)
