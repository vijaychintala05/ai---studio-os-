"""The nine documents, each in Design A (default) and Design B (alternate). Visual reference: StudioOS_PDF_Designs_v2.pdf.

Every function takes a plain dict (see the keys read below), a `Look` (brand, accent colour, design a/b, Standard/Compact)
and returns PDF bytes. Nothing here reads the database. A field a design needs but the data does not carry is simply left
out (for example the PO matching check on a bill that has no purchase order), never invented.
"""
from __future__ import annotations

from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.platypus import Flowable as _F, Table, TableStyle

from .pdf_kit import (A5, CW, INK, LINE, MARGIN, MUTED, PAST_DUE, PAST_DUE_TINT, PAGE_W, WHITE, BarCell, Badge, BrandHeader, CheckMark,
                      Label, Rule, box, build_pdf, columns, field, grid, gap, keep, kv_list, mix, P, sign_right, signature, totals)
from .pdf_templates import document_status, num, pretty_date, rs
from datetime import date as _date

from .tax_engine import tds_words
from .quantity import line_value, parse_quantity, qty_text
from .upi import upi_link


def _two(d, look, a, b, *args):
    return (b if look.design == 'b' else a)(d, look, *args)


def _paid_rows(history):
    """Payment-history rows as (when and where, amount, reversed) for the 'Payments recorded' list."""
    out = []
    for r in (history or {}).get('rows') or []:
        if r.get('kind') == 'write_off':
            # The client's copy says only that the amount was written off: the reason and the bad-debt account are
            # the studio's own notes.
            where = ' / '.join(x for x in (pretty_date(r.get('date')), 'Written off') if x)
            out.append((where + (' (Reversed)' if r.get('reversed') else ''), num(r['amount_paise']), bool(r.get('reversed'))))
            continue
        where = ' / '.join(x for x in (pretty_date(r.get('date')), r.get('reference') or '', r.get('account') or r.get('method') or '') if x)
        out.append((where + (' (Reversed)' if r.get('reversed') else ''), num(r['amount_paise']), bool(r.get('reversed'))))
    return out


def _payments_list(history, look, width):
    rows = _paid_rows(history)
    if history is None:
        return []
    items = [Label('Payments recorded', look.text), gap(6)]
    if not rows:
        return items + [P('No payments have been recorded yet.', look, size=9, color=MUTED)]
    items.append(kv_list([(w, ('-' if rev else '') + a) for w, a, rev in rows], look, width))
    if history.get('reversed_count'):
        items += [gap(4), P('Reversed entries stay on the record and are not counted in the totals.', look, 'Helvetica-Oblique', 8, MUTED)]
    return items


def _settled(history, total, owed):
    """Totals rows for money already received or applied: split by kind when the history is on, one row otherwise."""
    paid = total - owed
    if paid <= 0:
        return []
    if history is None:
        return [('Payments and credits', '-' + num(paid))]
    live = [r for r in history.get('rows') or [] if not r.get('reversed') and r.get('counts', True)]
    # A credit note applied later counts with the credit notes; every kind the history can hold has a row, so the
    # rows always add up to what was paid or credited.
    names = {'payment': ('payment',), 'tds': ('tds',), 'advance': ('advance',), 'credit': ('credit', 'credit_applied'),
             'write_off': ('write_off',)}
    labels = {'payment': 'Payments recorded', 'tds': 'TDS withheld by client', 'advance': 'Advances applied',
              'credit': 'Credit notes applied', 'write_off': 'Written off'}
    out = []
    for kind, kinds in names.items():
        label = labels[kind]
        # A supplier credit applied to a bill is held as an allocation, but it is a credit, not an advance.
        v = sum(r['amount_paise'] for r in live
                if (('credit' if r.get('source_kind') == 'vendor_credit' else r['kind']) in kinds))
        if v:
            out.append((label, '-' + num(v)))
    return out or [('Payments and credits', '-' + num(paid))]


def _beside(left, right, lw, rw, tall=False):
    """Two blocks side by side; stacked (right block first) when the left one is long enough that it could not fit on a page."""
    if tall:
        return [*right, gap(10), *left]
    return [columns([left, right], [lw, rw])]


def _tall(history):
    return history is not None and len(history.get('rows') or []) > 10


def _lines_note(look):
    return P('All amounts in Rs. (Indian rupees).', look, 'Helvetica-Oblique', 8, MUTED)


def _title(look, text, font='Times-Roman', size=30, color=None):
    return P(text, look, font, size, color or INK, leading=size * 1.15)


def _no(look, text, size=11.5, align=0):
    return P(text, look, 'Courier-Bold', size, look.text, align)


def _party(look, label, name, *lines, size=12):
    items = [Label(label), gap(3), P(name or '-', look, 'Helvetica-Bold', size)]
    for ln in lines:
        if ln:
            items.append(P(ln, look, 'Helvetica', 8.5, MUTED))
    return items


def _acceptance(look):
    t = columns([[gap(36), Rule(INK, 0.6, space=0), P('Name and signature', look, 'Helvetica', 8.5, MUTED)],
                 [gap(36), Rule(INK, 0.6, space=0), P('Date', look, 'Helvetica', 8.5, MUTED)]], [CW * 0.58 - 28, CW * 0.42 - 28], pad=0)
    return box([Label('Client acceptance', look.text), gap(2), t], CW, stroke=LINE)


def _bank_line(look):
    if look.bank:
        return [P(look.bank, look, 'Helvetica', 9, MUTED)]
    return [] if look.upi_id or look.pay_link else [P('Ask us for our bank details before you pay.', look, 'Helvetica', 9, MUTED)]


def _pay_online(d, look, owed):
    """A QR code for the amount due with the UPI ID, and the pay link. Nothing when the studio saved neither."""
    if owed <= 0 or d.get('reversed') or not (look.upi_id or look.pay_link):
        return []
    lines = []
    if look.upi_id:
        lines += [P(f'Pay by UPI: {look.upi_id}', look, 'Helvetica-Bold', 11), P(f'Scan to pay {rs(owed)}', look, 'Helvetica', 9, MUTED)]
    if look.pay_link:
        lines += [gap(4), P(f'Pay online: {look.pay_link}', look, 'Helvetica', 9)]
    if not look.upi_id:
        return [gap(8), *lines]
    size = 72
    code = QrCodeWidget(upi_link(look.upi_id, look.name, owed, d['invoice_number']), barLevel='M')
    left, bottom, right, top = code.getBounds()
    drawing = Drawing(size, size, transform=[size / (right - left), 0, 0, size / (top - bottom), 0, 0])
    drawing.add(code)
    return [gap(8), columns([[drawing], lines], [size + 12, CW - size - 12])]


def _sign_off(look):
    return keep([gap(18), sign_right(look)])


# ================================================================== tax invoice
def invoice(d, look, history=None):
    return _two(d, look, _invoice_a, _invoice_b, history)


def _invoice_facts(d):
    total, owed = int(d['total_paise']), d.get('owed_paise')
    owed = total if owed is None else int(owed)
    held = min(owed, int(d.get('held_paise') or 0))
    due = owed - held                                    # retention is owed, and not asked for before its own day
    status = 'NOTHING DUE NOW' if held and not due and not d.get('reversed') else \
        document_status(total, owed, d.get('pay_by') or d.get('due_date'), reversed_=bool(d.get('reversed')))
    rows = []
    for ln in d.get('lines') or []:
        gst = ln['cgst_paise'] + ln['sgst_paise'] + ln['igst_paise']
        pct = round(gst * 100 / ln['taxable_paise']) if ln['taxable_paise'] else 0
        rows.append((ln, gst, pct))
    return total, owed, due, held, status, rows


def _held_rows(d, held):
    return [(f"Held back until {pretty_date(d['held_until'])}", '-' + num(held))] if held else []


def _total_in_words(total, look):
    """'Total in words', as on Indian tax invoices: Indian Rupees One Lakh Eighteen Thousand Only."""
    from .money_words import rupees_in_words
    return [gap(8), Label('Total in words', look.text), gap(3), P(rupees_in_words(total), look, 'Helvetica-Bold', 9.5)]


