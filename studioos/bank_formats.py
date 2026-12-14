"""Bank statement file formats (plan 14.3): OFX, QIF, CAMT.053 and XLSX, read from untrusted files.

Every parser returns the same rows as the CSV reader: ``booking_date`` (ISO), ``statement_reference`` and
``signed_amount_paise`` (positive money in), plus ``narration``. Nothing is evaluated or fetched: XML that declares a
DOCTYPE or an entity is refused, an XLSX is read as a ZIP with size and entry limits and its formulas are never run, and
the file is parsed in memory only."""
from __future__ import annotations

import base64
import io
import re
import zipfile
from datetime import date
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET
from .amount_text import AmountError, paise_from_digits

MAX_BYTES = 5_000_000
MAX_ROWS = 20_000
MAX_ZIP_ENTRIES = 200
MAX_ZIP_UNPACKED = 30_000_000
FORMATS = ('csv', 'ofx', 'qif', 'camt053', 'xlsx')


def _paise(text: str) -> int:
    try:
        return paise_from_digits(str(text or '').strip(), allow_negative=True)
    except AmountError as error:
        if error.reason == 'decimals':
            raise ValueError(f'"{text}" has more than two decimals')
        raise ValueError(f'"{text}" is not an amount')


def _check_size(raw) -> None:
    if len(raw) > MAX_BYTES:
        raise ValueError('The statement file is larger than 5 MB')


def clean_narration(text: str) -> str:
    return ' '.join(re.sub(r'[^a-z0-9 ]+', ' ', str(text or '').casefold()).split())


def fingerprint(row: dict) -> str:
    """Date + amount + cleaned narration (+ running balance when the file has one): used when there is no real reference."""
    return '|'.join([row['booking_date'], str(row['signed_amount_paise']), clean_narration(row.get('narration', '')), str(row.get('balance_paise', ''))])


# ---------------------------------------------------------------- OFX

def parse_ofx(text: str) -> list[dict]:
    _check_size(text.encode('utf-8'))
    rows = []
    for block in re.findall(r'<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|$)', text, re.S | re.I):
        def tag(name):
            m = re.search(rf'<{name}>\s*([^<\r\n]*)', block, re.I)
            return m.group(1).strip() if m else ''
        raw_date = tag('DTPOSTED')[:8]
        if not re.fullmatch(r'\d{8}', raw_date):
            raise ValueError('An OFX transaction has no valid posted date')
        day = date(int(raw_date[:4]), int(raw_date[4:6]), int(raw_date[6:8])).isoformat()
        amount = _paise(tag('TRNAMT'))
        if not amount:
            continue
        rows.append({'booking_date': day, 'statement_reference': (tag('FITID') or f'OFX-{day}-{len(rows) + 1}')[:120],
                     'signed_amount_paise': amount, 'narration': ' '.join(x for x in (tag('NAME'), tag('MEMO')) if x)[:200]})
        if len(rows) > MAX_ROWS:
            raise ValueError('The statement has too many lines')
    if not rows:
        raise ValueError('No transactions found in the OFX file')
    return rows


# ---------------------------------------------------------------- QIF

