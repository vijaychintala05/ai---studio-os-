"""Shared building blocks for the PDF designs (version 2): header, labels, tables, totals, badges and the page builder.

The designs themselves live in pdf_designs.py. Visual reference:
StudioOS_PDF_Designs_v2.pdf. Rules every design follows (see the design system page of that reference):
- one accent colour from the Settings brand colour; tints are 10% and 20% of it; status colours are fixed;
- ReportLab built-in fonts only (Times-Roman, Courier-Bold, Helvetica); nothing below 8 pt;
- money in Indian grouping with two decimals; footer line, document number and "Page n of N" on every page;
- decoration (bands, side panels, borders) is drawn by the page callbacks so it repeats on every page that needs it.
Imported lazily (reportlab is only loaded when a PDF is made).
"""
from __future__ import annotations

from io import BytesIO
from xml.sax.saxutils import escape as xe

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as _canvas
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, Image, KeepTogether, NextPageTemplate, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)

from .pdf_templates import STATUS_COLOURS

A5 = (419.53, 595.27)
MARGIN = 40
PAGE_W = A4[0]
CW = PAGE_W - 2 * MARGIN
INK = colors.HexColor('#17211C')
MUTED = colors.HexColor('#55645C')
LINE = colors.HexColor('#C9D3CD')
PAST_DUE = colors.HexColor('#8B1F1F')
PAST_DUE_TINT = colors.HexColor('#F4E4E1')
WHITE = colors.white


def mix(c, other, t):
    """t is the share of `other` (0 to 1)."""
    return colors.Color(c.red * (1 - t) + other.red * t, c.green * (1 - t) + other.green * t, c.blue * (1 - t) + other.blue * t)


def fs(look, size: float) -> float:
    """Font size after the Compact style: larger text shrinks about 12%, nothing goes below 8 pt."""
    if size <= 8:
        return size
    return max(8.0, round(size * (0.88 if look.compact else 1.0), 1))


def P(text, look, font='Helvetica', size=9.5, color=None, align=0, leading=None, markup=False, space_after=0):
    """A paragraph. Text is escaped unless `markup` is True. align: 0 left, 1 centre, 2 right."""
    size = fs(look, size)
    style = ParagraphStyle('p', fontName=font, fontSize=size, leading=leading or round(size * 1.3, 1),
                           textColor=color or INK, alignment=align, spaceAfter=space_after)
    return Paragraph(text if markup else xe(str(text)), style)


def gap(h):
    return Spacer(1, h)


class Label(Flowable):
    """Small capital label with letter-spacing, in muted or brand colour."""

    def __init__(self, text, color=MUTED, align='l'):
        super().__init__()
        self.text, self.color, self.align = str(text).upper(), color, align
        self.aw = 0

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, 11

    def draw(self):
        w = stringWidth(self.text, 'Helvetica-Bold', 8) + 0.7 * len(self.text)
        x = 0 if self.align == 'l' else (self.aw - w if self.align == 'r' else (self.aw - w) / 2)
        t = self.canv.beginText(x, 2)
        t.setFont('Helvetica-Bold', 8)
        t.setFillColor(self.color)
        t.setCharSpace(0.7)
        t.textOut(self.text)
        self.canv.drawText(t)


class Rule(Flowable):
    def __init__(self, color=LINE, thickness=0.6, dash=None, space=4):
        super().__init__()
        self.color, self.thickness, self.dash, self.space = color, thickness, dash, space
        self.aw = 0

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.space * 2

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.thickness)
        if self.dash:
            self.canv.setDash(*self.dash)
        self.canv.line(0, self.space, self.aw, self.space)
        self.canv.setDash()


class Badge(Flowable):
    """Status badge. hAlign is 'LEFT' or 'RIGHT'."""

    def __init__(self, text, hAlign='LEFT'):
        super().__init__()
        self.text = text
        self.hAlign = hAlign
        self.colour = colors.HexColor(STATUS_COLOURS.get(text, '#475569'))
        self.w = stringWidth(text, 'Helvetica-Bold', 8.5) + 0.7 * len(text) + 14
        self.aw = self.w

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, 17

    def draw(self):
        x0 = {'RIGHT': self.aw - self.w, 'CENTER': (self.aw - self.w) / 2}.get(self.hAlign, 0)
        self.canv.translate(x0, 0)
        self.canv.setFillColor(self.colour)
        self.canv.rect(0, 0, self.w, 17, stroke=0, fill=1)
        t = self.canv.beginText(7, 5)
        t.setFont('Helvetica-Bold', 8.5)
        t.setFillColor(WHITE)
        t.setCharSpace(0.7)
        t.textOut(self.text)
        self.canv.drawText(t)