def _invoice_a(d, look, history):
    total, owed, due, held, status, lines = _invoice_facts(d)
    left = [BrandHeader(look, 'fill', width=CW - 232), gap(30), _title(look, 'Tax invoice'), gap(2),
            _no(look, f"{d['invoice_number']}  /  {pretty_date(d['invoice_date'])}")]
    pay_by = d.get('pay_by') or d['due_date']
    panel = box([Label('Balance due', look.text), gap(6), P(rs(due), look, 'Times-Roman', 25, look.text, leading=30), gap(4),
                 *([P(f"Due {pretty_date(pay_by)}", look, 'Helvetica-Bold', 10.5)] if due or not held else []),
                 *([P(f"{rs(held)} held back until {pretty_date(d['held_until'])}", look, 'Helvetica', 9, MUTED)] if held else []),
                 gap(8), Badge(status)], 222, fill=look.t1)
    story = [columns([left, [panel]], [CW - 232, 232]), gap(16), *_party(look, 'Bill to', d.get('client_name'), d.get('client_address') or '',
             f"GSTIN {d['client_gstin']}" if d.get('client_gstin') else '', f"Place of supply: {d.get('place_of_supply') or '-'}"), gap(14)]
    rows = [['Service', 'SAC', 'Qty', 'Rate', 'Taxable', 'GST', 'GST amt', 'Total']]
    for ln, gst, pct in lines:
        rows.append([ln['description'], ln.get('sac_hsn') or '', _qty(ln), num(ln['rate_paise']), num(ln['taxable_paise']), f'{pct}%',
                     num(gst), num(ln['line_total_paise'])])
    story += [grid(rows, [112, 48, 32, 64, 68, 36, 66, 89], look, ['l', 'l', 'r', 'r', 'r', 'r', 'r', 'r'], bold_last=True), _lines_note(look), gap(14)]
    tot = [('Taxable value', num(d['subtotal_paise']))]
    for label, key in (('CGST', 'cgst_paise'), ('SGST', 'sgst_paise'), ('IGST', 'igst_paise')):
        if d.get(key):
            tot.append((label, num(d[key])))
    if d.get('rounding_paise'):
        tot.append(('Rounding off', num(d['rounding_paise'])))
    tot.append(('Invoice total', num(total), 'rule'))
    tot += [(k, v) for k, v in _settled(history, total, owed)] + _held_rows(d, held)
    tot.append(('Balance due', rs(due), 'bar'))
    story += _beside(_payments_list(history, look, 235 if not _tall(history) else CW), [totals(tot, look, 250)], CW - 260, 260, _tall(history))
    story += _total_in_words(total, look)
    if d.get('note'):
        story += [gap(10), Label('Notes', look.text), gap(3), P(d['note'], look, size=9)]
    if due > 0 and not d.get('reversed'):
        pay = [Rule(look.colour, 0.8, (3, 3)), Label('How to pay', look.text), gap(6),
               columns([[P(f"Quote {d['invoice_number']} as the payment reference", look, 'Helvetica-Bold', 14)],
                        [P(f"Due {pretty_date(pay_by)}", look, 'Helvetica-Bold', 12, look.text, 2)]], [CW * 0.66, CW * 0.34]), *_bank_line(look), *_pay_online(d, look, due)]
        story += [gap(16), keep(pay)]
    story += [_sign_off(look)]
    return build_pdf(story, look, d['invoice_number'], f"Tax invoice {d['invoice_number']}")


def _invoice_b(d, look, history):
    total, owed, due, held, status, lines = _invoice_facts(d)
    head = columns([[BrandHeader(look, 'outline', width=CW - 150)], [Label('Tax invoice', INK, 'r'), gap(4), Badge(status, 'RIGHT')]], [CW - 150, 150])
    story = [head, gap(26), P(d['invoice_number'], look, 'Courier-Bold', 38, look.text, leading=42), Rule(look.colour, 2.2, space=3), gap(8),
             columns([field(look, 'Invoice date', pretty_date(d['invoice_date'])), field(look, 'Due date', pretty_date(d.get('pay_by') or d['due_date'])),
                      field(look, 'Place of supply', d.get('place_of_supply') or '-')], [CW * 0.3, CW * 0.3, CW * 0.4]), gap(14),
             *_party(look, 'Bill to', d.get('client_name'), d.get('client_address') or '', f"GSTIN {d['client_gstin']}" if d.get('client_gstin') else ''), gap(14)]
    rows = [['Service', 'SAC', 'Qty', 'Taxable', 'GST rate', 'Total']]
    for ln, gst, pct in lines:
        rows.append([ln['description'], ln.get('sac_hsn') or '', _qty(ln), num(ln['taxable_paise']), f'{pct}%', num(ln['line_total_paise'])])
    story += [grid(rows, [160, 54, 32, 90, 56, 123], look, ['l', 'l', 'r', 'r', 'r', 'r'], head_fill=look.t1, bold_last=True), gap(12)]
    if d.get('igst_paise'):
        split = [['Taxable subtotal', 'Integrated GST (IGST)'], [rs(d['subtotal_paise']), rs(d['igst_paise'])]]
        story.append(grid(split, [257, 258], look, ['l', 'r'], head_fill=look.t1, row_pad=8))
    else:
        split = [['Taxable subtotal', 'Central GST (CGST)', 'State GST (SGST)'], [rs(d['subtotal_paise']), rs(d['cgst_paise']), rs(d['sgst_paise'])]]
        story.append(grid(split, [215, 150, 150], look, ['l', 'r', 'r'], head_fill=look.t1, row_pad=8))
    story += [gap(12)]
    tot = [('Invoice total', num(total), 'strong')]
    if d.get('rounding_paise'):
        tot.append(('Rounding off', num(d['rounding_paise'])))
    tot += _settled(history, total, owed) + _held_rows(d, held)
    tot.append(('Balance due', rs(due), 'rule'))
    story += _beside(_payments_list(history, look, 235 if not _tall(history) else CW), [totals(tot, look, 250)], CW - 260, 260, _tall(history))
    story += _total_in_words(total, look)
    if d.get('note'):
        story += [gap(10), Label('Notes', look.text), gap(3), P(d['note'], look, size=9)]
    story += [gap(14), *_bank_line(look), *_pay_online(d, look, due), _sign_off(look)]
    return build_pdf(story, look, d['invoice_number'], f"Tax invoice {d['invoice_number']}")


# ================================================================== payment receipt
def receipt(d, look):
    return _two(d, look, _receipt_a, _receipt_b)


def _receipt_rows(d):
    rows = [('Receipt', d['reference']), ('Against invoice', d['invoice_number']), ('Date', pretty_date(d.get('receipt_date'))),
            ('Received into', d.get('deposit_account') or '-'), ('Invoice total', num(d['invoice_total_paise']))]
    if d.get('tds_paise'):
        rows.append(('TDS withheld', num(d['tds_paise'])))
    rows.append(('Balance due', num(d['invoice_balance_paise'])))
    return rows


def _receipt_a(d, look):
    w, h = A5
    side = 66
    cw = w - 2 * side

    def deco(c, doc):
        c.setFillColor(mix(look.colour, WHITE, 0.94))
        c.rect(0, 0, w, h, stroke=0, fill=1)
        c.setFillColor(WHITE)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.8)
        c.rect(46, 36, w - 92, h - 72, stroke=1, fill=1)
    centre = lambda t, f, s, col=INK: P(t, look, f, s, col, 1)
    story = [_centered_brand(look, cw), gap(14), centre('PAYMENT RECEIPT', 'Helvetica-Bold', 16, look.text), gap(6),
             _centred(Badge('VOID' if d.get('reversed') else 'RECEIVED', 'CENTER'), cw), gap(16),
             centre(rs(d['amount_paise']), 'Courier-Bold', 22), gap(4), centre(d.get('client_name') or '-', 'Helvetica-Bold', 12), gap(10),
             Rule(look.colour, 0.9, (3, 3)), gap(6), kv_list(_receipt_rows(d), look, cw), gap(6), Rule(LINE, 0.6),
             gap(6), centre('Thank you for your payment.', 'Times-Italic', 13, look.text), gap(2),
             centre(f"{d['reference']}  |  computer generated", 'Helvetica', 8, MUTED)]
    return build_pdf(story, look, d['reference'], f"Receipt {d['reference']}", pagesize=A5, left=side, right=side, top_first=54, top_later=54,
                     bottom=60, deco_all=deco, footer=False, compact_header=False)


def _centred(flowable, width):
    return columns([[flowable]], [width], pad=0)


def _centered_brand(look, width):
    """Mark above, name, address and GSTIN centred below it."""
    items = []
    if look.logo:
        from io import BytesIO
        from reportlab.lib.utils import ImageReader
        iw, ih = ImageReader(BytesIO(look.logo)).getSize()
        sc = min(110 / iw, 36 / ih)
        items.append(_CentreLogo(look.logo, iw * sc, ih * sc))
    else:
        items.append(_Mono(look))
    items += [gap(4), P(look.name, look, 'Helvetica-Bold', 10, look.text, 1)]
    for ln in (look.address, f'GSTIN {look.gstin}' if look.gstin else ''):
        if ln:
            items.append(P(ln, look, 'Helvetica', 8, INK, 1))
    return columns([items], [width], pad=0)


class _CentreLogo(_F):
    def __init__(self, data, w, h):
        super().__init__()
        self.data, self.w, self.h, self.aw = data, w, h, w

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.h

    def draw(self):
        from io import BytesIO
        from reportlab.lib.utils import ImageReader
        self.canv.drawImage(ImageReader(BytesIO(self.data)), (self.aw - self.w) / 2, 0, width=self.w, height=self.h, mask='auto')


