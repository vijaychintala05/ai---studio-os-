"""Round 12: each petty cash account's top-up box gets its own id (fictional data only).

/api/petty-cash/mine returns each account as {'id', ...}, but the page built the box id from account.account_id,
which does not exist. Every box came out as "petty-top-up-NaN-amount", so with petty cash in two companies the
second label pointed at the first box and its rupee echo showed under the wrong one.
"""
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'app.js'


def test_top_up_box_id_uses_a_field_the_api_returns():
    src = APP.read_text()
    block = src[src.index('data-petty-cash-load]'):src.index("'/api/petty-cash/proposals'")]
    used = set(re.findall(r'account\.(\w+)', block))
    # The fields my_accounts() returns for each account.
    assert used <= {'id', 'name', 'company_name', 'balance_paise', 'missing_receipt_count'}, used
    assert 'account_id' not in used
    assert 'moneyAmountField(`petty-top-up-${Number(account.id)}`' in block

