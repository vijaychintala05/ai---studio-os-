"""One PDF design per job, each with a Design A and a Design B (version 2 of the PDF designs).

This file holds the shared pieces: money in Indian grouping, the status words, the brand `Look` prepared from
Settings (pdf_branding.py) and the public `render_*` functions. The drawing itself lives in pdf_designs.py and
pdf_kit.py (reportlab is only loaded when a PDF is made). Layouts take plain dicts, so they never touch the
database and can be tried with fictional sample data (see sample_pdf).
Money is integer paise; ReportLab's built-in fonts have no rupee sign, so amounts are written "Rs.".
"""
from __future__ import annotations

from datetime import date, timedelta

from .pdf_branding import DEFAULT_COLOUR, logo_bytes

STATUS_COLOURS = {
    'PAID': '#15803D', 'PART PAID': '#B45309', 'PARTIALLY PAID': '#B45309', 'OVERDUE': '#B91C1C', 'UNPAID': '#475569',
    'RECEIVED': '#15803D', 'ACCEPTED': '#15803D', 'OPEN': '#475569', 'EXPIRED': '#B45309', 'VOID': '#6B7280',
    'REVERSED': '#6B7280', 'APPROVED': '#15803D', 'DRAFT': '#475569', 'CLOSED': '#475569',
}


