"""Books amount boxes read what people type, and never turn a typo into zero.

A supplier bill's TDS box or a line amount typed as "₹1,250" or "1250.505" used to be read
as 0 without a word, so the bill went for approval with no TDS taken off.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'studioos' / 'static' / 'books.js'


def _function(source, name):
    start = source.index(f'function {name}(')
    depth, i = 0, source.index('{', start)
    while True:
        ch = source[i]
        depth += ch == '{'
        depth -= ch == '}'
        i += 1
        if depth == 0:
            return source[start:i]


@pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')
def test_amounts_read_rupee_signs_and_reject_typos():
    src = SCRIPT.read_text(encoding='utf-8')
    code = _function(src, 'bkCleanAmount') + '\n' + _function(src, 'bkParsePaise') + '\n' + _function(src, 'bkAmountOk') + """
const cases = ['1250', '1,250.50', '₹1,250', 'Rs. 500', ' 12.5 ', '', '0.00', '1250.505', 'abc', '12..5'];
console.log(JSON.stringify(cases.map(c => [bkParsePaise(c), bkAmountOk(c)])));
"""
    out = subprocess.run(['node', '-'], input=code, text=True, capture_output=True, timeout=15)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        [125000, True], [125050, True], [125000, True], [50000, True], [1250, True],
        [0, True], [0, True], [0, False], [0, False], [0, False],
    ]


def test_bill_form_stops_on_an_amount_it_cannot_read():
    src = SCRIPT.read_text(encoding='utf-8')
    submit = src[src.index("const form = e.target.closest('#bkBillForm');"):]
    submit = submit[:submit.index("await api('/api/books/bills'")]
    boxes = re.search(r"amountBoxes = Array\.from\(form\.querySelectorAll\('([^']+)'\)\)", submit)
    assert boxes, 'the bill form does not check the amounts before sending'
    assert '[name="line_amount"]' in boxes[1] and '[name="tds_amount"]' in boxes[1]
    assert 'amountBoxes.some(box => !bkAmountOk(box.value))' in submit
