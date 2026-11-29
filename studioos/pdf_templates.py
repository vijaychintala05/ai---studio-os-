"""One PDF layout per job: tax invoice, supplier bill, purchase order, payment voucher, vendor statement.

Each layout is its own design (what a reader needs for that job), all wearing the same brand: logo,
brand colour, company block and footer from Settings (see pdf_branding.py). Layouts take plain dicts, so
they never touch the database and can be tried with fictional sample data (see SAMPLES).
Money is integer paise; ReportLab's built-in fonts have no rupee sign, so amounts are written "Rs.".
"""
from __future__ import annotations

from datetime import date
from io import BytesIO
from xml.sax.saxutils import escape as xe

from .pdf_branding import DEFAULT_COLOUR, logo_bytes

PAGE_MARGIN = 36
CONTENT_WIDTH = 595.27 - 2 * PAGE_MARGIN

STATUS_COLOURS = {
    'PAID': '#15803D', 'PARTIALLY PAID': '#B45309', 'OVERDUE': '#B91C1C',
    'UNPAID': '#475569', 'RECEIVED': '#15803D', 'ACCEPTED': '#15803D', 'OPEN': '#475569', 'EXPIRED': '#B45309', 'VOID': '#6B7280', 'REVERSED': '#6B7280',
}


def rs(paise) -> str:
    sign = '-' if int(paise or 0) < 0 else ''
    v = abs(int(paise or 0))
    return f'{sign}Rs. {v // 100:,}.{v % 100:02d}'


def document_status(total_paise: int, owed_paise: int, due_date: str | None, *, reversed_: bool = False,
                    today: date | None = None) -> str:
    """The words on the corner badge, in the order a reader cares about."""
    if reversed_:
        return 'VOID'
    if owed_paise <= 0:
        return 'PAID'
    try:
        late = bool(due_date) and date.fromisoformat(due_date) < (today or date.today())
    except ValueError:
        late = False
    if late:
        return 'OVERDUE'
    return 'PARTIALLY PAID' if owed_paise < total_paise else 'UNPAID'


class Look:
    """Brand values prepared for ReportLab."""

    def __init__(self, brand: dict | None, company: str = '', gstin: str = '', doc_type: str = ''):
        from reportlab.lib import colors
        brand = brand or {}
        self.compact = (brand.get('styles') or {}).get(doc_type) == 'compact'   # chosen per document in Settings
        self.colour = colors.HexColor(brand.get('colour') or DEFAULT_COLOUR)
        # White text on dark brand colours, near-black on light ones, so headings never vanish.
        lum = 0.299 * self.colour.red + 0.587 * self.colour.green + 0.114 * self.colour.blue
        self.on_colour = colors.white if lum < 0.62 else colors.HexColor('#0F172A')
        # Headings are brand-coloured text on white: a pale brand colour is darkened so it stays readable.
        k = 1.0 if lum < 0.5 else 0.5
        self.text = colors.Color(self.colour.red * k, self.colour.green * k, self.colour.blue * k)
        self.tint = colors.Color(1 - (1 - self.colour.red) * 0.12, 1 - (1 - self.colour.green) * 0.12,
                                 1 - (1 - self.colour.blue) * 0.12)
        self.name = (brand.get('display_name') or company or 'StudioOS').strip()
        self.address = brand.get('address') or ''
        self.contact = brand.get('contact') or ''
        self.footer = brand.get('footer') or ''
        self.gstin = gstin or ''
        self.logo = logo_bytes(brand)


def _styles(look: Look):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    base = dict(fontName='Helvetica', fontSize=8 if look.compact else 9, leading=10.5 if look.compact else 12, textColor=colors.HexColor('#0F172A'))
    return {
        'n': ParagraphStyle('n', **base),
        'small': ParagraphStyle('small', **{**base, 'fontSize': 8, 'leading': 10, 'textColor': colors.HexColor('#475569')}),
        'big': ParagraphStyle('big', **{**base, 'fontSize': 18, 'leading': 24}),
        'right': ParagraphStyle('r', **{**base, 'alignment': 2}),
        'brand': ParagraphStyle('b', **{**base, 'fontName': 'Helvetica-Bold', 'fontSize': 13, 'leading': 16}),
        'title': ParagraphStyle('t', **{**base, 'fontName': 'Helvetica-Bold', 'fontSize': 15 if look.compact else 20, 'leading': 18 if look.compact else 24,
                                         'alignment': 2, 'textColor': look.text}),
        'h': ParagraphStyle('h', **{**base, 'fontName': 'Helvetica-Bold', 'fontSize': 10, 'leading': 14,
                                     'textColor': look.text, 'spaceBefore': 10, 'spaceAfter': 4}),
        'label': ParagraphStyle('l', **{**base, 'fontSize': 7.5, 'leading': 10, 'textColor': colors.HexColor('#64748B')}),
        'note': ParagraphStyle('note', **{**base, 'fontName': 'Helvetica-Oblique', 'fontSize': 8, 'leading': 10,
                                           'textColor': colors.HexColor('#64748B')}),
    }


