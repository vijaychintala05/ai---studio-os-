"""The snag list as a PDF, to give to a contractor: a short table, or one block for each snag with its photos and the marks drawn on them.
It holds no amounts, phone numbers or client details, and StudioOS never sends it to anybody by itself."""
from __future__ import annotations

import math
import os
from io import BytesIO

from .pdf_branding import load_brand
from .pdf_kit import CW, MUTED, P, build_pdf, gap, grid, keep
from .pdf_templates import Look, pretty_date

SHOWS = {'open': 'Open snags', 'check': 'Fixed, waiting to be checked', 'done': 'Verified snags', 'all': 'All snags'}
WANTED = {'open': ('Open', 'In progress'), 'check': ('Resolved',), 'done': ('Closed',), 'all': ('Open', 'In progress', 'Resolved', 'Closed')}
MARK_COLOURS = ('#E02424', '#FFC400', '#1D6FE0')      # the same three as --mark-* in tokens.css
MAX_WITH_PHOTOS = 150
PHOTO_WIDTH = (CW - 12) / 2


def chosen(snags, show='open', contractor_id=None):
    """The snags for this list, the most pressing first. Pure, so the rule is tested without a database."""
    rank = {'Critical': 0, 'High': 1, 'Medium': 2, 'Low': 3}
    rows = [s for s in snags if s['status'] in WANTED[show] and (contractor_id is None or s['contractor_id'] == contractor_id)]
    return sorted(rows, key=lambda s: (s['due_date'] or '9999', rank.get(s['severity'], 2), s['id']))


def _small(path):
    """A photo made small enough for paper. None when the file is missing or cannot be read, so one bad photo never stops the list."""
    from PIL import Image, ImageOps
    try:
        with Image.open(path) as im:
            if im.width * im.height > 60_000_000:
                return None
            im = ImageOps.exif_transpose(im).convert('RGB')
            im.thumbnail((900, 900))
            out = BytesIO()
            im.save(out, 'JPEG', quality=78)
            return out.getvalue(), im.width, im.height
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def photo_block(data, width, high, markup, caption, look):
    """One photo with its marks drawn on top, at most `PHOTO_WIDTH` wide and 190 points high."""
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Flowable

    class Photo(Flowable):
        def __init__(self):
            super().__init__()
            scale = min(PHOTO_WIDTH / width, 190 / high)
            self.width, self.height = width * scale, high * scale

        def wrap(self, *_):
            return self.width, self.height + 14

        def draw(self):
            c = self.canv
            c.saveState()
            c.setFillColor(MUTED)
            c.setFont('Helvetica', 8)
            c.drawString(0, 2, caption)
            c.translate(0, 14)
            c.drawImage(ImageReader(BytesIO(data)), 0, 0, self.width, self.height)
            if markup:
                self.marks(c)
            c.restoreState()

        def marks(self, c):
            kx, ky = self.width / 1000, self.height / markup['height']
            clip = c.beginPath()
            clip.rect(0, 0, self.width, self.height)
            c.clipPath(clip, stroke=0, fill=0)
            c.setLineCap(1)
            c.setLineJoin(1)
            for s in markup['shapes']:
                p = [v * kx if i % 2 == 0 else self.height - v * ky for i, v in enumerate(s['p'])]
                colour = HexColor(MARK_COLOURS[s['c']])
                if s['t'] == 'text':
                    size = max(8, 44 * kx)
                    c.setFont('Helvetica-Bold', size)
                    for dx, dy in ((-.7, 0), (.7, 0), (0, -.7), (0, .7)):
                        c.setFillColor(white)
                        c.drawString(p[0] + dx, p[1] + dy, s['s'])
                    c.setFillColor(colour)
                    c.drawString(p[0], p[1], s['s'])
                    continue
                for ink, line in ((white, 3.6), (colour, 2)):
                    c.setStrokeColor(ink)
                    c.setLineWidth(line)
                    if s['t'] == 'circle':
                        c.ellipse(p[0], p[1], p[2], p[3], stroke=1, fill=0)
                    elif s['t'] == 'box':
                        c.rect(min(p[0], p[2]), min(p[1], p[3]), abs(p[2] - p[0]), abs(p[3] - p[1]), stroke=1, fill=0)
                    else:
                        path = c.beginPath()
                        path.moveTo(p[0], p[1])
                        for i in range(2, len(p), 2):
                            path.lineTo(p[i], p[i + 1])
                        if s['t'] == 'arrow':
                            turn = math.atan2(p[3] - p[1], p[2] - p[0])
                            head = min(11, math.hypot(p[2] - p[0], p[3] - p[1]) / 2)
                            for side in (.5, -.5):
                                path.moveTo(p[2], p[3])
                                path.lineTo(p[2] - head * math.cos(turn + side), p[3] - head * math.sin(turn + side))
                        c.drawPath(path, stroke=1, fill=0)
    return Photo()


