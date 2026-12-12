"""Sales dates must be real days written as YYYY-MM-DD (fictional data only).

Python's date.fromisoformat also takes ISO week dates, so an invoice dated 2026-W48-1 was accepted and stored as
typed, which broke every date comparison. A day that does not exist was refused in Python's words."""
from tests.test_books_date_order import _propose, _receipt, sales  # noqa: F401

MESSAGE = 'must be a real day written as YYYY-MM-DD, like 2026-11-30.'


def _invoice(s, number, day):
    return {'entity_id': s['entity_id'], 'client_id': s['client_id'], 'project_id': s['project_id'],
            'invoice_number': number, 'invoice_date': day, 'due_date': '2026-12-31',
            'supply_type': 'intra', 'ar_account_id': s['ar_id'], 'cgst_account_id': s['cgst_id'], 'sgst_account_id': s['sgst_id'],
            'lines': [{'income_account_id': s['rev_id'], 'description': 'Design milestone',
                       'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 1800}]}


def test_a_week_date_or_a_day_that_does_not_exist_is_refused_in_plain_words(admin, sales):
    for bad in ('2026-W48-1', '2026-11-31', '2026/11/30'):
        r = _propose(admin, 'sales_invoice', _invoice(sales, 'INV-DAY-1', bad))
        assert r.status_code == 422, r.text
        assert r.json()['detail'] == f'Invoice date {MESSAGE}'
        r = _propose(admin, 'sales_receipt', _receipt(sales, bad, 'fict-day-' + bad))
        assert r.status_code == 422, r.text
        assert r.json()['detail'] == f'Receipt date {MESSAGE}'
    note = {'entity_id': sales['entity_id'], 'client_id': sales['client_id'], 'project_id': sales['project_id'],
            'note_number': 'CN-DAY-1', 'note_date': '2026-W48-2', 'ar_account_id': sales['ar_id'],
            'income_account_id': sales['rev_id'], 'tax_account_id': sales['cgst_id'],
            'taxable_paise': 10_000, 'tax_paise': 1_800, 'reason': 'Fictional goodwill credit'}
    r = _propose(admin, 'sales_credit_note', note)
    assert r.status_code == 422 and r.json()['detail'] == f'Note date {MESSAGE}', r.text


def test_a_real_day_is_still_taken(admin, sales):
    assert _propose(admin, 'sales_invoice', _invoice(sales, 'INV-DAY-2', '2026-11-30')).status_code == 200


def test_tax_rule_and_party_tax_dates_refuse_week_dates_and_compact_days():
    import pytest
    from studioos.taxdata_core import check_rule
    for bad in ('2026-W14-3', '20260401'):
        with pytest.raises(ValueError, match='Effective-from must be a date like 2026-04-01'):
            check_rule('rate', 'gst_rate', '', {'rate_bps': 1800}, bad)


def test_a_recurring_template_needs_a_real_first_draft_day(admin):
    from studioos.db import SessionLocal
    from studioos.recurring_budgets import validate
    from tests.test_zoho_bookkeeping import _setup_with_chart
    entity, _, _ = _setup_with_chart(admin)
    import pytest
    with SessionLocal() as db:
        with pytest.raises(ValueError, match=f'Next run date {MESSAGE}'):
            validate(db, 'finance_recurring_entry', {'entity_id': entity, 'entry_kind': 'manual_journal',
                                                     'title': 'Fictional rent', 'next_run_date': '2026-W50-1',
                                                     'payload_json': {'note': 'x'}})