def _p(text, style):
    from reportlab.platypus import Paragraph
    return Paragraph(text, style)


def _header(look: Look, st, title: str, number: str, status: str | None):
    """Logo and company block on the left; document name, number and status badge on the right."""
    from reportlab.lib import colors
    from reportlab.platypus import Image, Table, TableStyle
    left: list = []
    if look.logo:
        from reportlab.lib.utils import ImageReader
        w, h = ImageReader(BytesIO(look.logo)).getSize()
        scale = min(150 / w, 54 / h)
        left.append(Image(BytesIO(look.logo), width=w * scale, height=h * scale, hAlign='LEFT'))
        left.append(_p('', st['n']))
    left.append(_p(xe(look.name), st['brand']))
    for line in (look.address, look.contact, f'GSTIN: {look.gstin}' if look.gstin else ''):
        if line:
            left.append(_p(xe(line), st['small']))
    right: list = [_p(xe(title), st['title'])]
    if number:
        right.append(_p(f'<b># {xe(number)}</b>', st['right']))
    t = Table([[left, right]], colWidths=[CONTENT_WIDTH * 0.58, CONTENT_WIDTH * 0.42])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                           ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
                           ('LINEBELOW', (0, 0), (-1, 0), 1.2, look.colour)]))
    out = [t]
    if status:
        badge = Table([[status]], colWidths=[110], hAlign='RIGHT')
        badge.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor(STATUS_COLOURS.get(status, '#475569'))),
            ('TEXTCOLOR', (0, 0), (-1, -1), colors.white), ('FONTNAME', (0, 0), (-1, -1), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 8.5), ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))
        out.extend([_Gap(6), badge])
    return out


def _Gap(h):
    from reportlab.platypus import Spacer
    return Spacer(1, h)


def _info_boxes(st, left_title: str, left_lines: list[str], right_rows: list[tuple[str, str]], look: Look):
    """Party details on the left, a small label/value table of dates and terms on the right."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    left = [_p(xe(left_title.upper()), st['label'])] + [_p(xe(x), st['n']) for x in left_lines if x]
    meta = Table([[_p(xe(k), st['label']), _p(xe(v or '-'), st['right'])] for k, v in right_rows],
                 colWidths=[CONTENT_WIDTH * 0.2, CONTENT_WIDTH * 0.2])
    meta.setStyle(TableStyle([('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
                              ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0)]))
    t = Table([[left, meta]], colWidths=[CONTENT_WIDTH * 0.55, CONTENT_WIDTH * 0.45])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('BACKGROUND', (0, 0), (0, 0), look.tint),
                           ('BOX', (0, 0), (0, 0), 0.4, colors.HexColor('#CBD5E1')),
                           ('LEFTPADDING', (0, 0), (0, 0), 8), ('TOPPADDING', (0, 0), (0, 0), 6),
                           ('BOTTOMPADDING', (0, 0), (0, 0), 6), ('LEFTPADDING', (1, 0), (1, 0), 18),
                           ('RIGHTPADDING', (1, 0), (1, 0), 0)]))
    return t


def _grid(rows, widths, look: Look, right_from: int = 1, size: float = 8.5):
    size = size - 1 if look.compact else size
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), look.colour), ('TEXTCOLOR', (0, 0), (-1, 0), look.on_colour),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), size),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('LINEBELOW', (0, 0), (-1, -1), 0.3, colors.HexColor('#E2E8F0')),
        ('ALIGN', (right_from, 0), (-1, -1), 'RIGHT'), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 2 if look.compact else 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 2 if look.compact else 5)]))
    return t


def _totals(rows: list[tuple[str, str]], look: Look, *, strong_last: bool = True, highlight: tuple[int, ...] = ()):
    """Right-hand summary box (sub-total ... total ... balance due)."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    t = Table([[k, v] for k, v in rows], colWidths=[200, 120], hAlign='RIGHT')
    style = [('FONTSIZE', (0, 0), (-1, -1), 9), ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
             ('LINEBELOW', (0, 0), (-1, -2), 0.3, colors.HexColor('#E2E8F0')),
             ('TOPPADDING', (0, 0), (-1, -1), 2 if look.compact else 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 2 if look.compact else 4)]
    for i in highlight:
        style += [('BACKGROUND', (0, i), (-1, i), look.colour), ('TEXTCOLOR', (0, i), (-1, i), look.on_colour),
                  ('FONTNAME', (0, i), (-1, i), 'Helvetica-Bold')]
    if strong_last and rows:
        style.append(('FONTNAME', (0, len(rows) - 1), (-1, len(rows) - 1), 'Helvetica-Bold'))
    t.setStyle(TableStyle(style))
    return t