class _Mono(_F):
    """The brand initial in a circle, used when no logo is uploaded."""

    def __init__(self, look, size=30):
        super().__init__()
        self.look, self.s = look, size
        self.hAlign = 'CENTER'

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.s

    def draw(self):
        c, s = self.canv, self.s
        c.translate((self.aw - s) / 2, 0)
        c.setStrokeColor(self.look.colour)
        c.setLineWidth(1.2)
        c.setFillColor(WHITE)
        c.circle(s / 2, s / 2, s / 2 - 1, stroke=1, fill=1)
        c.setFillColor(self.look.text)
        c.setFont('Times-Bold', s * 0.6)
        c.drawCentredString(s / 2, s * 0.27, (self.look.name[:1] or 'S').upper())


def _receipt_b(d, look):
    def deco(c, doc):
        c.setStrokeColor(look.colour)
        c.setLineWidth(1.6)
        c.rect(26, 26, PAGE_W - 52, 841.89 - 52, stroke=1, fill=0)
        c.setLineWidth(0.6)
        c.rect(34, 34, PAGE_W - 68, 841.89 - 68, stroke=1, fill=0)
    centre = lambda t, f, s, col=INK, lead=None: P(t, look, f, s, col, 1, leading=lead)
    bank = [centre(look.bank, 'Helvetica', 8.5, MUTED)] if look.bank else []
    story = [_centered_brand(look, CW - 40), gap(30), _centred(CheckMark(look.colour), CW - 40), gap(24),
             centre('Payment received', 'Times-Roman', 38, INK, 44), gap(22),
             P(f"{look.name} acknowledges receipt of {rs(d['amount_paise'])} from {d.get('client_name') or '-'} on "
               f"{pretty_date(d.get('receipt_date'))}, received into {d.get('deposit_account') or '-'}.", look, 'Times-Roman', 14, INK, 1, leading=20),
             gap(22), grid([['Receipt', 'Against invoice', 'Received into', 'TDS withheld'],
                            [d['reference'], d['invoice_number'], d.get('deposit_account') or '-', num(d.get('tds_paise') or 0)]],
                           [105, 115, 140, 115], look, ['l', 'l', 'l', 'r'], row_pad=9), gap(16),
             centre(f"Invoice total {rs(d['invoice_total_paise'])}   /   Balance due {rs(d['invoice_balance_paise'])}", 'Helvetica-Bold', 11, look.text),
             gap(6), *bank, gap(26), sign_right(look, company=True)]
    return build_pdf(story, look, d['reference'], f"Receipt {d['reference']}", left=MARGIN + 20, right=MARGIN + 20, top_first=70, top_later=70,
                     bottom=80, deco_all=deco, footer=True, compact_header=False)


# ================================================================== credit note
def credit_note(d, look):
    return _two(d, look, _credit_a, _credit_b)


def _credit_gst(d, word, sign):
    """The GST rows of a credit note: CGST and SGST when it was split in half (v88), otherwise one GST row."""
    if d.get('cgst_paise') is not None and d.get('sgst_paise') is not None:
        return [(f'CGST {word}', sign + num(d['cgst_paise'])), (f'SGST {word}', sign + num(d['sgst_paise']))]
    return [(f'GST {word}', sign + num(d['tax_paise']))]


def _credit_effect(d, look):
    rows = []
    if d.get('invoice_total_paise') is not None:
        rows.append(('Invoice total', num(d['invoice_total_paise'])))
    if d.get('balance_before_paise') is not None:
        rows += [('Balance due before this credit', num(d['balance_before_paise'])), ('Balance due after this credit', num(d['balance_after_paise']))]
    return [Label('Effect on the invoice', look.text), gap(6), kv_list(rows, look, 280)] if rows else []


def _credit_line(d):
    """What the credit does: a note on an invoice lowers that invoice; one with no invoice credits the client's account."""
    if d.get('invoice_number'):
        return 'This credit reduces the amount payable on the invoice named above.'
    return "This credit lowers the balance on the client's account and can be set against a later invoice."


def _credit_a(d, look):
    story = [columns([[BrandHeader(look, 'outline', width=CW - 150), gap(26), _title(look, 'Credit note')],
                      [gap(40), _no(look, d['note_number'], 15, 2)]], [CW - 150, 150]), gap(14),
             columns([_party(look, 'Credit to', d.get('client_name'), f"GSTIN {d['client_gstin']}" if d.get('client_gstin') else ''),
                      field(look, 'Issued', pretty_date(d['note_date']), size=11)], [CW * 0.62, CW * 0.38]), gap(14)]
    inv_sub = f"dated {pretty_date(d['invoice_date'])}" if d.get('invoice_date') else ''
    tiles = columns([[box([Label('Original invoice', look.text), gap(4), P(d.get('invoice_number') or '-', look, 'Courier-Bold', 19, look.text), P(inv_sub, look, size=8.5, color=MUTED)], 215, fill=look.t1)],
                     [gap(16), P('>', look, 'Helvetica-Bold', 22, look.text, 1)],
                     [box([Label('Credit issued', look.on_colour), gap(4), P(d['note_number'], look, 'Courier-Bold', 19, look.on_colour), P(' ', look, size=8.5)], 215, fill=look.colour)]],
                    [220, CW - 440, 220])
    story += [tiles, gap(18), Label('Reason for credit', look.text), gap(6), P(d.get('reason') or '-', look, 'Times-Roman', 17, INK, leading=23), gap(10), Rule(look.colour, 1)]
    story += [gap(8), totals([('Taxable value credited', num(d['taxable_paise'])), *_credit_gst(d, 'credited', ''),
                              ('Total credited', rs(d['total_paise']), 'rule')], look, 250), *_total_in_words(d['total_paise'], look),
              gap(14), *_credit_effect(d, look), gap(14), P(_credit_line(d), look, 'Helvetica-Oblique', 9, MUTED)]
    return build_pdf(story, look, d['note_number'], f"Credit note {d['note_number']}")


def _credit_b(d, look):
    def deco(c, doc):
        c.setFillColor(look.colour)
        c.rect(0, 0, 26, 841.89, stroke=0, fill=1)
    left = 60
    story = [BrandHeader(look, 'fill', width=CW - 20), gap(26), _title(look, 'Credit note', 'Helvetica-Bold'), gap(2),
             _no(look, f"{d['note_number']}  /  {pretty_date(d['note_date']).upper()}"), gap(6), Rule(look.colour, 1.2), gap(8),
             columns([_party(look, 'Client', d.get('client_name'), f"GSTIN {d['client_gstin']}" if d.get('client_gstin') else ''),
                      [Label('Linked invoice'), gap(3), P(d.get('invoice_number') or '-', look, 'Courier-Bold', 12),
                       P(f"dated {pretty_date(d['invoice_date'])}" if d.get('invoice_date') else '', look, size=8.5, color=MUTED)]], [(CW - 20) * 0.6, (CW - 20) * 0.4]),
             gap(18), Label('Adjustment to invoice', look.text), gap(8),
             kv_list([('Taxable value reduction', '-' + num(d['taxable_paise'])), *_credit_gst(d, 'reduction', '-')], look, CW - 20), gap(8),
             box([columns([[Label('Invoice adjustment', look.text), gap(8)], [P('- ' + rs(d['total_paise']), look, 'Courier-Bold', 22, look.text, 2)]],
                          [(CW - 60) * 0.4, (CW - 60) * 0.6])], CW - 20, fill=look.t1, pad=(16, 12)),
             *_total_in_words(d['total_paise'], look),
             gap(14), P(d.get('reason') or '-', look, 'Helvetica', 10.5, INK, leading=15), gap(12),
             P(_credit_line(d), look, 'Helvetica-Oblique', 9, MUTED)]   # internal journal and ticket numbers stay off the client's copy
    return build_pdf(story, look, d['note_number'], f"Credit note {d['note_number']}", left=left, deco_all=deco)


# ================================================================== supplier bill
def bill(d, look, history=None):
    return _two(d, look, _bill_a, _bill_b, history)


def _bill_facts(d):
    net, owed = int(d['amount_paise']), int(d['owed_paise'])
    status = document_status(net, owed, d.get('due_date'), reversed_=bool(d.get('reversed')))
    gst = sum(int(d.get(k) or 0) for k in ('cgst_paise', 'sgst_paise', 'igst_paise'))
    return net, owed, status, gst, int(d['taxable_paise']) + gst


def _bill_tax_rows(d):
    rows = [('Taxable subtotal', num(d['taxable_paise']))]
    for label, key in (('Input CGST', 'cgst_paise'), ('Input SGST', 'sgst_paise'), ('Input IGST', 'igst_paise')):
        if d.get(key):
            rows.append((label, num(d[key])))
    return rows


