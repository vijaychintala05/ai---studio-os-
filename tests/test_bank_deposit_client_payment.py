"""A bank deposit can be recorded as a client payment straight from the bank feed (fictional data only).

Before this, the bank feed offered "+ Record expense" for money going out but nothing for money coming in, so a client
payment seen on the statement had to be typed again on the Receipts screen, date, amount, reference and bank by hand."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from .test_bank_feed_ui import SETUP, needs_node, run
from .test_m2_bank_feed import _setup_company_and_vendor


def test_books_home_says_which_ledger_account_each_bank_posts_to(admin):
    _setup_company_and_vendor(admin)
    bank = admin.get('/api/books/home').json()['companies'][0]['banks'][0]
    assert isinstance(bank['gl_account_id'], int)
    options = admin.get('/api/sales/options').json()
    deposit_ids = {a['id'] for c in options['companies'] for a in c['deposit_accounts']}
    assert bank['gl_account_id'] in deposit_ids


@needs_node
def test_money_in_lines_offer_record_client_payment_and_fill_it_in():
    out = run(SETUP.replace("masked: 'xx01'", "masked: 'xx01', gl_account_id: 701") + r"""
const sent = [];
globalThis.salesStartReceiptFromBank = p => sent.push(p);
(async () => {
  await bfInit();
  const page = bfView();
  const button = {dataset: {bf: 'record-receipt', line: '12'}};
  listeners.click({target: {closest: sel => (sel === '[data-bf]' ? button : null)}});
  console.log(JSON.stringify({page, sent}));
})();
""")
    got = json.loads(out)
    assert 'data-bf="record-receipt" data-line="12"' in got['page']        # money in
    assert 'data-bf="record-receipt" data-line="11"' not in got['page']    # money out keeps + Record expense
    assert got['sent'] == [{'companyId': 2, 'depositAccountId': 701, 'date': '2026-11-04', 'amount': '900.00',
                            'reference': 'FICTIONAL-UTR-002'}]


@needs_node
def test_the_receipts_form_takes_the_deposit_details():
    subprocess.run(['node', '--test', Path(__file__).with_name('check_bank_deposit_client_payment.cjs')], check=True)
