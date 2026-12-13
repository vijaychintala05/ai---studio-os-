"""Purchase-order bills and direct bills are numbered separately, so the same id can name two different bills.
The contact page must not open a direct bill's PDF or details for a purchase-order bill. Fictional data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_v098_universal_accounting import finance_setup, project, propose, save, vendor

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def test_contact_page_says_which_bills_are_direct(admin):
    project_id, supplier_id, entity_id = project(admin), vendor(admin), finance_setup(admin)
    po = save(admin, propose(admin, 'finance_po', {'entity_id': entity_id, 'supplier_id': supplier_id, 'project_id': project_id,
                                                   'po_number': 'FICT-PO-77', 'amount_paise': 900_000}))
    save(admin, propose(admin, 'finance_bill', {'po_id': po['id'], 'invoice_number': 'FICT-PO-BILL-77', 'amount_paise': 900_000}))
    [bill] = admin.get(f'/api/books/parties/{supplier_id}').json()['bills']
    assert bill['invoice_number'] == 'FICT-PO-BILL-77' and bill['direct_bill'] is False


def _js(name):
    source = (ROOT / 'studioos/static/books.js').read_text()
    start = source.index(f'function {name}(')
    return source[start:source.index('\n}\n', start) + 3]


@needs_node
def test_only_direct_bills_get_details_and_pdf_buttons():
    script = ("const esc = s => String(s ?? ''); const bkRs = n => 'Rs ' + n; const bkDueText = () => ''; "
              "const approvalFiles = () => '';\n") + _js('bkPartyBillRow') + r"""
const po = bkPartyBillRow({id: 1, direct_bill: false, invoice_number: 'FICT-PO-BILL', amount_paise: 100, paid_paise: 0, owed_paise: 100});
const direct = bkPartyBillRow({id: 1, direct_bill: true, invoice_number: 'FICT-DIRECT', amount_paise: 100, paid_paise: 0, owed_paise: 100});
process.stdout.write(JSON.stringify({po, direct}));
"""
    out = json.loads(subprocess.run(['node', '-'], input=script, text=True, capture_output=True, check=True).stdout)
    assert '/api/books/bills/1/pdf' not in out['po'] and 'data-dp-open' not in out['po']
    assert 'From a purchase order' in out['po']
    assert '/api/books/bills/1/pdf' in out['direct'] and 'data-dp-kind="bill"' in out['direct']