def payments_section(history: dict | None, look: Look, st) -> list:
    """The 'Payments made' block shown when the person switches payment history on."""
    from reportlab.lib import colors
    from reportlab.platypus import KeepTogether, TableStyle
    if history is None:
        return []
    rows = history.get('rows') or []
    count = int(history.get('part_payment_count') or 0)
    paid_n = int(history.get('payment_count') or 0)
    if not rows:
        head = 'Payments made'
        return [KeepTogether([_p(head, st['h']), _p('No payments have been recorded against this document yet.', st['small'])])]
    word = 'part-payment' if count == 1 else 'part-payments'
    head = (f'Payments made ({paid_n}) - {count} {word}, balance still due' if count
            else f'Payments made ({paid_n})')
    table_rows = [['Date', 'Reference', 'Type', 'Amount']]
    for r in rows:
        tag = ' (Reversed)' if r['reversed'] else ''
        table_rows.append([str(r.get('date') or '-'), xe_short(r.get('reference')), xe_short(r.get('method')) + tag,
                           ('-' if r['reversed'] else '') + rs(r['amount_paise'])])
    t = _grid(table_rows, [70, 150, 190, 113], look, right_from=3)
    extra = [('TEXTCOLOR', (0, i), (-1, i), colors.HexColor('#9CA3AF'))
             for i, r in enumerate(rows, 1) if r['reversed']]
    if extra:
        t.setStyle(TableStyle(extra))
    summary = [('Settled so far', rs(history.get('settled_paise', 0))), ('Balance due', rs(history.get('owed_paise', 0)))]
    note = []
    if history.get('reversed_count'):
        note = [_p('Reversed entries stay on the record for transparency and are not counted in the totals.', st['note'])]
    return [KeepTogether([_p(xe(head), st['h']), t, _Gap(6), _totals(summary, look, highlight=(1,))]), *note]


def xe_short(text, n: int = 40) -> str:
    """Shorten for a plain table cell (cells are not markup, so nothing is escaped here)."""
    return str(text or '-')[:n]


def _build(story: list, look: Look, title: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate
    buf = BytesIO()

    def chrome(canvas, doc):
        canvas.saveState()
        width, height = A4
        canvas.setFillColor(look.colour)
        canvas.rect(0, height - 10, width, 10, stroke=0, fill=1)
        canvas.setFillColorRGB(0.4, 0.45, 0.52)
        canvas.setFont('Helvetica', 7.5)
        if look.footer:
            canvas.drawString(PAGE_MARGIN, 22, look.footer[:120])
        canvas.drawRightString(width - PAGE_MARGIN, 22, f'Page {doc.page}')
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=PAGE_MARGIN, rightMargin=PAGE_MARGIN,
                            topMargin=PAGE_MARGIN + 6, bottomMargin=PAGE_MARGIN + 6, title=title[:120],
                            author=look.name[:120])
    doc.build(story, onFirstPage=chrome, onLaterPages=chrome)
    return buf.getvalue()


# ---- the five layouts --------------------------------------------------------------------------------------

def render_invoice(data: dict, look: Look, history: dict | None = None) -> bytes:
    """Tax invoice: bill-to box, dates and terms, GST item table, totals with payment made and balance due."""
    st = _styles(look)
    owed = data.get('owed_paise')
    status = None if owed is None else document_status(data['total_paise'], owed, data.get('due_date'),
                                                       reversed_=bool(data.get('reversed')))
    story = _header(look, st, 'TAX INVOICE', data['invoice_number'], status)
    story += [_Gap(10), _info_boxes(
        st, 'Bill to',
        [data.get('client_name') or '', f"GSTIN: {data['client_gstin']}" if data.get('client_gstin') else ''],
        [('Invoice date', data['invoice_date']), ('Due date', data['due_date']),
         ('Place of supply', data['place_of_supply'])], look), _Gap(12)]
    rows = [['Description', 'SAC/HSN', 'Qty', 'Rate', 'Taxable', 'GST', 'Total']]
    for ln in data.get('lines') or []:
        gst = ln['cgst_paise'] + ln['sgst_paise'] + ln['igst_paise']
        rows.append([xe_short(ln['description'], 40), xe_short(ln.get('sac_hsn')), str(ln['quantity']),
                     rs(ln['rate_paise']), rs(ln['taxable_paise']), rs(gst), rs(ln['line_total_paise'])])
    story += [_grid(rows, [150, 55, 32, 70, 75, 68, 73], look, right_from=2), _Gap(10)]
    summary = [('Sub total', rs(data['subtotal_paise'])), ('CGST', rs(data['cgst_paise'])),
               ('SGST', rs(data['sgst_paise'])), ('IGST', rs(data['igst_paise'])),
               ('Rounding off (CGST Sec 170)', rs(data['rounding_paise'])), ('Total', rs(data['total_paise']))]
    hi: tuple[int, ...] = ()
    if owed is not None:
        summary += [('Payment made', '(-) ' + rs(data['total_paise'] - owed)), ('Balance due', rs(owed))]
        hi = (len(summary) - 1,)
    story.append(_totals(summary, look, highlight=hi))
    if data.get('note'):
        story += [_p('Notes', st['h']), _p(xe(data['note']), st['n'])]
    story += payments_section(history, look, st)
    story += [_Gap(14), _p('This is a computer-generated tax invoice.', st['note'])]
    return _build(story, look, f"Tax Invoice {data['invoice_number']}")


