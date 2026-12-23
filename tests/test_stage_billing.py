"""One quote billed in stages (advance, design, handover): each invoice takes part of the quote's value before GST, and
the parts can never add up to more than the quote. Fictional data only."""
from studioos.db import SessionLocal, SalesQuote
from tests.conftest import write
from tests.gk_harness import needs_node, run
from tests.test_quote_invoiced_once import _accepted_quote, _approve


def _post(admin, data, rate):
    data['lines'][0]['rate_paise'] = rate
    r = write(admin, 'post', '/api/sales/invoices', data)
    if r.status_code != 200:
        return r
    return _approve(admin, r.json()['ticket_id'])


def _quote(admin, entity_id):
    [row] = admin.get(f'/api/sales/quotes?entity_id={entity_id}').json()['quotes']
    return row


def test_a_quote_is_billed_in_stages_but_never_beyond_its_value(admin):
    entity_id, invoice = _accepted_quote(admin)                      # quote of 50,000 paise before GST
    assert _post(admin, invoice('FICT-STAGE-1'), 15_000).status_code == 200
    row = _quote(admin, entity_id)
    assert (row['billed_paise'], row['left_paise']) == (15_000, 35_000)
    over = _post(admin, invoice('FICT-STAGE-X'), 35_001)
    assert over.status_code == 422 and 'left to bill' in over.text
    assert _post(admin, invoice('FICT-STAGE-2'), 35_000).status_code == 200
    row = _quote(admin, entity_id)
    assert (row['billed_paise'], row['left_paise']) == (50_000, 0)
    assert [i['invoice_number'] for i in row['invoices']] == ['FICT-STAGE-1', 'FICT-STAGE-2']
    full = _post(admin, invoice('FICT-STAGE-3'), 1)
    assert full.status_code == 422 and 'already turned into invoice' in full.text


@needs_node
def test_stage_lines_take_a_share_and_the_last_stage_takes_exactly_the_rest():
    out = run(['sales.js'], r"""
      const quote = {subtotal_paise: 100001, billed_paise: 0, left_paise: 100001, lines: [
        {description: 'Design', quantity: 1, rate_paise: 33334, tax_rate_bps: 1800},
        {description: 'Site work', quantity: 2, rate_paise: 33333, tax_rate_bps: 1800, discount_bps: 500, list_rate_paise: 35087}]};
      const first = salesStageLines(quote, 30);
      const later = salesStageLines({...quote, billed_paise: 30001, left_paise: 70000}, 'rest');
      const whole = salesStageLines(quote, 'rest');
      console.log(JSON.stringify([first, later.reduce((s, l) => s + l.quantity * l.rate_paise, 0), whole === quote.lines]));
    """)
    first, later_sum, whole_is_original = out
    assert [(l['quantity'], l['rate_paise']) for l in first] == [(1, 10000), (1, 20000)]
    assert first[0]['description'] == 'Design (30% stage)' and 'discount_bps' not in first[1]
    assert later_sum == 70000 and whole_is_original is True