def render(db, project: str, company: str, snags, *, show: str, photos: bool, contractor: str, today: str, photo_path) -> bytes:
    """`photo_path(photo id)` gives the stored file of a snag photo, or None."""
    from reportlab.platypus import Table
    look = Look(load_brand(db), company, '', 'report')
    title = f'{SHOWS[show]}: {project}'
    late = sum(1 for s in snags if s['due_date'] and s['due_date'] < today and s['status'] in WANTED['open'])
    facts = [f'{len(snags)} {"snag" if len(snags) == 1 else "snags"}', f'{late} overdue' if late else '', f'Contractor: {contractor}' if contractor else '', pretty_date(today)]
    story = [P(look.name, look, 'Helvetica-Bold', 11, look.text), gap(4), P(title, look, 'Helvetica-Bold', 16), gap(3),
             P('  |  '.join(f for f in facts if f), look, size=9, color=MUTED), gap(12)]
    if not snags:
        story.append(P('Nothing is on this list.', look, size=10))
    elif not photos:
        rows = [['No.', 'What and where', 'Contractor', 'Fix by', 'Status']]
        for s in snags:
            where = ', '.join(x for x in (s['place'], s['trade']) if x)
            rows.append([str(s['id']), f'{s["title"]}' + (f' ({where})' if where else ''), s['contractor'] or '-', pretty_date(s['due_date']) if s['due_date'] else '-', f'{s["status_word"]}, {s["severity"]}'])
        story.append(grid(rows, [CW * .08, CW * .42, CW * .2, CW * .13, CW * .17], look, size=8.5, zebra=True))
    else:
        for s in snags[:MAX_WITH_PHOTOS]:
            lines = [('Where', s['place']), ('Trade', s['trade']), ('Contractor', s['contractor']), ('Fix by', pretty_date(s['due_date']) if s['due_date'] else ''), ('Fixed by', s['fixed_by_name']), ('Checked by', s['verified_by_name'])]
            head = [P(f'{s["id"]}. {s["title"]}', look, 'Helvetica-Bold', 11), gap(2),
                    P(f'{s["status_word"]}  |  {s["severity"]}  |  ' + '  |  '.join(f'{k}: {v}' for k, v in lines if v), look, size=8.5, color=MUTED), gap(3)]
            head += [P(s['detail'], look, size=9), gap(4)] if s['detail'] else []
            head += [P('Sent back: ' + s['sent_back'], look, size=9), gap(4)] if s['sent_back'] else []
            shown = []
            for ph in _best(s['photos']):
                path = photo_path(ph['id'])
                small = _small(path) if path and os.path.isfile(path) else None
                if small:
                    shown.append(photo_block(*small, ph.get('markup'), {'before': 'Before', 'after': 'After'}.get(ph['slot'], 'Photo'), look))
            if shown:
                shown += [''] * (len(shown) % 2)
                head.append(Table([shown[i:i + 2] for i in range(0, len(shown), 2)], colWidths=[PHOTO_WIDTH + 6] * 2, hAlign='LEFT', style=[('LEFTPADDING', (0, 0), (-1, -1), 0), ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
            story += [keep(head), gap(14)]
        if len(snags) > MAX_WITH_PHOTOS:
            story.append(P(f'Only the first {MAX_WITH_PHOTOS} of {len(snags)} are shown with photos. Choose one contractor, or the short list, to see every one.', look, size=9))
    return build_pdf(story, look, 'Snag list', title)


def _best(photos):
    """Two before and two after photos at most, the newest of each, so a list stays readable."""
    before = [p for p in photos if p['slot'] != 'after'][-2:]
    return before + [p for p in photos if p['slot'] == 'after'][-2:]
