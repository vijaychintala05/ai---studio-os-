"""Round 10: bank statement files as Indian banks export them read without manual fixes. Fictional rows only."""
import pytest

from studioos.bank_feed import _suggest_columns, parse_bank_csv


@pytest.mark.parametrize('raw', ['15.11.2026', '15 November 2026', '15-November-2026', '15/11/2026 10:30:00',
                                 '15/11/2026 10:30', '2026-11-15 10:30:00'])
def test_more_bank_date_styles_are_read(raw):
    rows = parse_bank_csv(f'Date,Narration,Amount\n"{raw}",Fictional UPI,500.00\n')
    assert rows[0]['booking_date'] == '2026-11-15'


def test_amounts_marked_cr_or_dr_keep_their_direction():
    rows = parse_bank_csv('Date,Narration,Amount\n15/11/2026,Fictional deposit,"1,250.00 Cr"\n'
                          '16/11/2026,Fictional payment,500.00DR\n17/11/2026,Fictional fee,(25.00)\n')
    assert [r['signed_amount_paise'] for r in rows] == [125_000, -50_000, -2_500]


def test_icici_style_headers_are_matched_without_mapping():
    headers = ['S No.', 'Value Date', 'Transaction Date', 'Cheque Number', 'Transaction Remarks',
               'Withdrawal Amount (INR )', 'Deposit Amount (INR )', 'Balance (INR )']
    cols = _suggest_columns(headers)
    assert cols['date'] == 'Transaction Date'
    assert cols['reference'] == 'Transaction Remarks'
    assert cols['debit'] == 'Withdrawal Amount (INR )' and cols['credit'] == 'Deposit Amount (INR )'
