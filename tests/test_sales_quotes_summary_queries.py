"""The quote list and the sales summary read in a few queries, not several per quote or retainer, so the
Sales screen stays quick as records pile up. Fictional data only."""
from studioos.db import GLAccount, SessionLocal
from tests.conftest import write
from tests.test_bank_file_performance import measure_request
from tests.test_m2_bill_form import _setup_company_and_vendor
from tests.test_m3_invoices import _setup_sales_accounts


def _ok(admin, url, payload):
    r = write(admin, 'post', url, payload)
    assert r.status_code == 200, r.text
    assert write(admin, 'post', f'/api/tickets/{r.json()["ticket_id"]}/approve-and-save', {'confirmed': [], 'note': 'ok'}).status_code == 200


def _quote(admin, entity, sa, project, n):
    _ok(admin, '/api/sales/quotes', {
        'entity_id': entity, 'client_id': sa['client_id'], 'project_id': project, 'quote_number': f'FICT-QT-{n}',
        'quote_date': '2026-11-01', 'valid_until': '2026-12-01',
        'lines': [{'description': f'Fictional concept {n}', 'rate_paise': 10_000, 'quantity': 1, 'tax_rate_bps': 0},
                  {'description': 'Fictional site visit', 'rate_paise': 2_000, 'quantity': 2, 'tax_rate_bps': 0}]})


def test_quote_list_query_count_does_not_grow_per_quote(admin):
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity)
    _quote(admin, entity, sa, project, 1)
    quote_id = admin.get(f'/api/sales/quotes?entity_id={entity}').json()['quotes'][0]['id']
    _ok(admin, f'/api/sales/quotes/{quote_id}/accept', {'accepted_date': '2026-11-03'})
    with measure_request('one quote') as one:
        first = admin.get(f'/api/sales/quotes?entity_id={entity}')
    for n in range(2, 5):
        _quote(admin, entity, sa, project, n)
    with measure_request('four quotes') as four:
        listed = admin.get(f'/api/sales/quotes?entity_id={entity}')
    assert first.status_code == 200 and listed.status_code == 200
    assert len(four) == len(one), (len(one), len(four))
    quotes = {q['quote_number']: q for q in listed.json()['quotes']}
    assert set(quotes) == {f'FICT-QT-{n}' for n in range(1, 5)}
    assert quotes['FICT-QT-1']['accepted'] is True and quotes['FICT-QT-1']['accepted_date'] == '2026-11-03'
    assert quotes['FICT-QT-2']['accepted'] is False
    for n, q in ((int(k.rsplit('-', 1)[1]), v) for k, v in quotes.items()):
        assert [line['description'] for line in q['lines']] == [f'Fictional concept {n}', 'Fictional site visit']


def test_summary_retainer_balance_in_one_query(admin):
    entity, _, _, _, project = _setup_company_and_vendor(admin)
    sa = _setup_sales_accounts(entity)
    with SessionLocal() as db:
        adv = GLAccount(entity_id=entity, code='2210', name='Client Advances', kind='liability', active=True, posting_allowed=True)
        bank = db.query(GLAccount).filter_by(entity_id=entity, kind='bank').first()
        db.add(adv)
        db.commit()
        adv_id, bank_id = adv.id, bank.id

    def retainer(n):
        _ok(admin, '/api/sales/advances', {
            'entity_id': entity, 'client_id': sa['client_id'], 'project_id': project,
            'deposit_account_id': bank_id, 'advance_account_id': adv_id,
            'amount_paise': 10_000 * n, 'receipt_date': '2026-11-05', 'reference': f'FICT-RET-{n}'})

    retainer(1)
    with measure_request('one retainer') as one:
        first = admin.get(f'/api/sales/summary?entity_id={entity}')
    retainer(2)
    retainer(3)
    _ok(admin, '/api/sales/invoices', {
        'entity_id': entity, 'client_id': sa['client_id'], 'project_id': project,
        'invoice_number': 'FICT-SUM-1', 'invoice_date': '2026-11-10', 'due_date': '2026-12-10',
        'supply_type': 'intra', 'ar_account_id': sa['ar_id'], 'cgst_account_id': sa['cgst_id'], 'sgst_account_id': sa['sgst_id'],
        'lines': [{'income_account_id': sa['rev_id'], 'description': 'Fictional milestone',
                   'sac_hsn': '998391', 'quantity': 1, 'rate_paise': 100_000, 'tax_rate_bps': 0}]})
    inv_id = admin.get(f'/api/sales/invoices?entity_id={entity}').json()['invoices'][0]['id']
    advances = admin.get(f'/api/sales/clients/{sa["client_id"]}/statement').json()['advances']
    ret3 = next(a['id'] for a in advances if a['reference'] == 'FICT-RET-3')
    _ok(admin, '/api/sales/advances/allocate', {'advance_id': ret3, 'invoice_id': inv_id,
                                                'amount_paise': 12_000, 'allocation_date': '2026-11-11'})
    with measure_request('three retainers') as three:
        summary = admin.get(f'/api/sales/summary?entity_id={entity}')
    assert first.status_code == 200 and summary.status_code == 200
    assert first.json()['unallocated_advance_paise'] == 10_000
    # 10,000 + 20,000 + (30,000 less 12,000 applied) = 48,000 paise still to apply.
    assert summary.json()['unallocated_advance_paise'] == 48_000
    assert len(three) == len(one), (len(one), len(three))