def _bill_a(d, look, history):
    net, owed, status, gst, gross = _bill_facts(d)
    story = [columns([[BrandHeader(look, 'outline', width=CW - 200), gap(24), _title(look, 'Supplier bill')],
                      [gap(34), _no(look, d['invoice_number'], 15, 2), gap(6), Badge(status, 'RIGHT')]], [CW - 200, 200]), gap(14),
             columns([_party(look, 'Supplier', d.get('vendor_name'), ' '.join(x for x in (f"GSTIN {d['vendor_gstin']}" if d.get('vendor_gstin') else '',
                                                                                         f"PAN {d['vendor_pan']}" if d.get('vendor_pan') else '') if x)),
                      field(look, 'Payment terms', f"Net {d['payment_terms_days']} days", size=10.5),
                      field(look, 'Bill date / due', f"{pretty_date(d['bill_date'])} / {pretty_date(d['due_date'])}", size=9.5)],
                     [CW * 0.5, CW * 0.2, CW * 0.3]), gap(14)]
    tw = (CW - 30) / 3
    tile = lambda k, v: box([Label(k, look.text), gap(6), P(str(v), look, 'Courier-Bold', 15, look.text)], tw, fill=look.t1, pad=(12, 10))
    story += [columns([[tile('Purchase order', d.get('po_number') or '-')], [tile('Supplier invoice no.', d['invoice_number'])],
                       [tile('Approval ticket', d.get('ticket_id') or '-')]], [tw + 15, tw + 15, tw]), gap(16), Label('Bill lines', look.text), gap(6)]
    rows = [['Account', 'Project', 'Description', 'Taxable', 'Gross']]
    for ln in d.get('lines') or []:
        rows.append([ln['account'], ln.get('project') or '-', ln.get('description') or '', num(ln['amount_paise']), num(ln['amount_paise'] + ln['tax_paise'])])
    story += [grid(rows, [118, 92, 135, 82, 88], look, ['l', 'l', 'l', 'r', 'r'], head_fill=look.t1), _lines_note(look), gap(14)]
    tot = _bill_tax_rows(d) + [('Gross (including input GST)', num(gross), 'strong')]
    if d.get('tds_paise'):
        tot.append((f"TDS withheld, {tds_words(d.get('tds_section') or '194C', d.get('bill_date'))}", '-' + num(d['tds_paise'])))
    tot.append(('Net payable to supplier', num(net), 'rule'))
    tot += _settled(history, net, owed)
    left = _payments_list(history, look, 215 if not _tall(history) else CW)
    if d.get('po_total_paise') is not None:
        before = int(d.get('po_billed_before_paise') or 0)
        left = [Label('Matching check', look.text), gap(6),
                kv_list([('PO value', rs(d['po_total_paise'])), ('Billed before this bill', rs(before)), ('This bill (taxable)', rs(d['taxable_paise'])),
                         ('Within the PO', 'Yes' if before + int(d['taxable_paise']) <= int(d['po_total_paise']) else 'No - over the PO')], look, 215),
                gap(10), *left]
    story += _beside(left, [totals(tot, look, 270)], CW - 280, 280, _tall(history))
    story += [gap(8), box([columns([[P('BALANCE PAYABLE', look, 'Helvetica-Bold', 10, look.on_colour)], [P(rs(owed), look, 'Helvetica-Bold', 17, look.on_colour, 2)]],
                                   [CW * 0.4, CW * 0.6 - 32])], CW, fill=look.colour, pad=(16, 10)),
              gap(10), P(f"Posted in StudioOS journal #{d.get('journal_id') or '-'} (approval ticket #{d.get('ticket_id') or '-'}).", look, 'Helvetica-Oblique', 8, MUTED)]
    return build_pdf(story, look, d['invoice_number'], f"Supplier bill {d['invoice_number']}")


def _bill_b(d, look, history):
    net, owed, status, gst, gross = _bill_facts(d)
    pw = 168

    def deco_all(c, doc):
        c.setFillColor(look.t1)
        c.rect(0, 0, pw, 841.89, stroke=0, fill=1)

    def deco_first(c, doc):
        top = 841.89
        c.setFillColor(look.text)
        c.setFont('Helvetica-Bold', 8)
        c.drawString(24, top - 62, 'PAYABLES')
        c.setFont('Courier-Bold', 17)
        c.drawString(24, top - 88, str(d['invoice_number'])[:14])
        y = top - 128
        for k, v in (('Supplier', d.get('vendor_name')), ('Payment terms', f"Net {d['payment_terms_days']} days"), ('Bill date', pretty_date(d['bill_date'])),
                     ('Due date', pretty_date(d['due_date'])), ('Linked order', d.get('po_number') or '-'), ('Journal', d.get('journal_id') or '-'),
                     ('Approval ticket', d.get('ticket_id') or '-')):
            c.setFillColor(look.text)
            c.setFont('Helvetica-Bold', 8)
            c.drawString(24, y, k.upper())
            c.setFillColor(INK)
            c.setFont('Helvetica-Bold', 10)
            text = str(v)
            while len(text) > 2 and c.stringWidth(text, 'Helvetica-Bold', 10) > pw - 40:
                text = text[:-2]
            c.drawString(24, y - 14, text)
            y -= 42
        c.setFillColor(look.text)
        c.setFont('Helvetica-Bold', 8.5)
        c.drawString(24, 110, look.name[:24])
        c.setFillColor(MUTED)
        c.setFont('Helvetica', 8)
        for i, t in enumerate((look.address[:30], f'GSTIN {look.gstin}' if look.gstin else '')):
            c.drawString(24, 98 - i * 11, t)
    story = [columns([[_title(look, 'Supplier bill')], [Badge(status, 'RIGHT')]], [CW - 168 - 32 - 110, 110]), gap(20),
             Label('Expense coding', look.text), gap(4), Rule(look.colour, 1, space=2)]
    for ln in d.get('lines') or []:
        code, _, name = ln['account'].partition(' ')
        story += [columns([[P(code, look, 'Courier-Bold', 11, look.text)], [P(name or ln['account'], look, 'Helvetica-Bold', 11)],
                           [P(num(ln['amount_paise']), look, 'Helvetica-Bold', 11, INK, 2)]], [46, CW - 168 - 32 - 46 - 90, 90]),
                  P(f"{ln.get('project') or '-'}   (GST {num(ln['tax_paise'])})", look, 'Helvetica', 8.5, MUTED), Rule(look.colour, 0.6, space=5)]
    tot = _bill_tax_rows(d)
    if d.get('tds_paise'):
        tot.append((f"TDS withheld, {tds_words(d.get('tds_section') or '194C', d.get('bill_date'))}", '-' + num(d['tds_paise'])))
    tot.append(('Net payable', num(net), 'rule'))
    tot += _settled(history, net, owed)
    tot.append(('Balance payable', rs(owed), 'strong'))
    story += [gap(16), Label('Amounts in INR', look.text), gap(6), totals(tot, look, CW - 168 - 32),
              gap(10), *([columns([_payments_list(history, look, CW - 168 - 32)], [CW - 168 - 32])] if history is not None else [])]
    return build_pdf(story, look, d['invoice_number'], f"Supplier bill {d['invoice_number']}", left=pw + 32, top_first=70, top_later=64,
                     deco_all=deco_all, deco_first=deco_first, compact_header=False)


# ================================================================== purchase order
def purchase_order(d, look):
    return _two(d, look, _po_a, _po_b)


def _po_lines(d):
    return [(i, ln['item'], ln.get('description') or '', ln['qty'], ln['unit_rate_paise'], ln['line_total_paise']) for i, ln in enumerate(d.get('lines') or [], 1)]


def _po_totals(d, look, kind=''):
    return [totals([('Order value before GST', rs(d['amount_paise']), 'rule')], look, 250), gap(6),
            P('GST is extra, at the rate on your tax invoice.', look, size=8.5, color=MUTED, align=2)]


def _po_approval(d, look):
    inner = [Label('Approved', INK), gap(2), signature(look, width=CW - 28)]
    return keep([gap(18), box(inner, CW, stroke=LINE)])