class BarCell(Flowable):
    """A horizontal bar (ageing chart) filling `fraction` of `width`."""

    def __init__(self, fraction, color, width=130, height=11):
        super().__init__()
        self.fraction, self.color, self.w, self.h = max(0.0, min(1.0, fraction)), color, width, height

    def wrap(self, aw, ah):
        return self.w, self.h

    def draw(self):
        self.canv.setFillColor(self.color)
        if self.fraction > 0:
            self.canv.rect(0, 0, self.w * self.fraction, self.h, stroke=0, fill=1)
        else:
            self.canv.setStrokeColor(LINE)
            self.canv.line(0, 0, 0, self.h)


class CheckMark(Flowable):
    """A tick inside a circle (payment certificate)."""

    def __init__(self, color, size=64):
        super().__init__()
        self.color, self.s = color, size
        self.hAlign = 'CENTER'

    def wrap(self, aw, ah):
        self.aw = aw
        return aw, self.s

    def draw(self):
        c, s = self.canv, self.s
        c.translate((self.aw - s) / 2, 0)
        c.setStrokeColor(self.color)
        c.setLineWidth(2)
        c.circle(s / 2, s / 2, s / 2 - 1, stroke=1, fill=0)
        c.setLineWidth(3.2)
        c.lines([(s * 0.30, s * 0.50, s * 0.45, s * 0.34), (s * 0.45, s * 0.34, s * 0.72, s * 0.68)])


class BrandHeader(Flowable):
    """Logo (or monogram) with the printed name, address, contact and GSTIN. style: fill, outline, circle. dark: on a coloured band."""

    def __init__(self, look, style='fill', dark=False, width=CW, centre=False):
        super().__init__()
        self.look, self.style, self.dark, self.w, self.centre = look, style, dark, width, centre
        self.h = 34
        self.logo = None
        if look.logo:
            iw, ih = ImageReader(BytesIO(look.logo)).getSize()
            sc = min(120 / iw, 34 / ih)
            self.logo = (look.logo, iw * sc, ih * sc)

    def wrap(self, aw, ah):
        return self.w, self.h

    def _mark(self, c, x, size=30):
        look = self.look
        col = WHITE if self.dark else look.colour
        fg = WHITE if self.dark else (look.on_colour if self.style == 'fill' else look.colour)
        if self.style == 'fill' and not self.dark:
            c.setFillColor(col)
            c.rect(x, 2, size, size, stroke=0, fill=1)
        elif self.style == 'circle':
            c.setStrokeColor(col)
            c.setLineWidth(1.2)
            c.setFillColor(WHITE)
            c.circle(x + size / 2, 2 + size / 2, size / 2, stroke=1, fill=0 if self.dark else 1)
        else:
            c.setStrokeColor(col)
            c.setLineWidth(1.2)
            c.rect(x, 2, size, size, stroke=1, fill=0)
        c.setFillColor(fg)
        c.setFont('Times-Bold', size * 0.62)
        c.drawCentredString(x + size / 2, 2 + size * 0.28, (self.look.name[:1] or 'S').upper())

    def draw(self):
        c, look = self.canv, self.look
        x = 0
        if self.logo:
            data, lw, lh = self.logo
            c.drawImage(ImageReader(BytesIO(data)), 0, 2 + (30 - lh) / 2, width=lw, height=lh, mask='auto')
            x = lw + 10
        else:
            self._mark(c, 0)
            x = 40
        name_col = WHITE if self.dark else look.text
        small = WHITE if self.dark else INK
        room = self.w - x

        def fit(text, font, size):
            while text and stringWidth(text, font, size) > room:
                text = text[:-2]
            return text
        c.setFillColor(name_col)
        c.setFont('Helvetica-Bold', 9.5)
        c.drawString(x, 24, fit(look.name, 'Helvetica-Bold', 9.5))
        c.setFillColor(small)
        c.setFont('Helvetica', 8)
        line2 = '  |  '.join(s for s in (look.address, look.contact) if s)
        if line2:
            c.drawString(x, 13, fit(line2, 'Helvetica', 8))
        if look.gstin:
            c.drawString(x, 3, f'GSTIN {look.gstin}')


