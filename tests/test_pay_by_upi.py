"""An unpaid invoice prints how to pay it: a UPI QR code for the amount due, the UPI ID and a pay link.
Both come from the studio's own saved details; nothing is printed until they are filled in. Fictional data only."""
import shutil
import subprocess

import pytest

from studioos.db import SessionLocal
from studioos.pdf_branding import draft_brand, save_brand
from studioos.upi import upi_link
from tests.conftest import write
from tests.test_quote_invoiced_once import _accepted_quote, _approve


def test_the_upi_link_carries_the_amount_and_invoice():
    assert upi_link('studio@okfictional', 'Fictional Studio', 1_250_050, 'INV-7') == (
        'upi://pay?pa=studio@okfictional&pn=Fictional%20Studio&am=12500.50&cu=INR&tn=Invoice%20INV-7')


def test_wrong_upi_details_are_refused(admin):
    with SessionLocal() as db:
        for bad in ({'upi_id': 'not a upi id'}, {'pay_link': 'http://pay.example.com'}, {'pay_link': 'javascript:alert(1)'}):
            with pytest.raises(ValueError):
                draft_brand(db, bad)


@pytest.mark.skipif(not shutil.which('pdftotext'), reason='pdftotext not installed')
@pytest.mark.parametrize('design', ['a', 'b'])
def test_unpaid_invoice_pdf_prints_how_to_pay(admin, design, tmp_path):
    entity_id, invoice = _accepted_quote(admin)
    r = write(admin, 'post', '/api/sales/invoices', invoice('FICT-PAY-1'))
    assert _approve(admin, r.json()['ticket_id']).status_code == 200
    [row] = admin.get(f'/api/sales/invoices?entity_id={entity_id}').json()['invoices']

    def text():
        path = tmp_path / 'inv.pdf'
        path.write_bytes(admin.get(f'/api/sales/invoices/{row["id"]}/pdf').content)
        return subprocess.run(['pdftotext', str(path), '-'], capture_output=True, text=True, check=True).stdout

    assert 'Pay by UPI' not in text()
    with SessionLocal() as db:
        save_brand(db, {'upi_id': 'studio@okfictional', 'pay_link': 'https://pay.example.com/studio', 'designs': {'sales_invoice': design}})
        db.commit()
    printed = text()
    assert 'Pay by UPI: studio@okfictional' in printed and 'https://pay.example.com/studio' in printed