def _po_a(d, look):
    story = [BrandHeader(look, 'fill'), gap(26),
             columns([[P('PURCHASE ORDER', look, 'Helvetica-Bold', 25, INK, leading=30)],
                      [box([P(d['po_number'], look, 'Courier-Bold', 15, look.text, 1)], 140, fill=look.t1, pad=(8, 8))]], [CW - 150, 150]), gap(16)]
    bw = (CW - 18) / 2
    left = box([Label('Order from', look.text), gap(4), P(d.get('vendor_name') or '-', look, 'Helvetica-Bold', 12), P(d.get('vendor_address') or '', look, size=9, color=MUTED),
                P(f"GSTIN {d['vendor_gstin']}" if d.get('vendor_gstin') else '', look, size=9, color=MUTED)], bw, fill=look.t1)
    right = box([Label('Project and delivery', look.text), gap(4), P(d.get('project_name') or '-', look, 'Helvetica-Bold', 12),
                 P(f"Deliver to: {d['deliver_to']}" if d.get('deliver_to') else '', look, size=9, color=MUTED),
                 P(f"Order date: {pretty_date(d['order_date'])}" if d.get('order_date') else f"Status: {(d.get('status') or '').title()}", look, size=9, color=MUTED)],
                bw, fill=look.t1)
    story += [columns([[left], [right]], [bw + 18, bw]), gap(16)]
    rows = [['No.', 'Description', 'Qty', 'Rate', 'Amount']]
    for i, item, desc, q, r, tot in _po_lines(d):
        rows.append([f'{i:02d}', f'{item}  -  {desc}' if desc else item, str(q), num(r), num(tot)])
    story += [grid(rows, [34, 265, 50, 80, 86], look, ['l', 'l', 'r', 'r', 'r'], bold_last=True, row_pad=7), _lines_note(look), gap(12)]
    terms = [Label('Terms', look.text), gap(4), P(d['terms'], look, size=8.5, color=MUTED)] if d.get('terms') else []
    story.append(columns([terms, _po_totals(d, look)], [CW - 260, 260]))
    story += [_po_approval(d, look)]
    return build_pdf(story, look, d['po_number'], f"Purchase order {d['po_number']}")


def _po_b(d, look):
    def deco(c, doc):
        c.setFillColor(look.colour)
        c.rect(0, 841.89 - 10, PAGE_W, 10, stroke=0, fill=1)
    story = [BrandHeader(look, 'outline'), gap(22),
             columns([[P('Purchase order', look, 'Helvetica-Bold', 28, INK, leading=32)], [_no(look, d['po_number'], 16, 2)]], [CW - 160, 160]),
             Rule(look.colour, 1.4, space=4), gap(10),
             columns([field(look, 'Project', d.get('project_name') or '-', size=14),
                      field(look, 'Supplier', d.get('vendor_name') or '-', size=14, sub=f"GSTIN {d['vendor_gstin']}" if d.get('vendor_gstin') else None)],
                     [CW * 0.45, CW * 0.55]), gap(16)]
    said = [x for x in (f"Order date: {pretty_date(d['order_date'])}" if d.get('order_date') else '', f"Deliver to: {d['deliver_to']}" if d.get('deliver_to') else '', d.get('terms') or '') if x]
    if said:
        story += [P(x, look, size=9.5, color=MUTED) for x in said] + [gap(12)]
    for i, item, desc, q, r, tot in _po_lines(d):
        left = [columns([[P(f'{i:02d}', look, 'Courier-Bold', 11, look.text)], [P(item, look, 'Helvetica-Bold', 14, INK, leading=18), P(desc, look, size=9.5, color=MUTED)]],
                        [30, 260])]
        mid = [Label('Qty'), gap(2), P(str(q), look, 'Courier-Bold', 30, look.text, leading=34)]
        right = [P(num(tot), look, 'Helvetica-Bold', 12, INK, 2), P(f'{num(r)} / unit', look, size=8.5, color=MUTED, align=2)]
        row = Table([[left, mid, right]], colWidths=[330, 85, CW - 415])
        row.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.9, look.colour), ('LINEAFTER', (0, 0), (0, 0), 0.9, look.colour), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                                 ('LEFTPADDING', (0, 0), (-1, -1), 14), ('RIGHTPADDING', (0, 0), (-1, -1), 12), ('TOPPADDING', (0, 0), (-1, -1), 10),
                                 ('BOTTOMPADDING', (0, 0), (-1, -1), 10)]))
        story += [keep([row]), gap(12)]
    story += [gap(4), *_po_totals(d, look), keep([gap(14), box([columns([[Label('Approved')],
                                                                    [P('All amounts in INR', look, size=8.5, color=MUTED, align=2)]], [CW * 0.5 - 14, CW * 0.5 - 14]),
                                                          gap(8), signature(look, 'Prepared by', 'Authorised signatory', CW - 28)], CW, stroke=LINE)])]
    return build_pdf(story, look, d['po_number'], f"Purchase order {d['po_number']}", deco_all=deco)


# ================================================================== payment voucher and remittance advice
def _band(look, items, height):
    t = Table([[items]], colWidths=[CW], rowHeights=[height])
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return t


def _band_deco(look, height):
    def deco(c, doc):
        c.setFillColor(look.colour)
        c.rect(0, 841.89 - height, PAGE_W, height, stroke=0, fill=1)
    return deco


def voucher(d, look):
    onc = look.on_colour
    band = _band(look, [BrandHeader(look, 'outline', dark=True, width=CW) if look.on_colour == WHITE else BrandHeader(look, 'outline', width=CW), gap(44),
                        columns([[P('Payment voucher', look, 'Helvetica-Bold', 28, onc, leading=32)], [gap(14), P(d['reference'], look, 'Courier-Bold', 13, onc, 2)]],
                                [CW * 0.62, CW * 0.38])], 128)
    story = [band, gap(46)]
    for k, v in (('Payee', d.get('vendor_name') or '-'), ('Paid on', pretty_date(d.get('payment_date'))), ('Paid through', d.get('paid_through') or '-'),
                 ('Payment reference', d['reference']), ('Against bill', d.get('invoice_number') or '-')):
        story += [columns([[Label(k, look.text)], [P(v, look, 'Helvetica-Bold', 11.5)]], [170, CW - 170]), Rule(LINE, 0.5, space=7)]
    rows = []
    if d.get('bill_total_paise') is not None:
        rows = [('Bill total', num(d['bill_total_paise'])), ('This payment', num(d['amount_paise'])), ('Balance on bill', rs(d['bill_balance_paise']))]
    else:
        rows = [('This payment', rs(d['amount_paise']))]
    kinds = ['', '', 'rule'] if len(rows) == 3 else ['strong']
    story += [gap(10), totals([(a, b, k) for (a, b), k in zip(rows, kinds)], look, 260)]
    bw = (CW - 18) / 2
    tile = lambda k, v: box([Label(k, look.text), gap(6), P(str(v), look, 'Courier-Bold', 18, look.text)], bw, fill=look.t1)
    story += [gap(16), columns([[tile('Journal entry', d.get('journal_id') or '-')], [tile('Approval ticket', d.get('ticket_id') or '-')]], [bw + 18, bw]),
              keep([gap(10), signature(look, 'Prepared by', 'Approved by')])]
    return build_pdf(story, look, d['reference'], f"Payment voucher {d['reference']}", top_first=40, deco_first=_band_deco(look, 168))


def remittance(d, look):
    story = [columns([[BrandHeader(look, 'outline', width=CW - 150)], [P(pretty_date(d.get('payment_date')), look, 'Times-Roman', 11, MUTED, 2)]], [CW - 150, 150]),
             Rule(look.colour, 1, space=6), gap(40), _title(look, 'Remittance advice', size=32), gap(2),
             P(f"Payment reference  /  {d['reference']}", look, 'Courier-Bold', 10.5, look.text), gap(28),
             P(f"To {d.get('vendor_name') or 'the supplier'},", look, 'Times-Roman', 14, INK, leading=20), gap(8),
             P(f"We have sent {rs(d['amount_paise'])} through {d.get('paid_through') or '-'} on {pretty_date(d.get('payment_date'))}. "
               f"Payment reference {d['reference']}. It is applied to the bill below.", look, 'Times-Roman', 13, INK, leading=19), gap(20)]
    rows = [['Your bill', 'Bill date', 'Bill amount', 'Paid now', 'Remaining'],
            [d.get('invoice_number') or '-', pretty_date(d['bill_date']) if d.get('bill_date') else '-', num(d['bill_total_paise']) if d.get('bill_total_paise') is not None else '-',
             num(d['amount_paise']), num(d['bill_balance_paise']) if d.get('bill_balance_paise') is not None else '-']]
    story += [grid(rows, [110, 100, 100, 100, 105], look, ['l', 'l', 'r', 'r', 'r'], head_fill=look.t1, row_pad=9), gap(10),
              P('Please tell us if this does not match your records.', look, 'Times-Italic', 11.5, MUTED), gap(60),
              P('Accounts team', look, 'Times-Roman', 16, look.text), P(look.name, look, 'Helvetica-Bold', 10.5),
              P('  |  '.join(x for x in (look.address, look.contact) if x), look, size=8.5, color=MUTED)]
    return build_pdf(story, look, d['reference'], f"Remittance advice {d['reference']}")


# ================================================================== quotation
def quote(d, look):
    if look.design == 'b' and d.get('note'):
        return _quote_b(d, look)
    return _quote_a(d, look)