def render_bill(data: dict, look: Look, history: dict | None = None) -> bytes:
    """Supplier bill: vendor and bill terms, expense lines by account and project, GST and TDS, amount payable."""
    st = _styles(look)
    status = document_status(data['amount_paise'], data['owed_paise'], data.get('due_date'),
                             reversed_=bool(data.get('reversed')))
    story = _header(look, st, 'BILL', data['invoice_number'], status)
    vendor = [data.get('vendor_name') or '']
    if data.get('vendor_gstin'):
        vendor.append(f"GSTIN: {data['vendor_gstin']}")
    if data.get('vendor_pan'):
        vendor.append(f"PAN: {data['vendor_pan']}")
    meta = [('Bill date', data['bill_date']), ('Due date', data['due_date']),
            ('Terms', f"Net {data['payment_terms_days']} days"), ('Supply', (data.get('supply_type') or 'intra').upper())]
    if data.get('po_number'):
        meta.append(('Purchase order', data['po_number']))
    story += [_Gap(10), _info_boxes(st, 'Vendor', vendor, meta, look), _Gap(12)]
    rows = [['Account', 'Project', 'Description', 'Taxable', 'GST', 'Total']]
    for ln in data.get('lines') or []:
        rows.append([xe_short(ln['account'], 30), xe_short(ln['project'], 20), xe_short(ln['description'], 34),
                     rs(ln['amount_paise']), rs(ln['tax_paise']), rs(ln['amount_paise'] + ln['tax_paise'])])
    story += [_grid(rows, [115, 78, 125, 70, 62, 73], look, right_from=3), _Gap(10)]
    summary = [('Taxable subtotal', rs(data['taxable_paise']))]
    for label, key in (('CGST (input)', 'cgst_paise'), ('SGST (input)', 'sgst_paise'), ('IGST (input)', 'igst_paise')):
        if data.get(key):
            summary.append((label, rs(data[key])))
    if data.get('tds_paise'):
        summary.append((f"Less TDS ({data.get('tds_section') or '194C'})", '-' + rs(data['tds_paise'])))
    summary += [('Net payable to vendor', rs(data['amount_paise'])),
                ('Payment made', '(-) ' + rs(data['amount_paise'] - data['owed_paise'])),
                ('Balance due', rs(data['owed_paise']))]
    story.append(_totals(summary, look, highlight=(len(summary) - 1,)))
    story += payments_section(history, look, st)
    story += [_Gap(14), _p(f"Posted in StudioOS journal #{data.get('journal_id')} (ticket #{data.get('ticket_id')}).", st['note'])]
    return _build(story, look, f"Bill {data['invoice_number']}")


def render_po(data: dict, look: Look) -> bytes:
    """Purchase order: what we are asking the vendor to supply, delivery project, and how much is billed so far."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    st = _styles(look)
    story = _header(look, st, 'PURCHASE ORDER', data['po_number'], (data.get('status') or '').upper() or None)
    vendor = [data.get('vendor_name') or '', data.get('vendor_address') or '']
    if data.get('vendor_gstin'):
        vendor.append(f"GSTIN: {data['vendor_gstin']}")
    story += [_Gap(10), _info_boxes(st, 'Order placed with', vendor,
                                    [('Project', data.get('project_name') or '-'), ('Status', (data.get('status') or '').title())],
                                    look), _Gap(12)]
    rows = [['#', 'Item / description', 'Qty', 'Unit rate', 'Line total']]
    for i, ln in enumerate(data.get('lines') or [], 1):
        rows.append([str(i), xe_short(ln['item'], 60), str(ln['qty']), rs(ln['unit_rate_paise']), rs(ln['line_total_paise'])])
    story += [_grid(rows, [28, 240, 45, 100, 110], look, right_from=2), _Gap(10)]
    story.append(_totals([('Total order value', rs(data['amount_paise'])), ('Billed so far', rs(data['billed_paise'])),
                          ('Remaining to bill', rs(data['remaining_paise']))], look, highlight=(2,)))
    sign = Table([['', ''], ['Prepared by', 'Authorised signatory']], colWidths=[CONTENT_WIDTH / 2] * 2, rowHeights=[38, 14])
    sign.setStyle(TableStyle([('LINEABOVE', (0, 1), (0, 1), 0.5, colors.HexColor('#94A3B8')),
                              ('LINEABOVE', (1, 1), (1, 1), 0.5, colors.HexColor('#94A3B8')),
                              ('FONTSIZE', (0, 0), (-1, -1), 8), ('TEXTCOLOR', (0, 1), (-1, 1), colors.HexColor('#64748B')),
                              ('LEFTPADDING', (0, 0), (-1, -1), 0)]))
    story += [_Gap(26), sign, _Gap(8),
              _p(f"Approved in StudioOS ticket #{data.get('ticket_id')}.", st['note'])]
    return _build(story, look, f"Purchase Order {data['po_number']}")


def render_voucher(data: dict, look: Look) -> bytes:
    """Payment voucher / remittance advice: one payment, big amount box, and where the bill stands after it."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    st = _styles(look)
    story = _header(look, st, 'PAYMENT VOUCHER', data['reference'], None)
    box = Table([[_p('AMOUNT PAID', st['label']), _p('Paid to', st['label'])],
                 [_p(f"<font size=18><b>{xe(rs(data['amount_paise']))}</b></font>", st['big']),
                  _p(f"<b>{xe(data.get('vendor_name') or '-')}</b>" + (f"<br/>GSTIN: {xe(data['vendor_gstin'])}" if data.get('vendor_gstin') else ''), st['n'])]],
                colWidths=[CONTENT_WIDTH * 0.5] * 2)
    box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), look.tint), ('BOX', (0, 0), (-1, -1), 0.8, look.colour),
                             ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                             ('LEFTPADDING', (0, 0), (-1, -1), 10)]))
    story += [_Gap(12), box, _Gap(12)]
    rows = [['Payment date', 'Reference', 'Paid through', 'Against bill'],
            [str(data.get('payment_date') or '-'), xe_short(data['reference']), xe_short(data['paid_through']),
             xe_short(data['invoice_number'])]]
    story.append(_grid(rows, [90, 140, 160, 133], look, right_from=4))
    if data.get('bill_total_paise') is not None:
        story += [_Gap(10), _totals([('Bill amount', rs(data['bill_total_paise'])), ('This payment', '(-) ' + rs(data['amount_paise'])),
                                     ('Balance on the bill now', rs(data['bill_balance_paise']))], look, highlight=(2,))]
    story += [_Gap(12), _p(f"Paid by {xe(look.name)}. Posted in StudioOS journal #{data.get('journal_id')} (ticket #{data.get('ticket_id')}).", st['note'])]
    return _build(story, look, f"Payment Voucher {data['reference']}")


