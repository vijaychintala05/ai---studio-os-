"""Bank reconciliation statement: a date to reconcile to, the items behind each total, and a clear refusal of a badly
written date (fictional banks and amounts only).

Before: the Reconciliation statement tab always showed today and only the totals, so the person could not reconcile to
a statement's closing date or see which entries made the difference. A badly written date (like 2026-4-1) was compared
as text and quietly gave a wrong statement.
"""
import json

from tests.test_bank_feed_ui import SETUP, needs_node, run

BRS = r"""
replies['/api/books/banks/51/brs'] = {as_of: null, reconciled: false, difference_paise: 100000,
  book_balance_paise: 500000, statement_balance_paise: 400000, uncleared_deposits_paise: 100000, uncleared_payments_paise: 0,
  unrecorded_bank_credits_paise: 0, unrecorded_bank_debits_paise: 0, adjusted_book_balance_paise: 500000, adjusted_bank_balance_paise: 500000,
  uncleared_deposits: [{journal_id: 41, date: '2026-11-29', source_event: 'CLIENT_RECEIPT_POSTED', amount_paise: 100000}],
  uncleared_payments: [], unrecorded_bank_credits: [],
  unrecorded_bank_debits: [{statement_line_id: 7, date: '2026-11-30', reference: 'FICTIONAL-BANK-CHARGE', amount_paise: 1180}]};
replies['/api/books/banks/51/brs?as_of=2026-11-30'] = Object.assign({}, replies['/api/books/banks/51/brs'], {as_of: '2026-11-30'});
"""


@needs_node
def test_reconciliation_tab_lists_the_items_and_reconciles_to_a_chosen_date():
    out = run(SETUP + BRS + r"""
(async () => {
  await bfInit();
  state.bf.tab = 'brs';
  await bfLoadTab();
  const first = bfView();
  await listeners.change({target: {id: 'bfBrsAsOf', value: '2026-11-30', dataset: {}}});
  for (let i = 0; i < 5; i++) await Promise.resolve();
  console.log(JSON.stringify({first, urls: calls.map(c => c[0]), second: bfView()}));
})();
""")
    got = json.loads(out)
    page = got['first']
    assert 'id="bfBrsAsOf"' in page and 'type="date"' in page
    assert 'Book entry <span class="muted">#41</span>' in page and '2026-11-29' in page          # the deposit not yet on the statement
    assert 'FICTIONAL-BANK-CHARGE' in page and '2026-11-30' in page    # the bank charge not yet in the books
    assert '/api/books/banks/51/brs?as_of=2026-11-30' in got['urls']
    assert 'value="2026-11-30"' in got['second']


def test_a_badly_written_reconciliation_date_is_refused(admin):
    for bad in ('2026-4-1', 'yesterday', '2026-02-30'):
        r = admin.get(f'/api/books/banks/999999/brs?as_of={bad}')
        assert r.status_code == 422, (bad, r.status_code, r.text)
        assert 'YYYY-MM-DD' in r.json()['detail']
    assert admin.get('/api/books/banks/999999/brs?as_of=2026-11-30').status_code == 404
