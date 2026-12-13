"""Plan step 17: statement formats from untrusted files. Fictional data."""
import base64, io, zipfile
import pytest
from studioos import bank_formats as bf

OFX = """OFXHEADER:100
<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20260105120000<TRNAMT>-119.00<FITID>F1<NAME>Fictional Cafe</STMTTRN>
<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20260106<TRNAMT>2500.50<FITID>F2<MEMO>Client receipt</STMTTRN>
</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""
QIF = "!Type:Bank\nD05/01/2026\nT-119.00\nNQ1\nPFictional Cafe\n^\nD06/01/26\nT2,500.50\nPClient receipt\n^\n"
CAMT = """<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02"><BkToCstmrStmt><Stmt>
<Ntry><Amt Ccy="INR">119.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-01-05</Dt></BookgDt><AcctSvcrRef>C1</AcctSvcrRef><AddtlNtryInf>Fictional Cafe</AddtlNtryInf></Ntry>
<Ntry><Amt Ccy="INR">2500.50</Amt><CdtDbtInd>CRDT</CdtDbtInd><BookgDt><Dt>2026-01-06</Dt></BookgDt><AcctSvcrRef>C2</AcctSvcrRef></Ntry>
</Stmt></BkToCstmrStmt></Document>"""


def _amounts(rows):
    return [(r['booking_date'], r['signed_amount_paise']) for r in rows]


def test_each_format_gives_the_same_rows():
    want = [('2026-01-05', -11900), ('2026-01-06', 250050)]
    assert _amounts(bf.parse_ofx(OFX)) == want
    assert _amounts(bf.parse_qif(QIF)) == want
    assert _amounts(bf.parse_camt053(CAMT)) == want


def test_xml_with_an_entity_or_doctype_is_refused():
    evil = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]><Document><Ntry/></Document>'
    with pytest.raises(ValueError, match='document type'):
        bf.parse_camt053(evil)


def test_oversized_file_is_refused():
    with pytest.raises(ValueError, match='5 MB'):
        bf.parse_qif('D01/01/2026\n' * 500_000)


def _xlsx(rows):
    sheet = '<worksheet><sheetData>' + ''.join(
        '<row r="%d">' % (i + 1) + ''.join(
            f'<c r="{"ABC"[j]}{i + 1}" t="inlineStr"><is><t>{v}</t></is></c>' for j, v in enumerate(r)) + '</row>' for i, r in enumerate(rows)) + '</sheetData></worksheet>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('xl/worksheets/sheet1.xml', sheet)
    return buf.getvalue()


def test_xlsx_reads_values_and_never_runs_formulas():
    csv_text = bf.xlsx_to_csv(_xlsx([['Date', 'Narration', 'Amount'], ['05/01/2026', '=1+1', '-119.00']]))
    assert '=1+1' in csv_text and 'Date,Narration,Amount' in csv_text
    from studioos.bank_feed import parse_bank_csv
    assert parse_bank_csv(csv_text)[0]['signed_amount_paise'] == -11900
    with pytest.raises(ValueError):
        bf.xlsx_to_csv(b'not a zip')


def test_fingerprint_ignores_case_and_punctuation():
    a = {'booking_date': '2026-01-05', 'signed_amount_paise': -100, 'narration': 'UPI/Fictional  Cafe'}
    b = {**a, 'narration': 'upi fictional cafe'}
    assert bf.fingerprint(a) == bf.fingerprint(b)


def test_preview_marks_already_imported_and_possible_duplicates(admin, tmp_path, monkeypatch):
    from tests.conftest import write
    from tests.test_bank_reconciliation_batch import prepared
    bank, _, _ = prepared(admin, tmp_path, monkeypatch)   # two lines already imported: FX-B1 -119 and FX-B2 -999 on 2026-01-01
    ofx = ("<STMTTRN><DTPOSTED>20260101<TRNAMT>-1.19<FITID>FX-B1</STMTTRN>"
           "<STMTTRN><DTPOSTED>20260101<TRNAMT>-9.99<FITID>OTHER</STMTTRN>"
           "<STMTTRN><DTPOSTED>20260102<TRNAMT>-5.00<FITID>NEW1</STMTTRN>")
    r = write(admin, 'post', f'/api/books/bank-feed/{bank}/import-csv', {'format': 'ofx', 'csv_text': ofx, 'preview': True})
    assert r.status_code == 200, r.text
    assert r.json()['counts'] == {'new': 1, 'already imported': 1, 'possible duplicate': 1}