def render_statement(data: dict, look: Look) -> bytes:
    """Vendor statement: balance and ageing at the top, then every bill, then recent payments."""
    st = _styles(look)
    party = data['party']
    story = _header(look, st, 'STATEMENT', '', None)
    lines = [party['name'], f"Type: {party.get('kind') or 'vendor'}"]
    if party.get('gstin'):
        lines.append(f"GSTIN: {party['gstin']}")
    if party.get('phone'):
        lines.append(f"Phone: {party['phone']}")
    story += [_Gap(10), _info_boxes(st, 'Statement for', lines,
                                    [('Total owed', rs(data.get('owed_paise', 0))),
                                     ('Unallocated advances', rs(data.get('unallocated_advance_paise', 0)))], look), _Gap(10)]
    age = data.get('ageing') or {}
    story += [_p('Ageing summary', st['h']),
              _grid([['0-30 days', '31-60 days', '61-90 days', 'Over 90 days'],
                     [rs(age.get('current', 0)), rs(age.get('days_31_60', 0)), rs(age.get('days_61_90', 0)),
                      rs(age.get('over_90', 0))]], [130] * 4, look, right_from=0)]
    story.append(_p('Bills', st['h']))
    bills = data.get('bills') or []
    if bills:
        rows = [['Invoice', 'Bill date', 'Due date', 'Bill amount', 'Paid', 'Owed']]
        for b in bills:
            rows.append([xe_short(b.get('invoice_number'), 32), str(b.get('bill_date') or '-'), str(b.get('due_date') or '-'),
                         rs(b.get('amount_paise', 0)), rs(b.get('paid_paise', 0)), rs(b.get('owed_paise', 0))])
        story.append(_grid(rows, [125, 75, 75, 82, 82, 82], look, right_from=3))
    else:
        story.append(_p('No bills recorded.', st['n']))
    story.append(_p('Recent payments', st['h']))
    pays = data.get('payments') or []
    if pays:
        rows = [['Reference', 'Date', 'Mode', 'Amount']]
        for p in pays:
            rows.append([xe_short(p.get('reference'), 36), str(p.get('payment_date') or '-'),
                         str(p.get('kind') or 'bank').title(), rs(p.get('amount_paise', 0))])
        story.append(_grid(rows, [200, 100, 100, 123], look, right_from=3))
    else:
        story.append(_p('No payments recorded.', st['n']))
    return _build(story, look, f"Statement {party['name']}")


