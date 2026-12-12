"""The Credit notes tab offers Reverse on each posted credit note. A credit note with no invoice had no other way back.
Fictional data only."""
import subprocess
from pathlib import Path

from tests.conftest import write


def test_credit_notes_tab_offers_reverse():
    subprocess.run(['node', '--test', Path(__file__).with_name('check_credit_note_reverse.cjs')], check=True)


def test_reverse_goes_through_the_universal_proposal_route():
    js = Path('studioos/static/sales.js').read_text()
    start = js.index('async function salesReverseCreditNote')
    body = js[start:js.index('\n}\n', start)]
    assert "'/api/universal/proposals'" in body and "kind: 'sales_reverse_credit_note'" in body
    assert 'credit_note_id: Number(button.dataset.salesReverseCredit)' in body


def test_unknown_credit_note_reversal_is_refused(admin):
    res = write(admin, 'post', '/api/universal/proposals', {'kind': 'sales_reverse_credit_note', 'evidence': 'Fictional',
                                                              'data': {'credit_note_id': 999_999, 'reason': 'Fictional mistake'}})
    assert res.status_code == 422 and 'Posted credit note not found' in res.text
