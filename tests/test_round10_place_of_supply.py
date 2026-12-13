"""An invoice's place of supply and its GST type agree, like Zoho Books (fictional data only).

Zoho works out CGST+SGST or IGST from the place of supply. StudioOS takes both from the draft, so a chat or API
draft could say "Maharashtra (27)" for a Karnataka company and still charge CGST+SGST, and a draft with no place
was always stamped "Karnataka (29)" whatever the company's own state."""
from __future__ import annotations

from datetime import timedelta

from studioos.chart_of_accounts import local_today

from .conftest import write
from .test_zoho_bookkeeping import _acc_by_code, _client, _setup_with_chart


def _draft(entity, cid, pid, number, **over):
    day = local_today().isoformat()
    data = {
        'entity_id': entity, 'client_id': cid, 'project_id': pid,
        'invoice_number': number, 'invoice_date': day, 'due_date': (local_today() + timedelta(days=15)).isoformat(),
        'supply_type': 'intra',
        'ar_account_id': _acc_by_code(entity, 'TDS_RECEIVABLE').id,
        'cgst_account_id': _acc_by_code(entity, 'OUTPUT_CGST').id,
        'sgst_account_id': _acc_by_code(entity, 'OUTPUT_SGST').id,
        'igst_account_id': _acc_by_code(entity, 'OUTPUT_IGST').id,
        'rounding_account_id': _acc_by_code(entity, 'MISC_EXPENSES').id,
        'lines': [{'income_account_id': _acc_by_code(entity, 'TURNKEY_REVENUE').id, 'description': 'Fictional design fee',
                   'quantity': 1, 'rate_paise': 1_000_000, 'tax_rate_bps': 1800}],
    }
    data.update(over)
    return data


def _propose(admin, data):
    return write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_invoice', 'data': data,
                                                              'evidence': 'Fictional place of supply check'})


def test_place_of_supply_must_match_the_gst_type(admin):
    entity, pid, _vid = _setup_with_chart(admin)
    cid = _client(admin)
    wrong_intra = _propose(admin, _draft(entity, cid, pid, 'POS-1', place_of_supply='Maharashtra (27)'))
    assert wrong_intra.status_code == 422 and 'another state' in wrong_intra.text, wrong_intra.text
    wrong_inter = _propose(admin, _draft(entity, cid, pid, 'POS-2', place_of_supply='Karnataka (29)', supply_type='inter'))
    assert wrong_inter.status_code == 422 and 'own state' in wrong_inter.text, wrong_inter.text
    right_inter = _propose(admin, _draft(entity, cid, pid, 'POS-3', place_of_supply='Maharashtra (27)', supply_type='inter'))
    assert right_inter.status_code == 200, right_inter.text


def test_missing_place_of_supply_uses_the_company_state(admin):
    entity, pid, _vid = _setup_with_chart(admin)
    cid = _client(admin)
    r = _propose(admin, _draft(entity, cid, pid, 'POS-4'))
    assert r.status_code == 200, r.text
    no_place_inter = _propose(admin, _draft(entity, cid, pid, 'POS-5', supply_type='inter'))
    assert no_place_inter.status_code == 422 and 'place of supply' in no_place_inter.text, no_place_inter.text