def _milli(ln) -> int:
    """A line's quantity in thousandths, whether it came as 3, 2.5 or the stored quantity_milli (v88)."""
    if ln.get('quantity_milli'):
        return int(ln['quantity_milli'])
    return parse_quantity(ln.get('quantity'), 'Quantity')


def _qty(ln) -> str:
    return qty_text(_milli(ln))


def _quote_lines(d):
    out = []
    for ln in d.get('lines') or []:
        taxable = ln.get('taxable_paise') or line_value(_milli(ln), ln['rate_paise'], ln.get('discount_bps'), ln.get('list_rate_paise'))
        out.append((ln, taxable, max(0, ln['line_total_paise'] - taxable)))
    return out


def _quote_rate(ln) -> str:
    """The rate the client pays and, where one was given, the discount it came from, so nothing on the line is hidden."""
    if ln.get('discount_bps') and ln.get('list_rate_paise'):
        return f"{_qty(ln)} x Rs. {num(ln['list_rate_paise'])}, less {ln['discount_bps'] / 100:g}%"
    return f"{_qty(ln)} x Rs. {num(ln['rate_paise'])}"


def _quote_gst(ln) -> str:
    return f"GST {ln['tax_rate_bps'] / 100:g}%" if ln.get('tax_rate_bps') is not None else ''


def _quote_a(d, look):
    onc = look.on_colour
    band = _band(look, [BrandHeader(look, 'outline', dark=look.on_colour == WHITE, width=CW), gap(30), P('Service quotation', look, 'Helvetica-Bold', 28, onc, leading=32), gap(10),
                        columns([[P(f"{d['project_name'] + '  /  ' if d.get('project_name') else ''}{d['quote_number']} Rev {d['version']}", look, size=12, color=onc)],
                                 [P(f"VALID UNTIL {pretty_date(d['valid_until']).upper()}", look, 'Helvetica-Bold', 9.5, onc, 2)]], [CW * 0.6, CW * 0.4])], 156)
    story = [band, gap(34), Label(f"Prepared for  {d.get('client_name') or '-'}", look.text), gap(3),
             P(f"{'GSTIN ' + d['client_gstin'] + '   /   ' if d.get('client_gstin') else ''}Quote date {pretty_date(d['quote_date'])}", look, size=8.5, color=MUTED), gap(6),
             *([Badge('ACCEPTED'), gap(6)] if d.get('accepted') else []), gap(8)]
    items = _quote_lines(d)
    for i, (ln, taxable, gst) in enumerate(items, 1):
        sub = '   /   '.join(x for x in (_quote_rate(ln), _quote_gst(ln), f"SAC {ln['sac_hsn']}" if ln.get('sac_hsn') else '') if x)
        row = Table([[P(f'{i:02d}', look, 'Courier-Bold', 24, look.text), [P(ln['description'], look, 'Helvetica-Bold', 13), P(sub, look, size=9, color=MUTED)],
                      P(num(taxable), look, 'Helvetica-Bold', 14, look.text, 2)]], colWidths=[66, CW - 206, 124])
        row.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), look.t1), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (0, 0), 16),
                                 ('RIGHTPADDING', (-1, 0), (-1, 0), 16), ('TOPPADDING', (0, 0), (-1, -1), 12), ('BOTTOMPADDING', (0, 0), (-1, -1), 12)]))
        story += [keep([row]), gap(10)]
    story += [gap(2), totals([('Fees before tax', num(d['subtotal_paise']), 'strong'), ('GST', num(d['tax_paise']))], look, 260), gap(6),
              box([columns([[P('TOTAL QUOTATION', look, 'Helvetica-Bold', 10, onc)], [P(rs(d['total_paise']), look, 'Helvetica-Bold', 18, onc, 2)]], [CW * 0.4, CW * 0.6 - 32])],
                  CW, fill=look.colour, pad=(16, 12))]
    story += _total_in_words(d['total_paise'], look)
    if d.get('note'):
        story += [gap(12), Label('Notes', look.text), gap(3), P(d['note'], look, size=9)]
    if d.get('schedule'):
        story += [gap(14), Label('Payment schedule', look.text), gap(6),
                  grid([['Milestone', 'Share', 'Amount incl. GST']] + [[m, f'{pc}%', num(a)] for m, pc, a in d['schedule']], [215, 80, 220], look, ['l', 'r', 'r'], head_fill=look.t1)]
    story += [gap(16), keep([_acceptance(look)])]
    return build_pdf(story, look, f"{d['quote_number']} Rev {d['version']}", f"Quotation {d['quote_number']}", top_first=40, deco_first=_band_deco(look, 196))


def _quote_b(d, look):
    story = [columns([[BrandHeader(look, 'outline', width=CW - 190)], [P(f"QUOTATION {d['quote_number']} / REV {d['version']}", look, 'Helvetica-Bold', 9, look.text, 2)]],
                     [CW - 190, 190]), Rule(look.colour, 1, space=6), gap(50),
             P(d.get('project_name') or 'Quotation', look, 'Times-Roman', 44, INK, leading=50), gap(10),
             P(f"Prepared for {d.get('client_name') or '-'}   /   Valid until {pretty_date(d['valid_until'])}", look, size=9.5, color=MUTED), gap(6),
             *([Badge('ACCEPTED'), gap(6)] if d.get('accepted') else []), gap(20),
             Label('Scope of work', look.text), gap(6), P(d['note'], look, 'Times-Roman', 16, INK, leading=22), gap(8), Rule(look.colour, 0.9, space=4), gap(10)]
    rows = [(f"{ln['description']}   ({', '.join(x for x in (_quote_rate(ln), _quote_gst(ln)) if x)})", num(taxable)) for ln, taxable, _ in _quote_lines(d)] + [('GST', num(d['tax_paise']))]
    story += [kv_list(rows, look, CW), gap(4), Rule(look.colour, 0.9, space=4), gap(10),
              columns([[Label('Total quotation', look.text)], [P(rs(d['total_paise']), look, 'Times-Roman', 26, look.text, 2, leading=30)]], [CW * 0.4, CW * 0.6]),
              *_total_in_words(d['total_paise'], look), gap(20), keep([_acceptance(look)])]
    return build_pdf(story, look, f"{d['quote_number']} Rev {d['version']}", f"Quotation {d['quote_number']}")


# ================================================================== statements
def _asof(d):
    try:
        return _date.fromisoformat(str(d.get('as_of') or '')[:10])
    except ValueError:
        from .chart_of_accounts import local_today
        return local_today()


def _statement_head(look, title, number, style, who, sub, width=CW):
    return [columns([[BrandHeader(look, style, width=width - 190), gap(24), _title(look, title)], [gap(40), _no(look, number, 13, 2)]], [width - 190, 190]), gap(6),
            P(who, look, size=10.5, color=MUTED), P(sub, look, size=8.5, color=MUTED), gap(14)]


def client_statement(d, look):
    return _two(d, look, _cs_a, _cs_b)


def _cs_account(d, look):
    """For a statement asked for a period: what the client owed when it began, each item with the balance after
    it, and what the client owed at its end, like Zoho's statement of account."""
    acc = d.get('account') or {}
    period = acc.get('date_from') or acc.get('date_to')
    if not period and not acc.get('activity'):
        return []
    start = f"Opening balance on {pretty_date(acc['date_from'])}" if acc.get('date_from') else 'Opening balance'
    end = f"Closing balance on {pretty_date(acc['date_to'])}" if acc.get('date_to') else 'Closing balance'
    kinds = {'invoice': 'Invoice', 'payment': 'Payment', 'retainer_applied': 'Retainer applied', 'credit_note': 'Credit note',
             'refund': 'Refund', 'write_off': 'Written off'}
    rows = [['Date', 'Item', 'Invoiced', 'Paid or credited', 'Balance']]
    if period:
        rows.append(['', start, '', '', num(acc.get('opening_balance_paise', 0))])
    for r in acc.get('activity') or []:
        tds = int(r.get('tds_paise') or 0)       # tax the client paid to the government for the firm: not money received, so on its own line
        rows.append([pretty_date(r.get('date')), f"{kinds.get(r['kind'], r['kind'])} {r.get('reference') or ''}".strip(),
                     num(r['charge_paise']) if r['charge_paise'] else '', num(r['credit_paise'] - tds) if r['credit_paise'] else '',
                     num(r['balance_paise'] + tds)])
        if tds:
            rows.append([pretty_date(r.get('date')), 'TDS deducted by you', '', num(tds), num(r['balance_paise'])])
    rows.append(['', end, '', '', num(acc.get('closing_balance_paise', 0))])
    return [gap(16), Label('Account for this period' if period else 'How the balance was reached', look.text), gap(6),
            grid(rows, [80, 150, 95, 95, 95], look, ['l', 'l', 'r', 'r', 'r'], head_fill=look.t1, bold_last=True, row_pad=6)]