def _qif_date(raw: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})[/.-](\d{1,2})[/.'-](\d{2,4})\s*", raw)
    if not m:
        raise ValueError(f'"{raw}" is not a date (use day/month/year)')
    d, mth, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    y = y + 2000 if y < 100 else y
    return date(y, mth, d).isoformat()


def parse_qif(text: str) -> list[dict]:
    _check_size(text.encode('utf-8'))
    rows, cur = [], {}
    for line in text.splitlines():
        if not line:
            continue
        code, val = line[0], line[1:].strip()
        if code == '^':
            if cur.get('D') and cur.get('T'):
                amount = _paise(cur['T'])
                if amount:
                    day = _qif_date(cur['D'])
                    rows.append({'booking_date': day, 'statement_reference': (cur.get('N') or f'QIF-{day}-{len(rows) + 1}')[:120],
                                 'signed_amount_paise': amount, 'narration': (cur.get('P') or cur.get('M') or '')[:200]})
            cur = {}
            if len(rows) > MAX_ROWS:
                raise ValueError('The statement has too many lines')
        elif code in 'DTNPM':
            cur[code] = val
    if not rows:
        raise ValueError('No transactions found in the QIF file')
    return rows


# ---------------------------------------------------------------- XML (CAMT.053)

def _safe_xml(raw: bytes | str):
    data = raw.encode('utf-8') if isinstance(raw, str) else raw
    _check_size(data)
    head = data.lower()
    if b'<!doctype' in head or b'<!entity' in head:
        raise ValueError('This XML declares a document type or an entity, which is not accepted')
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        raise ValueError('The XML file could not be read')


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def parse_camt053(raw: bytes | str) -> list[dict]:
    root = _safe_xml(raw)
    rows = []
    for ntry in (e for e in root.iter() if _local(e.tag) == 'Ntry'):
        kids = {_local(c.tag): c for c in ntry}
        if 'Amt' not in kids or 'CdtDbtInd' not in kids:
            raise ValueError('A CAMT entry has no amount or credit/debit marker')
        amount = _paise(kids['Amt'].text or '')
        if (kids['CdtDbtInd'].text or '').strip().upper() == 'DBIT':
            amount = -amount
        day_node = next((e for e in kids['BookgDt'].iter() if _local(e.tag) in ('Dt', 'DtTm')), None) if 'BookgDt' in kids else None
        if day_node is None or not re.match(r'\d{4}-\d{2}-\d{2}', day_node.text or ''):
            raise ValueError('A CAMT entry has no booking date')
        day = day_node.text[:10]
        ref = ((kids.get('AcctSvcrRef').text if 'AcctSvcrRef' in kids else '') or (kids.get('NtryRef').text if 'NtryRef' in kids else '') or '').strip()
        info = next((e.text for e in ntry.iter() if _local(e.tag) in ('Ustrd', 'AddtlNtryInf') and e.text), '')
        if amount:
            rows.append({'booking_date': day, 'statement_reference': (ref or f'CAMT-{day}-{len(rows) + 1}')[:120],
                         'signed_amount_paise': amount, 'narration': info[:200]})
        if len(rows) > MAX_ROWS:
            raise ValueError('The statement has too many lines')
    if not rows:
        raise ValueError('No entries found in the CAMT.053 file')
    return rows


# ---------------------------------------------------------------- XLSX -> CSV text

def _col_index(ref: str) -> int:
    letters = re.match(r'[A-Z]+', ref).group(0)
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def xlsx_to_csv(raw: bytes, sheet: int = 1) -> str:
    """The first (or chosen) sheet as CSV text, cached values only; formulas are never evaluated."""
    import csv
    _check_size(raw)
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ValueError('This is not a valid XLSX file')
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_UNPACKED:
        raise ValueError('This XLSX file is too large to read')
    shared = []
    if 'xl/sharedStrings.xml' in zf.namelist():
        for si in _safe_xml(zf.read('xl/sharedStrings.xml')):
            shared.append(''.join(t.text or '' for t in si.iter() if _local(t.tag) == 't'))
    name = f'xl/worksheets/sheet{int(sheet)}.xml'
    if name not in zf.namelist():
        raise ValueError('That sheet is not in the file')
    out = io.StringIO()
    writer = csv.writer(out)
    count = 0
    for row in _safe_xml(zf.read(name)).iter():
        if _local(row.tag) != 'row':
            continue
        cells = {}
        for c in row:
            if _local(c.tag) != 'c':
                continue
            v = next((x.text for x in c if _local(x.tag) == 'v'), None)
            if c.get('t') == 's' and v is not None:
                v = shared[int(v)]
            elif c.get('t') == 'inlineStr':
                v = ''.join(t.text or '' for t in c.iter() if _local(t.tag) == 't')
            cells[_col_index(c.get('r'))] = (v or '').replace('\n', ' ')
        if cells:
            writer.writerow([cells.get(i, '') for i in range(max(cells) + 1)])
            count += 1
            if count > MAX_ROWS:
                raise ValueError('The statement has too many lines')
    return out.getvalue()


def decode_upload(fmt: str, text: str | None, file_b64: str | None):
    """The file as the parser wants it: text for csv/ofx/qif, bytes for xml and xlsx."""
    if fmt not in FORMATS:
        raise ValueError('Choose CSV, OFX, QIF, CAMT.053 or XLSX')
    if file_b64:
        try:
            return base64.b64decode(file_b64, validate=True)
        except Exception:
            raise ValueError('The uploaded file could not be read')
    return (text or '')


def parse_other(fmt: str, payload) -> list[dict]:
    """Rows for ofx, qif, camt053 (CSV and XLSX go through the CSV reader, so they keep its column mapping)."""
    text = payload.decode('utf-8', 'replace') if isinstance(payload, bytes) else payload
    if fmt == 'ofx':
        return parse_ofx(text)
    if fmt == 'qif':
        return parse_qif(text)
    if fmt == 'camt053':
        return parse_camt053(payload)
    raise ValueError('Unsupported format')