def box(content, width, fill=None, stroke=None, pad=(14, 10), lw=0.8):
    """Content inside a tinted and/or outlined box."""
    t = Table([[content]], colWidths=[width])
    style = [('LEFTPADDING', (0, 0), (-1, -1), pad[0]), ('RIGHTPADDING', (0, 0), (-1, -1), pad[0]),
             ('TOPPADDING', (0, 0), (-1, -1), pad[1]), ('BOTTOMPADDING', (0, 0), (-1, -1), pad[1]), ('VALIGN', (0, 0), (-1, -1), 'TOP')]
    if fill is not None:
        style.append(('BACKGROUND', (0, 0), (-1, -1), fill))
    if stroke is not None:
        style.append(('BOX', (0, 0), (-1, -1), lw, stroke))
    t.setStyle(TableStyle(style))
    return t


def columns(cells, widths, valign='TOP', pad=0):
    """Side-by-side blocks with no borders."""
    t = Table([cells], colWidths=widths)
    t.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), valign), ('LEFTPADDING', (0, 0), (-1, -1), pad), ('RIGHTPADDING', (0, 0), (-1, -1), pad),
                           ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return t


def field(look, label, value, color=None, size=11, font='Helvetica-Bold', sub=None):
    """A label over a value (and an optional small line under it)."""
    items = [Label(label), gap(3), P(value, look, font, size, color)]
    if sub:
        items.append(P(sub, look, 'Helvetica', 8.5, MUTED))
    return items


def grid(rows, widths, look, aligns=None, head_fill=None, bold_last=False, size=9, zebra=False, row_pad=5):
    """A table whose first row is the header. Cells are text (wrapped) or flowables. aligns: 'l' or 'r' per column."""
    n = len(widths)
    aligns = aligns or ['l'] * n
    head_fill = head_fill if head_fill is not None else look.t2
    pad = max(3, row_pad - (2 if look.compact else 0))
    data = []
    for ri, row in enumerate(rows):
        out = []
        for ci, cell in enumerate(row):
            if isinstance(cell, Flowable) or isinstance(cell, (Table, Paragraph)):
                out.append(cell)
                continue
            bold = ri == 0 or (bold_last and ci == n - 1)
            out.append(P(cell, look, 'Helvetica-Bold' if bold else 'Helvetica', 8.5 if ri == 0 else size, INK, 2 if aligns[ci] == 'r' else 0))
        data.append(out)
    t = Table(data, colWidths=widths, repeatRows=1)
    style = [('BACKGROUND', (0, 0), (-1, 0), head_fill), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
             ('LINEBELOW', (0, 1), (-1, -1), 0.5, LINE), ('LEFTPADDING', (0, 0), (-1, -1), 6), ('RIGHTPADDING', (0, 0), (-1, -1), 6),
             ('TOPPADDING', (0, 0), (-1, -1), pad), ('BOTTOMPADDING', (0, 0), (-1, -1), pad)]
    if zebra:
        style += [('ROWBACKGROUNDS', (0, 1), (-1, -1), [WHITE, mix(look.colour, WHITE, 0.96)])]
    t.setStyle(TableStyle(style))
    return t