def _cs_a(d, look):
    today = _asof(d)
    client = d['client']
    story = _statement_head(look, 'Client statement', today.strftime('%b %Y').upper(), 'circle', f"{client['name']}  /  As of {pretty_date(today.isoformat())}",
                            f"GSTIN {client['gstin']}" if client.get('gstin') else '')
    held = sum(int(i.get('held_paise') or 0) for i in d.get('invoices') or [])
    story += [P(rs(d.get('receivable_paise', 0) - held), look, 'Times-Roman', 38, look.text, leading=42), Label('Due now or soon' if held else 'Open receivable', look.text),
              *([P(f"{rs(held)} more is held back as retention and is not due yet.", look, size=10, color=MUTED)] if held else []), Rule(look.colour, 1, space=5), gap(6)]
    open_inv = [i for i in d.get('invoices') or [] if i['owed_paise'] > 0]
    if not open_inv:
        story.append(P('Nothing is owed on any invoice.', look, size=10, color=MUTED))
    for inv in open_inv:
        kept = int(inv.get('held_paise') or 0)
        waiting = bool(kept) and kept >= inv['owed_paise']
        try:
            # Only the retention is left: the day to go by is the day the retention is due.
            due = _date.fromisoformat(str(inv.get('held_until') if waiting else inv.get('pay_by') or inv.get('due_date'))[:10])
        except ValueError:
            due = None
        days = (today - due).days if due else 0
        past = bool(due) and days > 0
        col = PAST_DUE if past else look.text
        tile = box([P(f"{due.day:02d}" if due else '--', look, 'Helvetica-Bold', 22, col, 1, leading=24), P(due.strftime('%b').upper() if due else '', look, 'Helvetica-Bold', 9, col, 1)],
                   60, fill=PAST_DUE_TINT if past else look.t1, pad=(4, 8))
        state = f'Retention, due {pretty_date(due.isoformat())}' if waiting and due else f'PAST DUE by {days} day{"" if days == 1 else "s"}' if past else (f'Due in {-days} days' if due else 'No due date')
        text = [P(inv['invoice_number'], look, 'Helvetica-Bold', 14), P(f"{state}  /  invoice total {num(inv['total_paise'])}", look, 'Helvetica-Bold' if past else 'Helvetica', 9.5,
                                                                         PAST_DUE if past else MUTED)]
        if kept and not waiting:
            text.append(P(f"{rs(kept)} of it is held back until {pretty_date(inv['held_until'])}", look, 'Helvetica', 9.5, MUTED))
        story += [keep([columns([[tile], text, [gap(14), P(rs(inv['owed_paise']), look, 'Helvetica-Bold', 15, INK, 2)]], [74, CW - 74 - 170, 170]), gap(10)])]
    if d.get('payments'):
        story += [Rule(LINE, 0.6), gap(8), Label('Payments received')]
        for pay in d['payments']:
            story += [gap(6), columns([[P(f"{pay['reference']}  /  {pretty_date(pay.get('receipt_date'))}  /  invoice {pay.get('invoice_number') or ''}", look, 'Helvetica-Bold', 11)],
                                       [P(rs(pay['amount_paise']), look, 'Helvetica-Bold', 12, look.text, 2),
                                        *([P(f"and {rs(pay['tds_paise'])} TDS", look, size=9.5, color=MUTED, align=2)] if pay.get('tds_paise') else [])]], [CW * 0.62, CW * 0.38])]
    if d.get('advances'):
        story += [Rule(LINE, 0.6), gap(8), Label('Unused retainer')]
        for adv in d['advances']:
            story += [gap(6), columns([[P(f"{adv['reference']}  /  received {pretty_date(adv.get('receipt_date'))}", look, 'Helvetica-Bold', 11)],
                                       [P(f"{rs(adv['remaining_paise'])} available", look, 'Helvetica-Bold', 12, look.text, 2)]], [CW * 0.55, CW * 0.45])]
    if d.get('credit_notes'):
        story += [Rule(LINE, 0.6), gap(8), Label('Credit notes not tied to an invoice')]
        for cn in d['credit_notes']:
            story += [gap(6), columns([[P(f"{cn['note_number']}  /  {pretty_date(cn.get('note_date'))}", look, 'Helvetica-Bold', 11)],
                                       [P(f"{rs(cn['total_paise'])} credit", look, 'Helvetica-Bold', 12, look.text, 2)]], [CW * 0.55, CW * 0.45])]
        story += [gap(6), columns([[P('Balance after credit notes', look, size=10.5)],
                                   [P(rs(d.get('balance_due_paise', 0)), look, 'Helvetica-Bold', 13, look.text, 2)]], [CW * 0.5, CW * 0.5])]
    story += _cs_account(d, look)
    story += [gap(14), keep([Label('How to pay', look.text), gap(4), P('Quote the invoice number as the payment reference.', look, size=9.5), *_bank_line(look)])]
    return build_pdf(story, look, f"Client statement {today.strftime('%b %Y')}", f"Statement {client['name']}")


def _cs_b(d, look):
    today = _asof(d)
    client = d['client']
    onc = look.on_colour
    band = _band(look, [BrandHeader(look, 'outline', dark=look.on_colour == WHITE, width=CW), gap(36),
                        columns([[P('Statement of account', look, 'Helvetica-Bold', 27, onc, leading=31)], [gap(10), P(f"AS OF {pretty_date(today.isoformat()).upper()}", look, 'Courier-Bold', 10.5, onc, 2)]],
                                [CW * 0.62, CW * 0.38])], 130)
    story = [band, gap(34), *_party(look, 'Client', client['name'], f"GSTIN {client['gstin']}" if client.get('gstin') else '', size=13), gap(16), Label('Invoices', look.text), gap(6)]
    invs = d.get('invoices') or []
    # A reversed invoice stays on the statement, marked, so a 0.00 still owed is not read as an invoice the client paid.
    held = sum(int(i.get('held_paise') or 0) for i in invs)
    rows = [['Invoice', 'Issued', 'Due', 'Total', 'Still owed']] + [[i['invoice_number'], pretty_date(i.get('invoice_date')), pretty_date(i.get('pay_by') or i.get('due_date')), num(i['total_paise']),
                                                                    'Reversed' if i.get('reversed') else num(i['owed_paise'])] for i in invs]
    story += [grid(rows, [95, 85, 85, 125, 125], look, ['l', 'l', 'l', 'r', 'r'], head_fill=look.t1, bold_last=True, row_pad=7) if invs else P('No invoices recorded.', look, size=9.5, color=MUTED), gap(8),
              *([columns([[P('Held back as retention, not due yet', look, size=10.5)], [P(rs(held), look, 'Helvetica', 11, look.text, 2)]], [CW * 0.5, CW * 0.5])] if held else []),
              columns([[P('Due now or soon' if held else 'Total open receivable', look, size=10.5)], [P(rs(d.get('receivable_paise', 0) - held), look, 'Helvetica-Bold', 13, look.text, 2)]], [CW * 0.5, CW * 0.5])]
    if d.get('payments'):
        story += [gap(16), Label('Payments received', look.text), gap(6),
                  grid([['Reference', 'Date', 'Invoice', 'Received', 'TDS you deducted']] + [[p['reference'], pretty_date(p.get('receipt_date')), p.get('invoice_number') or '',
                                                                       num(p['amount_paise']), num(p['tds_paise']) if p.get('tds_paise') else ''] for p in d['payments']],
                       [125, 85, 105, 100, 100], look, ['l', 'l', 'l', 'r', 'r'], head_fill=look.t1, bold_last=False, row_pad=7)]
    if d.get('advances'):
        story += [gap(16), Label('Retainers', look.text), gap(6),
                  grid([['Reference', 'Received', 'Original', 'Still available']] + [[a['reference'], pretty_date(a.get('receipt_date')), num(a['amount_paise']), num(a['remaining_paise'])] for a in d['advances']],
                       [120, 130, 130, 135], look, ['l', 'l', 'r', 'r'], head_fill=look.t1, bold_last=True, row_pad=7)]
    if d.get('credit_notes'):
        story += [gap(16), Label('Credit notes not tied to an invoice', look.text), gap(6),
                  grid([['Credit note', 'Date', 'Amount']] + [[c['note_number'], pretty_date(c.get('note_date')), num(c['total_paise'])] for c in d['credit_notes']],
                       [170, 170, 175], look, ['l', 'l', 'r'], head_fill=look.t1, bold_last=True, row_pad=7), gap(8),
                  columns([[P('Balance after credit notes', look, size=10.5)], [P(rs(d.get('balance_due_paise', 0)), look, 'Helvetica-Bold', 13, look.text, 2)]], [CW * 0.5, CW * 0.5])]
    story += _cs_account(d, look)
    story += [gap(16), P('Please quote the reference for any account queries.', look, size=9.5, color=MUTED), *_bank_line(look)]
    return build_pdf(story, look, f"Statement {today.strftime('%b %Y')}", f"Statement {client['name']}", top_first=40, deco_first=_band_deco(look, 170))