def render_receipt(data: dict, look: Look) -> bytes:
    """Client payment receipt: what was received, how, and what is still owed on the invoice."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle
    st = _styles(look)
    story = _header(look, st, 'PAYMENT RECEIPT', data['reference'], 'VOID' if data.get('reversed') else 'RECEIVED')
    box = Table([[_p('AMOUNT RECEIVED', st['label']), _p('Received from', st['label'])],
                 [_p(f"<font size=18><b>{xe(rs(data['amount_paise']))}</b></font>", st['big']),
                  _p(f"<b>{xe(data.get('client_name') or '-')}</b>" + (f"<br/>GSTIN: {xe(data['client_gstin'])}" if data.get('client_gstin') else ''), st['n'])]],
                colWidths=[CONTENT_WIDTH * 0.5] * 2)
    box.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), look.tint), ('BOX', (0, 0), (-1, -1), 0.8, look.colour),
                             ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                             ('LEFTPADDING', (0, 0), (-1, -1), 10)]))
    story += [_Gap(12), box, _Gap(12),
              _grid([['Received on', 'Reference', 'Received into', 'Against invoice'],
                     [str(data.get('receipt_date') or '-'), xe_short(data['reference']), xe_short(data.get('deposit_account')),
                      xe_short(data['invoice_number'])]], [90, 140, 160, 133], look, right_from=4)]
    rows = [('Invoice total', rs(data['invoice_total_paise'])), ('This receipt', '(-) ' + rs(data['amount_paise']))]
    if data.get('tds_paise'):
        rows.append(('Tax deducted by client (TDS)', '(-) ' + rs(data['tds_paise'])))
    rows.append(('Balance on the invoice now', rs(data['invoice_balance_paise'])))
    story += [_Gap(10), _totals(rows, look, highlight=(len(rows) - 1,)), _Gap(12),
              _p('Thank you for your payment. This is a computer-generated receipt.', st['note'])]
    return _build(story, look, f"Receipt {data['reference']}")


def render_credit_note(data: dict, look: Look) -> bytes:
    """Credit note: what is being credited to the client, why, and which invoice it relates to."""
    st = _styles(look)
    story = _header(look, st, 'CREDIT NOTE', data['note_number'], 'VOID' if data.get('reversed') else None)
    story += [_Gap(10), _info_boxes(st, 'Credit to',
                                    [data.get('client_name') or '', f"GSTIN: {data['client_gstin']}" if data.get('client_gstin') else ''],
                                    [('Credit note date', data['note_date']), ('Against invoice', data.get('invoice_number') or '-')], look), _Gap(12)]
    story += [_grid([['Reason', 'Taxable', 'GST', 'Total credited'],
                     [xe_short(data['reason'], 70), rs(data['taxable_paise']), rs(data['tax_paise']), rs(data['total_paise'])]],
                    [250, 90, 80, 103], look, right_from=1), _Gap(10),
              _totals([('Taxable value', rs(data['taxable_paise'])), ('GST', rs(data['tax_paise'])),
                       ('Total credited', rs(data['total_paise']))], look, highlight=(2,)), _Gap(12),
              _p('This credit reduces the amount you owe on the invoice named above.', st['note'])]
    return _build(story, look, f"Credit note {data['note_number']}")


def render_quote(data: dict, look: Look) -> bytes:
    """Quotation: items and rates offered, how long the offer stands, and whether it has been accepted."""
    st = _styles(look)
    status = 'ACCEPTED' if data.get('accepted') else None
    story = _header(look, st, 'QUOTATION', f"{data['quote_number']} (v{data['version']})", status)
    story += [_Gap(10), _info_boxes(st, 'Prepared for',
                                    [data.get('client_name') or '', f"GSTIN: {data['client_gstin']}" if data.get('client_gstin') else ''],
                                    [('Quote date', data['quote_date']), ('Valid until', data['valid_until']),
                                     ('Project', data.get('project_name') or '-')], look), _Gap(12)]
    rows = [['Description', 'SAC/HSN', 'Qty', 'Rate', 'GST', 'Total']]
    for ln in data.get('lines') or []:
        taxable = ln['quantity'] * ln['rate_paise']
        rows.append([xe_short(ln['description'], 44), xe_short(ln.get('sac_hsn')), str(ln['quantity']), rs(ln['rate_paise']),
                     rs(max(0, ln['line_total_paise'] - taxable)), rs(ln['line_total_paise'])])
    story += [_grid(rows, [175, 60, 35, 85, 75, 93], look, right_from=2), _Gap(10),
              _totals([('Sub total', rs(data['subtotal_paise'])), ('GST', rs(data['tax_paise'])), ('Total', rs(data['total_paise']))], look, highlight=(2,))]
    if data.get('note'):
        story += [_p('Notes', st['h']), _p(xe(data['note']), st['n'])]
    story += [_Gap(14), _p('This quotation is an offer, not a tax invoice. Prices hold until the date shown above.', st['note'])]
    return _build(story, look, f"Quotation {data['quote_number']}")


def render_client_statement(data: dict, look: Look) -> bytes:
    """Client statement of account: what is owed, every invoice with its balance, and unused retainers."""
    st = _styles(look)
    client = data['client']
    story = _header(look, st, 'STATEMENT', '', None)
    lines = [client['name']] + ([f"GSTIN: {client['gstin']}"] if client.get('gstin') else [])
    story += [_Gap(10), _info_boxes(st, 'Statement for', lines,
                                    [('Open receivable', rs(data.get('receivable_paise', 0))),
                                     ('Unused retainers', rs(data.get('unallocated_advance_paise', 0)))], look), _Gap(10)]
    story.append(_p('Invoices', st['h']))
    invoices = data.get('invoices') or []
    if invoices:
        rows = [['Invoice', 'Date', 'Due date', 'Total', 'Still owed']]
        for inv in invoices:
            rows.append([xe_short(inv['invoice_number'], 32), str(inv.get('invoice_date') or '-'), str(inv.get('due_date') or '-'),
                         rs(inv['total_paise']), rs(inv['owed_paise'])])
        story.append(_grid(rows, [150, 80, 80, 105, 108], look, right_from=3))
    else:
        story.append(_p('No invoices recorded.', st['n']))
    advances = data.get('advances') or []
    if advances:
        story.append(_p('Retainers', st['h']))
        rows = [['Reference', 'Date', 'Amount', 'Still available']]
        for adv in advances:
            rows.append([xe_short(adv['reference'], 36), str(adv.get('receipt_date') or '-'), rs(adv['amount_paise']), rs(adv['remaining_paise'])])
        story.append(_grid(rows, [200, 90, 115, 118], look, right_from=2))
    story += [_Gap(12), _p('Please tell us if any entry looks wrong.', st['note'])]
    return _build(story, look, f"Statement {client['name']}")


# ---- fictional sample data, used by Settings -> "Preview" ------------------------------------------------------

def _sample_history(total: int, parts: list[int]) -> dict:
    rows = [{'kind': 'payment', 'id': i, 'date': f'2026-0{i + 1}-1{i}', 'reference': f'TXN-100{i}', 'method': 'Sample Bank',
             'amount_paise': a, 'counts': True, 'reversed': False} for i, a in enumerate(parts, 1)]
    owed = total - sum(parts)
    return {'rows': rows, 'total_paise': total, 'owed_paise': owed, 'settled_paise': sum(parts), 'payment_count': len(parts),
            'part_payment_count': len(parts) if owed > 0 else 0, 'reversed_count': 0}


def sample_pdf(doc_type: str, brand: dict, *, with_payments: bool = False) -> bytes:
    """A made-up document wearing the saved brand, so the owner can see the look before using it for real."""
    look = Look(brand, 'Sample Studio Pvt Ltd', '29ABCDE1234F1Z5', doc_type)
    if doc_type == 'sales_invoice':
        line = {'description': 'Concept design - Sample Villa', 'sac_hsn': '998321', 'quantity': 1, 'rate_paise': 50_000_00,
                'taxable_paise': 50_000_00, 'cgst_paise': 4_500_00, 'sgst_paise': 4_500_00, 'igst_paise': 0, 'line_total_paise': 59_000_00}
        data = {'invoice_number': 'SAMPLE-001', 'invoice_date': '2026-01-10', 'due_date': '2026-02-09',
                'place_of_supply': 'Karnataka (29)', 'client_name': 'Sample Client', 'client_gstin': '29AAAAA0000A1Z5',
                'subtotal_paise': 50_000_00, 'cgst_paise': 4_500_00, 'sgst_paise': 4_500_00, 'igst_paise': 0,
                'rounding_paise': 0, 'total_paise': 59_000_00, 'owed_paise': 24_000_00, 'lines': [line], 'note': 'Sample note.'}
        return render_invoice(data, look, _sample_history(59_000_00, [20_000_00, 15_000_00]) if with_payments else None)
    if doc_type == 'supplier_bill':
        data = {'invoice_number': 'SB-0042', 'bill_date': '2026-01-05', 'due_date': '2026-02-04', 'payment_terms_days': 30,
                'supply_type': 'intra', 'vendor_name': 'Sample Timber Works', 'vendor_gstin': '29BBBBB1111B1Z5', 'vendor_pan': 'BBBBB1111B',
                'po_number': 'PO-0007', 'taxable_paise': 40_000_00, 'cgst_paise': 3_600_00, 'sgst_paise': 3_600_00, 'igst_paise': 0,
                'tds_paise': 400_00, 'tds_section': '194C', 'amount_paise': 46_800_00, 'owed_paise': 26_800_00, 'journal_id': 1, 'ticket_id': 1,
                'lines': [{'account': '5100 Materials', 'project': 'Sample Villa', 'description': 'Teak planks', 'amount_paise': 40_000_00, 'tax_paise': 7_200_00}]}
        return render_bill(data, look, _sample_history(46_800_00, [20_000_00]) if with_payments else None)
    if doc_type == 'purchase_order':
        data = {'po_number': 'PO-0007', 'status': 'approved', 'vendor_name': 'Sample Timber Works', 'vendor_address': '12 Sample Road, Bengaluru',
                'vendor_gstin': '29BBBBB1111B1Z5', 'project_name': 'Sample Villa', 'amount_paise': 80_000_00, 'billed_paise': 40_000_00,
                'remaining_paise': 40_000_00, 'ticket_id': 1,
                'lines': [{'item': 'Teak planks', 'qty': 40, 'unit_rate_paise': 2_000_00, 'line_total_paise': 80_000_00}]}
        return render_po(data, look)
    if doc_type == 'payment_voucher':
        data = {'reference': 'TXN-1001', 'vendor_name': 'Sample Timber Works', 'vendor_gstin': '29BBBBB1111B1Z5', 'amount_paise': 20_000_00,
                'payment_date': '2026-01-20', 'paid_through': 'Sample Bank', 'invoice_number': 'SB-0042', 'bill_total_paise': 46_800_00,
                'bill_balance_paise': 26_800_00, 'journal_id': 1, 'ticket_id': 1}
        return render_voucher(data, look)
    if doc_type == 'vendor_statement':
        data = {'party': {'name': 'Sample Timber Works', 'kind': 'vendor', 'gstin': '29BBBBB1111B1Z5', 'phone': '9000000000'},
                'owed_paise': 26_800_00, 'unallocated_advance_paise': 0,
                'ageing': {'current': 26_800_00, 'days_31_60': 0, 'days_61_90': 0, 'over_90': 0},
                'bills': [{'invoice_number': 'SB-0042', 'bill_date': '2026-01-05', 'due_date': '2026-02-04', 'amount_paise': 46_800_00,
                           'paid_paise': 20_000_00, 'owed_paise': 26_800_00}],
                'payments': [{'reference': 'TXN-1001', 'payment_date': '2026-01-20', 'kind': 'bank', 'amount_paise': 20_000_00}]}
        return render_statement(data, look)
    if doc_type == 'payment_receipt':
        data = {'reference': 'NEFT-5001', 'client_name': 'Sample Client', 'client_gstin': '29AAAAA0000A1Z5', 'amount_paise': 20_000_00,
                'tds_paise': 2_000_00, 'receipt_date': '2026-01-20', 'deposit_account': 'Sample Bank', 'invoice_number': 'SAMPLE-001',
                'invoice_total_paise': 59_000_00, 'invoice_balance_paise': 37_000_00}
        return render_receipt(data, look)
    if doc_type == 'credit_note':
        data = {'note_number': 'CN-0003', 'note_date': '2026-01-25', 'client_name': 'Sample Client', 'client_gstin': '29AAAAA0000A1Z5',
                'invoice_number': 'SAMPLE-001', 'reason': 'Scope reduced by agreement', 'taxable_paise': 5_000_00, 'tax_paise': 900_00,
                'total_paise': 5_900_00}
        return render_credit_note(data, look)
    if doc_type == 'quote':
        data = {'quote_number': 'Q-0012', 'version': 2, 'quote_date': '2026-01-02', 'valid_until': '2026-02-01', 'client_name': 'Sample Client',
                'client_gstin': '', 'project_name': 'Sample Villa', 'subtotal_paise': 50_000_00, 'tax_paise': 9_000_00, 'total_paise': 59_000_00,
                'accepted': True, 'note': 'Sample note.',
                'lines': [{'description': 'Concept design', 'sac_hsn': '998321', 'quantity': 1, 'rate_paise': 50_000_00,
                           'line_total_paise': 59_000_00}]}
        return render_quote(data, look)
    if doc_type == 'client_statement':
        data = {'client': {'name': 'Sample Client', 'gstin': '29AAAAA0000A1Z5'}, 'receivable_paise': 24_000_00, 'unallocated_advance_paise': 5_000_00,
                'invoices': [{'invoice_number': 'SAMPLE-001', 'invoice_date': '2026-01-10', 'due_date': '2026-02-09', 'total_paise': 59_000_00, 'owed_paise': 24_000_00}],
                'advances': [{'reference': 'RET-01', 'receipt_date': '2026-01-02', 'amount_paise': 10_000_00, 'remaining_paise': 5_000_00}]}
        return render_client_statement(data, look)
    raise ValueError('Unknown document type.')


DOCUMENT_TYPES = (
    ('sales_invoice', 'Tax invoice', 'Client invoice: bill-to box, GST table, payment made and balance due, status badge.'),
    ('supplier_bill', 'Supplier bill', 'Vendor bill: expense lines by account and project, GST, TDS, amount payable and balance.'),
    ('purchase_order', 'Purchase order', 'Order sheet: items, billed so far, remaining, and a signature block.'),
    ('payment_voucher', 'Payment voucher', 'One payment: large amount box and where the bill stands afterwards.'),
    ('payment_receipt', 'Payment receipt', 'Client receipt: amount received, how, and what is still owed on the invoice.'),
    ('credit_note', 'Credit note', 'Credit to a client: reason, GST and the invoice it relates to.'),
    ('quote', 'Quotation', 'Offer to a client: items, GST, validity date and an accepted badge.'),
    ('client_statement', 'Client statement', 'Account statement for a client: what is owed, every invoice, and unused retainers.'),
    ('vendor_statement', 'Vendor statement', 'Balance and ageing, every bill and the recent payments.'),
)
