"""A report downloaded as CSV must not let a name run as a spreadsheet formula (fictional data only).

Account, client and supplier names are typed by people. A client named =HYPERLINK(...) or an account named +SUM(...)
went into the Books report CSVs as is, and Excel or Google Sheets runs a cell that starts with = + - @ as a formula.
The task and record exports already guard against this; the Books reports did not. Amounts such as -12.00 must stay
numbers."""
import csv
from io import StringIO

from studioos.financial_statements import report_to_csv


def _rows(text):
    return list(csv.reader(StringIO(text)))


def test_names_that_look_like_formulas_are_written_as_text():
    data = {'rows': [{'client_name': '=HYPERLINK("http://example.invalid","Fictional")', 'invoice_count': 1,
                      'before_tax_paise': 1_000, 'tax_paise': 180, 'total_paise': 1_180, 'credit_notes_paise': 0,
                      'net_paise': 1_180, 'owed_paise': -1_200}],
            'totals': {'invoice_count': 1, 'before_tax_paise': 1_000, 'tax_paise': 180, 'total_paise': 1_180,
                       'credit_notes_paise': 0, 'net_paise': 1_180, 'owed_paise': -1_200}}
    rows = _rows(report_to_csv('sales-by-client', data))
    assert rows[1][0] == '\'=HYPERLINK("http://example.invalid","Fictional")'
    assert rows[1][-1] == '-12.00'                  # a negative amount is still a number, not text
    assert rows[2][0] == 'Total'


def test_every_risky_first_character_is_guarded_in_account_names():
    accounts = [{'code': c + 'A1', 'name': c + 'Fictional account', 'amount_paise': -500} for c in ('=', '+', '-', '@')]
    rows = _rows(report_to_csv('pnl', {'income': accounts, 'cogs': [], 'operating_expenses': [],
                                        'gross_profit_paise': 0, 'net_profit_paise': -2_000}))
    for row, c in zip(rows[1:5], '=+-@'):
        assert row[1] == "'" + c + 'A1' and row[2] == "'" + c + 'Fictional account' and row[3] == '-5.00'
    assert rows[-1] == ['Net Profit', '', '', '-20.00']


def test_ordinary_names_and_numbers_are_unchanged():
    data = {'rows': [{'supplier_name': 'Fictional Cement Co', 'bill_count': 2, 'billed_paise': 12_345,
                      'supplier_credits_paise': 0, 'net_paise': 12_345, 'owed_paise': 0}],
            'totals': {'bill_count': 2, 'billed_paise': 12_345, 'supplier_credits_paise': 0, 'net_paise': 12_345, 'owed_paise': 0}}
    rows = _rows(report_to_csv('purchases-by-supplier', data))
    assert rows[1] == ['Fictional Cement Co', '2', '123.45', '0.00', '123.45', '0.00']