def _owed_or_reversed(bill):
    """A reversed bill owes nothing because it was undone, not paid, so the statement says Reversed."""
    return '(Reversed)' if bill.get('reversed') else num(bill.get('owed_paise', 0))


def vendor_statement(d, look):
    return _two(d, look, _vs_a, _vs_b)


def _vs_account(d, look):
    """For a supplier statement asked for a period: what was owed when it began, each bill, payment and credit with
    the balance after it, and what was owed at its end, like Zoho's statement of account."""
    acc = d.get('account') or {}
    if not (acc.get('date_from') or acc.get('date_to')):
        return []
    start = f"Opening balance on {pretty_date(acc['date_from'])}" if acc.get('date_from') else 'Opening balance'
    end = f"Closing balance on {pretty_date(acc['date_to'])}" if acc.get('date_to') else 'Closing balance'
    kinds = {'bill': 'Bill', 'payment': 'Payment', 'advance_applied': 'Advance applied', 'supplier_credit': 'Supplier credit'}
    rows = [['Date', 'Item', 'Billed', 'Paid or credited', 'Balance'], ['', start, '', '', num(acc.get('opening_balance_paise', 0))]]
    rows += [[pretty_date(r.get('date')), f"{kinds.get(r['kind'], r['kind'])} {r.get('reference') or ''}".strip(),
              num(r['charge_paise']) if r['charge_paise'] else '', num(r['credit_paise']) if r['credit_paise'] else '',
              num(r['balance_paise'])] for r in acc.get('activity') or []]
    rows.append(['', end, '', '', num(acc.get('closing_balance_paise', 0))])
    return [gap(16), Label('Account for this period', look.text), gap(6),
            grid(rows, [80, 150, 95, 95, 95], look, ['l', 'l', 'r', 'r', 'r'], head_fill=look.t1, bold_last=True, row_pad=6)]


def _ageing(d):
    a = d.get('ageing') or {}
    return [('Not due', a.get('not_due', 0)), ('1-30', a.get('current', 0)), ('31-60', a.get('days_31_60', 0)),
            ('61-90', a.get('days_61_90', 0)), ('91+', a.get('over_90', 0))]


def _vs_ids(d):
    party = d['party']
    return party, ' '.join(x for x in (f"GSTIN {party['gstin']}" if party.get('gstin') else '', f"PAN {party['pan']}" if party.get('pan') else '') if x)


def _vs_a(d, look):
    today = _asof(d)
    party, ids = _vs_ids(d)
    story = _statement_head(look, 'Supplier statement', today.strftime('%b %Y').upper(), 'fill', f"{party['name']}  /  As of {pretty_date(today.isoformat())}", ids)
    ageing = _ageing(d)
    biggest = max([a for _, a in ageing] + [1])
    bars = Table([[P(k, look, 'Helvetica-Bold', 8.5), BarCell(a / biggest, look.colour, 120), P(num(a), look, 'Helvetica-Bold', 9, INK, 2)] for k, a in ageing],
                 colWidths=[40, 130, 80])
    bars.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, 0), (-1, -1), 3),
                              ('BOTTOMPADDING', (0, 0), (-1, -1), 3), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    story += [columns([[Label('Total owed', look.text), gap(6), P(rs(d.get('owed_paise', 0)), look, 'Times-Roman', 32, look.text, leading=36),
                        P(f"Unused advance: {rs(d.get('unallocated_advance_paise', 0))}", look, size=9, color=MUTED)],
                       [Label('Ageing of outstanding amounts (days)', look.text), gap(6), bars]], [CW - 270, 270]), gap(18), Label('Open bills', look.text), gap(6)]
    bills = d.get('bills') or []
    story += [grid([['Bill', 'Due', 'Amount', 'Paid', 'Still owed']] + [[b.get('invoice_number'), pretty_date(b.get('due_date')), num(b.get('amount_paise', 0)), num(b.get('paid_paise', 0)),
                                                                         _owed_or_reversed(b)] for b in bills], [120, 90, 105, 100, 100], look, ['l', 'l', 'r', 'r', 'r'],
                   head_fill=look.t1, bold_last=True, row_pad=7) if bills else P('No bills recorded.', look, size=9.5, color=MUTED), gap(16), Label('Recent payments', look.text), gap(6)]
    pays = d.get('payments') or []
    story += [grid([['Reference', 'Date', 'Method', 'Amount']] + [[p.get('reference'), pretty_date(p.get('payment_date')), str(p.get('kind') or 'bank').title(), num(p.get('amount_paise', 0))] for p in pays],
                   [150, 110, 130, 125], look, ['l', 'l', 'l', 'r'], head_fill=look.t1, bold_last=True, row_pad=7) if pays else P('No payments recorded.', look, size=9.5, color=MUTED)]
    story += _vs_account(d, look)
    return build_pdf(story, look, f"Supplier statement {today.strftime('%b %Y')}", f"Statement {party['name']}")


def _vs_b(d, look):
    today = _asof(d)
    party, ids = _vs_ids(d)
    story = [columns([[BrandHeader(look, 'outline', width=CW - 190)], [_no(look, today.strftime('%b %Y').upper(), 12, 2)]], [CW - 190, 190]), gap(20),
             _title(look, 'Supplier reconciliation', 'Helvetica-Bold', 27), P(f"{party['name']}  /  As of {pretty_date(today.isoformat())}", look, size=10.5, color=MUTED),
             P(ids, look, size=8.5, color=MUTED), Rule(look.colour, 1.2, space=5), gap(8)]
    bills, pays = d.get('bills') or [], d.get('payments') or []
    lw, rw = 245, CW - 245 - 20
    lt = grid([['Bill', 'Amount', 'Paid', 'Owed']] + [[b.get('invoice_number'), num(b.get('amount_paise', 0)), num(b.get('paid_paise', 0)), _owed_or_reversed(b)] for b in bills],
              [70, 62, 55, 58], look, ['l', 'r', 'r', 'r'], head_fill=look.t1, bold_last=True, size=8.5, row_pad=7) if bills else P('No bills recorded.', look, size=9.5, color=MUTED)
    rt = grid([['Payment', 'Date', 'Amount']] + [[p.get('reference'), pretty_date(p.get('payment_date')), num(p.get('amount_paise', 0))] for p in pays],
              [78, 80, rw - 158], look, ['l', 'l', 'r'], head_fill=look.t1, bold_last=True, size=8.5, row_pad=7) if pays else P('No payments recorded.', look, size=9.5, color=MUTED)
    if max(len(bills), len(pays)) > 8:     # too long for two columns: stack the lists
        lt = grid([['Bill', 'Amount', 'Paid', 'Owed']] + [[b.get('invoice_number'), num(b.get('amount_paise', 0)), num(b.get('paid_paise', 0)), _owed_or_reversed(b)] for b in bills],
                  [195, 110, 105, 105], look, ['l', 'r', 'r', 'r'], head_fill=look.t1, bold_last=True, size=8.5, row_pad=7) if bills else lt
        rt = grid([['Payment', 'Date', 'Amount']] + [[p.get('reference'), pretty_date(p.get('payment_date')), num(p.get('amount_paise', 0))] for p in pays],
                  [195, 150, 170], look, ['l', 'l', 'r'], head_fill=look.t1, bold_last=True, size=8.5, row_pad=7) if pays else rt
        story += [Label('Open bills', look.text), gap(6), lt, gap(14), Label('Recent payments', look.text), gap(6), rt, gap(20)]
    else:
        story += [columns([[Label('Open bills', look.text), gap(6), lt], [Label('Recent payments', look.text), gap(6), rt]], [lw + 20, rw]), gap(20)]
    story += [ Label('Balance by days past due', look.text), gap(6),
              columns([[P(k, look, 'Helvetica-Bold', 9), gap(4), P(num(a), look, 'Helvetica-Bold', 13)] for k, a in _ageing(d)], [CW / 5] * 5), gap(16),
              box([columns([[P('TOTAL OWED', look, 'Helvetica-Bold', 9, look.text)], [P(rs(d.get('owed_paise', 0)), look, 'Helvetica-Bold', 20, look.text, 2)]], [CW * 0.4, CW * 0.6 - 32])],
                  CW, fill=look.t1, pad=(16, 12)), gap(10),
              P(f"Unused advance: {rs(d.get('unallocated_advance_paise', 0))}.  Please check each payment against your own records.", look, size=9.5, color=MUTED)]
    story += _vs_account(d, look)
    return build_pdf(story, look, f"Supplier statement {today.strftime('%b %Y')}", f"Statement {party['name']}")