def indian(n: int) -> str:
    """12345678 -> '1,23,45,678' (lakh and crore grouping)."""
    s = str(abs(int(n)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ','.join(parts + [tail])
    return s


def num(paise) -> str:
    """Paise as '1,23,456.00' (no currency word), minus sign for negatives."""
    v = int(paise or 0)
    return f"{'-' if v < 0 else ''}{indian(abs(v) // 100)}.{abs(v) % 100:02d}"


def rs(paise) -> str:
    v = int(paise or 0)
    return f"{'-' if v < 0 else ''}Rs. {num(abs(v))}"


def pretty_date(value) -> str:
    """'2026-04-08' -> '08 Apr 2026'; anything else is shown as written."""
    text = str(value or '').strip()
    try:
        return date.fromisoformat(text[:10]).strftime('%d %b %Y')
    except ValueError:
        return text or '-'


def _firm_today() -> date:
    """The firm's calendar day, so a PDF made just after midnight in India does not use yesterday's UTC date."""
    from .chart_of_accounts import local_today
    return local_today()


def document_status(total_paise: int, owed_paise: int, due_date: str | None, *, reversed_: bool = False,
                    today: date | None = None) -> str:
    """The words on the status badge, in the order a reader cares about."""
    if reversed_:
        return 'VOID'
    if owed_paise <= 0:
        return 'PAID'
    try:
        late = bool(due_date) and date.fromisoformat(due_date) < (today or _firm_today())
    except ValueError:
        late = False
    if late:
        return 'OVERDUE'
    return 'PART PAID' if owed_paise < total_paise else 'UNPAID'


class Look:
    """Brand values prepared for ReportLab: one accent colour, its tints, the chosen design (a/b) and layout style."""

    def __init__(self, brand: dict | None, company: str = '', gstin: str = '', doc_type: str = '', *,
                 design: str | None = None, compact: bool | None = None):
        from reportlab.lib import colors
        brand = brand or {}
        self.doc_type = doc_type
        self.compact = ((brand.get('styles') or {}).get(doc_type) == 'compact') if compact is None else compact
        chosen = design or (brand.get('designs') or {}).get(doc_type) or 'a'
        self.design = chosen if chosen in ('a', 'b') else 'a'
        self.colour = colors.HexColor(brand.get('colour') or DEFAULT_COLOUR)
        # White text on dark brand colours, near-black on light ones, so text on a fill never vanishes.
        lum = 0.299 * self.colour.red + 0.587 * self.colour.green + 0.114 * self.colour.blue
        self.on_colour = colors.white if lum < 0.62 else colors.HexColor('#17211C')
        # Brand-coloured text on white: a pale brand colour is darkened so it stays readable.
        k = 1.0 if lum < 0.5 else 0.5
        self.text = colors.Color(self.colour.red * k, self.colour.green * k, self.colour.blue * k)

        def tint(t: float):
            return colors.Color(self.colour.red * t + (1 - t), self.colour.green * t + (1 - t), self.colour.blue * t + (1 - t))
        self.t1 = tint(0.10)    # panel tint
        self.t2 = tint(0.20)    # table-header tint
        self.tint = self.t1
        self.name = (brand.get('display_name') or company or 'StudioOS').strip()
        self.address = brand.get('address') or ''
        self.contact = brand.get('contact') or ''
        self.footer = brand.get('footer') or ''
        self.bank = (brand.get('bank_details') or '').strip()
        self.upi_id, self.pay_link = brand.get('upi_id') or '', brand.get('pay_link') or ''
        self.gstin = gstin or ''
        self.logo = logo_bytes(brand)


def _render(kind: str, data: dict, look: Look, *extra) -> bytes:
    from . import pdf_designs
    return getattr(pdf_designs, kind)(data, look, *extra)


def render_invoice(data: dict, look: Look, history: dict | None = None) -> bytes:
    return _render('invoice', data, look, history)


def render_bill(data: dict, look: Look, history: dict | None = None) -> bytes:
    return _render('bill', data, look, history)


def render_po(data: dict, look: Look) -> bytes:
    return _render('purchase_order', data, look)


def render_voucher(data: dict, look: Look) -> bytes:
    return _render('voucher', data, look)


def render_remittance(data: dict, look: Look) -> bytes:
    return _render('remittance', data, look)


def render_statement(data: dict, look: Look) -> bytes:
    return _render('vendor_statement', data, look)


def render_receipt(data: dict, look: Look) -> bytes:
    return _render('receipt', data, look)


def render_credit_note(data: dict, look: Look) -> bytes:
    return _render('credit_note', data, look)


def render_quote(data: dict, look: Look) -> bytes:
    return _render('quote', data, look)


def render_client_statement(data: dict, look: Look) -> bytes:
    return _render('client_statement', data, look)


# ---- fictional sample data, used by Settings -> "Preview" ------------------------------------------------------

def _sample_history(total: int, parts: list[int]) -> dict:
    rows = [{'kind': 'payment', 'id': i, 'date': f'2026-04-{10 + i:02d}', 'reference': f'REC-05{i}', 'method': 'Receipt', 'account': 'Sample Bank',
             'amount_paise': a, 'counts': True, 'reversed': False} for i, a in enumerate(parts, 1)]
    owed = total - sum(parts)
    return {'rows': rows, 'total_paise': total, 'owed_paise': owed, 'settled_paise': sum(parts), 'payment_count': len(parts),
            'part_payment_count': len(parts) if owed > 0 else 0, 'reversed_count': 0}


def sample_data(doc_type: str) -> dict:
    """Fictional figures (all in paise) that agree with each other across every document."""
    r = 100
    today = _firm_today()
    soon, back = (today + timedelta(days=8)).isoformat(), (today - timedelta(days=6)).isoformat()
    if doc_type == 'sales_invoice':
        lines = [{'description': 'Concept design', 'sac_hsn': '998321', 'quantity': 1, 'rate_paise': 30000 * r, 'taxable_paise': 30000 * r,
                  'cgst_paise': 2700 * r, 'sgst_paise': 2700 * r, 'igst_paise': 0, 'line_total_paise': 35400 * r},
                 {'description': 'Site review', 'sac_hsn': '998321', 'quantity': 2, 'rate_paise': 7500 * r, 'taxable_paise': 15000 * r,
                  'cgst_paise': 1350 * r, 'sgst_paise': 1350 * r, 'igst_paise': 0, 'line_total_paise': 17700 * r}]
        return {'invoice_number': 'INV-024', 'invoice_date': back, 'due_date': soon, 'place_of_supply': 'Karnataka (29)',
                'client_name': 'Birch House Studio', 'client_gstin': '29PQRSX1234L1ZG', 'subtotal_paise': 45000 * r, 'cgst_paise': 4050 * r,
                'sgst_paise': 4050 * r, 'igst_paise': 0, 'rounding_paise': 0, 'total_paise': 53100 * r, 'owed_paise': 31100 * r, 'lines': lines,
                'note': 'Thank you for your business.'}
    if doc_type == 'supplier_bill':
        return {'invoice_number': 'SB-042', 'bill_date': back, 'due_date': soon, 'payment_terms_days': 30, 'supply_type': 'intra',
                'vendor_name': 'Alder Millworks', 'vendor_gstin': '29LMNOP5678Q1ZE', 'vendor_pan': 'LMNOP5678Q', 'po_number': 'PO-007',
                'taxable_paise': 40000 * r, 'cgst_paise': 3600 * r, 'sgst_paise': 3600 * r, 'igst_paise': 0, 'tds_paise': 400 * r, 'tds_section': '194C',
                'amount_paise': 46800 * r, 'owed_paise': 26800 * r, 'journal_id': 184, 'ticket_id': 212, 'po_total_paise': 80000 * r, 'po_billed_before_paise': 0,
                'lines': [{'account': '5100 Materials', 'project': 'Birch House', 'description': 'Oak planks', 'amount_paise': 30000 * r, 'tax_paise': 5400 * r},
                          {'account': '5110 Hardware', 'project': 'Birch House', 'description': 'Fittings', 'amount_paise': 10000 * r, 'tax_paise': 1800 * r}]}
    if doc_type == 'purchase_order':
        return {'po_number': 'PO-007', 'status': 'approved', 'vendor_name': 'Alder Millworks', 'vendor_address': '7 Timber Lane, Bengaluru',
                'vendor_gstin': '29LMNOP5678Q1ZE', 'project_name': 'Birch House', 'amount_paise': 80000 * r, 'billed_paise': 40000 * r,
                'remaining_paise': 40000 * r, 'ticket_id': 209,
                'lines': [{'item': 'Oak planks', 'description': 'Quarter-sawn oak, 38 mm thick', 'qty': 24, 'unit_rate_paise': 2500 * r, 'line_total_paise': 60000 * r},
                          {'item': 'Edge trim', 'description': 'Natural oak finish', 'qty': 20, 'unit_rate_paise': 1000 * r, 'line_total_paise': 20000 * r}]}
    if doc_type == 'payment_voucher':
        return {'reference': 'TXN-1001', 'vendor_name': 'Alder Millworks', 'vendor_gstin': '29LMNOP5678Q1ZE', 'amount_paise': 20000 * r,
                'payment_date': '2026-04-10', 'paid_through': 'Sample Bank', 'invoice_number': 'SB-042', 'bill_total_paise': 46800 * r,
                'bill_balance_paise': 26800 * r, 'journal_id': 218, 'ticket_id': 244}
    if doc_type == 'remittance_advice':
        return {'reference': 'TXN-1001', 'vendor_name': 'Alder Millworks', 'amount_paise': 20000 * r, 'payment_date': '2026-04-10',
                'paid_through': 'Sample Bank', 'invoice_number': 'AM/2026/118', 'bill_date': '2026-04-03', 'bill_total_paise': 46800 * r,
                'bill_balance_paise': 26800 * r}
    if doc_type == 'vendor_statement':
        return {'as_of': '2026-04-30', 'party': {'name': 'Alder Millworks', 'kind': 'vendor', 'gstin': '29LMNOP5678Q1ZE', 'pan': 'LMNOP5678Q', 'phone': '9000000000'},
                'owed_paise': 41800 * r, 'unallocated_advance_paise': 0,
                'ageing': {'not_due': 26800 * r, 'current': 15000 * r, 'days_31_60': 0, 'days_61_90': 0, 'over_90': 0},
                'bills': [{'invoice_number': 'SB-042', 'bill_date': '2026-04-03', 'due_date': '2026-05-03', 'amount_paise': 46800 * r, 'paid_paise': 20000 * r, 'owed_paise': 26800 * r},
                          {'invoice_number': 'SB-019', 'bill_date': '2026-03-12', 'due_date': '2026-04-11', 'amount_paise': 15000 * r, 'paid_paise': 0, 'owed_paise': 15000 * r}],
                'payments': [{'reference': 'TXN-1001', 'payment_date': '2026-04-10', 'kind': 'bank', 'amount_paise': 20000 * r}]}
    if doc_type == 'payment_receipt':
        return {'reference': 'REC-051', 'client_name': 'Birch House Studio', 'client_gstin': '29PQRSX1234L1ZG', 'amount_paise': 20000 * r, 'tds_paise': 2000 * r,
                'receipt_date': '2026-04-10', 'deposit_account': 'Sample Bank', 'invoice_number': 'INV-024', 'invoice_total_paise': 53100 * r,
                'invoice_balance_paise': 31100 * r}
    if doc_type == 'credit_note':
        return {'note_number': 'CN-003', 'note_date': '2026-04-12', 'client_name': 'Birch House Studio', 'client_gstin': '29PQRSX1234L1ZG',
                'invoice_number': 'INV-024', 'invoice_date': '2026-04-08', 'reason': 'The client removed the additional site review from the agreed scope.',
                'taxable_paise': 5000 * r, 'tax_paise': 900 * r, 'total_paise': 5900 * r, 'invoice_total_paise': 53100 * r,
                'balance_before_paise': 31100 * r, 'balance_after_paise': 25200 * r, 'journal_id': 221, 'ticket_id': 247}
    if doc_type == 'quote':
        return {'quote_number': 'Q-012', 'version': 2, 'quote_date': '2026-04-02', 'valid_until': '2026-04-30', 'client_name': 'Birch House Studio',
                'client_gstin': '29PQRSX1234L1ZG', 'project_name': 'Birch House', 'subtotal_paise': 50000 * r, 'tax_paise': 9000 * r, 'total_paise': 59000 * r,
                'accepted': False, 'note': 'Concept drawings for Birch House and two coordination visits to review the design on site.',
                'lines': [{'description': 'Concept design', 'sac_hsn': '998321', 'quantity': 1, 'rate_paise': 30000 * r, 'line_total_paise': 35400 * r},
                          {'description': 'Site coordination', 'sac_hsn': '998321', 'quantity': 2, 'rate_paise': 10000 * r, 'line_total_paise': 23600 * r}]}
    if doc_type == 'client_statement':
        return {'as_of': '2026-04-30', 'client': {'name': 'Birch House Studio', 'gstin': '29PQRSX1234L1ZG'}, 'receivable_paise': 48800 * r,
                'unallocated_advance_paise': 5000 * r,
                'invoices': [{'invoice_number': 'INV-024', 'invoice_date': '2026-04-08', 'due_date': '2026-04-22', 'total_paise': 53100 * r, 'owed_paise': 31100 * r},
                             {'invoice_number': 'INV-028', 'invoice_date': '2026-04-18', 'due_date': '2026-05-02', 'total_paise': 17700 * r, 'owed_paise': 17700 * r}],
                'advances': [{'reference': 'RET-008', 'receipt_date': '2026-04-02', 'amount_paise': 10000 * r, 'remaining_paise': 5000 * r}],
                'credit_notes': [{'note_number': 'CN-003', 'note_date': '2026-04-25', 'total_paise': 2360 * r, 'reason': 'Discount agreed'}],
                'unapplied_credit_paise': 2360 * r, 'balance_due_paise': 46440 * r}
    raise ValueError('Unknown document type.')


_RENDERERS = {'sales_invoice': 'invoice', 'supplier_bill': 'bill', 'purchase_order': 'purchase_order', 'payment_voucher': 'voucher',
              'remittance_advice': 'remittance', 'payment_receipt': 'receipt', 'credit_note': 'credit_note', 'quote': 'quote',
              'client_statement': 'client_statement', 'vendor_statement': 'vendor_statement'}


def sample_pdf(doc_type: str, brand: dict, *, with_payments: bool = False, design: str | None = None, style: str | None = None) -> bytes:
    """A made-up document wearing the saved brand, so the owner can see the look before using it for real.
    `design` ('a'/'b') and `style` ('standard'/'compact') try a choice before it is saved."""
    if doc_type not in _RENDERERS:
        raise ValueError('Unknown document type.')
    look = Look(brand, 'Northline Design Studio', '29ABCDE1234F1ZW', doc_type, design=design,
                compact=None if style is None else style == 'compact')
    data = sample_data(doc_type)
    kind = _RENDERERS[doc_type]
    if doc_type in ('sales_invoice', 'supplier_bill'):
        total = data['total_paise'] if doc_type == 'sales_invoice' else data['amount_paise']
        hist = _sample_history(total, [20000 * 100]) if with_payments else None
        return _render(kind, data, look, hist)
    return _render(kind, data, look)


DOCUMENT_TYPES = (
    ('sales_invoice', 'Tax invoice', 'Client invoice: balance due, GST table, payments recorded, how to pay.'),
    ('supplier_bill', 'Supplier bill', 'Supplier bill: expense lines by account and project, GST, TDS, matching check against the order.'),
    ('purchase_order', 'Purchase order', 'Order form: supplier, items, billed so far, remaining, and approval signatures.'),
    ('payment_voucher', 'Payment voucher', 'Internal record of one payment and where the bill stands afterwards.'),
    ('remittance_advice', 'Remittance advice', 'Letter to the supplier: what was paid, how, and which bill it settles.'),
    ('payment_receipt', 'Payment receipt', 'Client receipt: amount received, how, and what is still owed on the invoice.'),
    ('credit_note', 'Credit note', 'Credit to a client: reason, GST and the effect on the invoice.'),
    ('quote', 'Quotation', 'Offer to a client: fees, GST, validity date and an acceptance block.'),
    ('client_statement', 'Client statement', 'What a client owes, invoice by invoice, and unused retainers.'),
    ('vendor_statement', 'Supplier statement', 'Balance and ageing, every open bill and the recent payments.'),
)