def totals(rows, look, width=250):
    """Right-hand totals. rows: (key, value[, kind]) with kind '' | 'strong' | 'rule' | 'bar'. A 'bar' row is filled with the accent."""
    data, style = [], [('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                       ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]
    for i, row in enumerate(rows):
        k, v = row[0], row[1]
        kind = row[2] if len(row) > 2 else ''
        strong = kind in ('strong', 'bar')
        col = look.on_colour if kind == 'bar' else INK
        data.append([P(k, look, 'Helvetica-Bold' if strong else 'Helvetica', 10.5 if kind == 'bar' else 9.5, col),
                     P(v, look, 'Helvetica-Bold', 12 if kind == 'bar' else (10.5 if strong else 9.5), col, 2)])
        if kind == 'rule':
            style.append(('LINEABOVE', (0, i), (-1, i), 0.8, look.colour))
        if kind == 'bar':
            style += [('BACKGROUND', (0, i), (-1, i), look.colour), ('LEFTPADDING', (0, i), (0, i), 10), ('RIGHTPADDING', (1, i), (1, i), 10),
                      ('TOPPADDING', (0, i), (-1, i), 8), ('BOTTOMPADDING', (0, i), (-1, i), 8)]
    t = Table(data, colWidths=[width * 0.58, width * 0.42], hAlign='RIGHT')
    t.setStyle(TableStyle(style))
    return t


def kv_list(rows, look, width, key_col=None):
    """Plain label/value pairs (left value right-aligned), for lists of payments and similar."""
    data = [[P(k, look, 'Helvetica', 9.5), P(v, look, 'Helvetica-Bold', 9.5, INK, 2)] for k, v in rows]
    t = Table(data, colWidths=[width * 0.62, width * 0.38])
    t.setStyle(TableStyle([('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 2), ('BOTTOMPADDING', (0, 0), (-1, -1), 2), ('VALIGN', (0, 0), (-1, -1), 'MIDDLE')]))
    return t


def signature(look, left='Prepared by', right='Authorised signatory', width=CW, gap_h=44):
    """Two signature lines."""
    half = width / 2 - 20
    cells = [[P('', look), P('', look)], [P(left, look, 'Helvetica', 8.5, MUTED), P(right, look, 'Helvetica', 8.5, MUTED)]]
    t = Table(cells, colWidths=[half + 20, half + 20], rowHeights=[gap_h, 14])
    t.setStyle(TableStyle([('LINEABOVE', (0, 1), (0, 1), 0.7, INK), ('LINEABOVE', (1, 1), (1, 1), 0.7, INK),
                           ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (0, -1), 24), ('RIGHTPADDING', (1, 0), (1, -1), 0),
                           ('TOPPADDING', (0, 1), (-1, 1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 0)]))
    return t


def sign_right(look, text='Authorised signatory', company=True):
    """A right-hand signature line with 'For <company>' above it."""
    items = []
    if company:
        items.append([P(f'For {look.name}', look, 'Helvetica', 9, INK, 2)])
    items += [[P('', look)], [P(text, look, 'Helvetica', 8.5, MUTED, 2)]]
    t = Table(items, colWidths=[190], hAlign='RIGHT', rowHeights=[None] * (1 if company else 0) + [40, 14])
    r = len(items) - 1
    t.setStyle(TableStyle([('LINEABOVE', (0, r), (0, r), 0.7, INK), ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                           ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 0), ('TOPPADDING', (0, r), (0, r), 3)]))
    return t


class _NumberedCanvas(_canvas.Canvas):
    """Draws 'Page n of N' (and the footer line) once the page count is known."""

    footer_text = ''
    doc_no = ''
    show_footer = True
    footer_x = (MARGIN, PAGE_W - MARGIN)
    footer_y = 52

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self._footer(total)
            super().showPage()
        super().save()

    def _footer(self, total):
        if not self.show_footer:
            return
        left, right = self.footer_x
        y = self.footer_y
        self.setStrokeColor(LINE)
        self.setLineWidth(0.5)
        self.line(left, y, right, y)
        self.setFillColor(MUTED)
        self.setFont('Helvetica', 8)
        if self.footer_text:
            text = self.footer_text
            while text and stringWidth(text, 'Helvetica', 8) > (right - left) * 0.62:
                text = text[:-2]
            self.drawString(left, y - 14, text)
        self.drawRightString(right, y - 14, f'{self.doc_no}   |   Page {self._pageNumber} of {total}'.strip(' |'))


def build_pdf(story, look, doc_no, title, *, pagesize=A4, left=MARGIN, right=MARGIN, top_first=MARGIN, top_later=64, bottom=70,
              deco_first=None, deco_all=None, footer=True, compact_header=True):
    """Build a PDF. Decoration callbacks take (canvas, doc). deco_all draws on every page (side panels, borders); deco_first only on page 1."""
    buf = BytesIO()
    w, h = pagesize

    class Canvas(_NumberedCanvas):
        footer_text = look.footer if footer else ''
        footer_x = (left, w - right)
        show_footer = footer

    Canvas.doc_no = doc_no if footer else ''

    def first(c, doc):
        c.saveState()
        if deco_all:
            deco_all(c, doc)
        if deco_first:
            deco_first(c, doc)
        c.restoreState()

    def later(c, doc):
        c.saveState()
        if deco_all:
            deco_all(c, doc)
        if compact_header:
            c.setFillColor(look.text)
            c.setFont('Helvetica-Bold', 9)
            c.drawString(left, h - 38, look.name[:60])
            c.setFillColor(MUTED)
            c.setFont('Courier-Bold', 9)
            c.drawRightString(w - right, h - 38, doc_no)
            c.setStrokeColor(LINE)
            c.setLineWidth(0.5)
            c.line(left, h - 46, w - right, h - 46)
        c.restoreState()

    doc = BaseDocTemplate(buf, pagesize=pagesize, title=title[:120], author=look.name[:120], leftMargin=left, rightMargin=right,
                          topMargin=top_first, bottomMargin=bottom)
    f1 = Frame(left, bottom, w - left - right, h - top_first - bottom, id='f1', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    f2 = Frame(left, bottom, w - left - right, h - top_later - bottom, id='f2', leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    doc.addPageTemplates([PageTemplate(id='first', frames=[f1], onPage=first), PageTemplate(id='later', frames=[f2], onPage=later)])
    doc.build([NextPageTemplate('later'), *story], canvasmaker=Canvas)
    return buf.getvalue()


def keep(items):
    return KeepTogether(items)
