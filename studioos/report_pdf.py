"""One PDF renderer for every report (plan 15.4). It reads the same dict as the screen: the title, company, period and
filters at the top, then each list of rows in the result as a table. Money is shown as rupees from integer paise."""
from __future__ import annotations

from .pdf_branding import load_brand
from .pdf_kit import CW, MUTED, P, build_pdf, gap, grid
from .pdf_templates import Look, num, pretty_date

MAX_PDF_ROWS = 1500
SKIP_KEYS = {'report', 'drill', 'compare'}


def _label(key: str) -> str:
    return key.replace('_paise', '').replace('_hundredths', ' (x100)').replace('_', ' ').capitalize()


def _cell(key: str, value) -> str:
    if value is None:
        return ''
    if key.endswith('_paise') and type(value) is int:
        return num(value)
    return str(value)


def tables_of(data: dict) -> list[tuple[str, list[str], list[list[str]]]]:
    """Every list of flat rows in the result as (name, column keys, rows). Nested lists inside a row are left out."""
    out = []
    for name, value in data.items():
        if name in SKIP_KEYS:
            continue
        groups = value.items() if isinstance(value, dict) and all(isinstance(v, list) for v in value.values()) and value else [(None, value)]
        for sub, seq in groups:
            if isinstance(seq, list) and seq and all(isinstance(r, dict) for r in seq):
                cols = [k for k in seq[0] if not isinstance(seq[0][k], (list, dict))][:8]
                if cols:
                    out.append((name if sub is None else f'{name}: {sub}', cols, [[_cell(c, r.get(c)) for c in cols] for r in seq[:MAX_PDF_ROWS]]))
    return out


def render_report_pdf(db, data: dict, company: str, generated_on: str) -> bytes:
    meta = data.get('report') or {}
    look = Look(load_brand(db), company, '', 'report')
    f = meta.get('filters') or {}
    period = ' to '.join(pretty_date(x) for x in (f.get('date_from'), f.get('date_to')) if x) or 'All dates'
    story = [P(company or 'Company', look, 'Helvetica-Bold', 15, look.text), gap(2),
             P(meta.get('title') or 'Report', look, 'Helvetica-Bold', 12), gap(2),
             P(f'Period: {period}' + (f"  |  Project: {f['project_id']}" if f.get('project_id') else '') + f'  |  Generated {pretty_date(generated_on)}',
               look, size=8.5, color=MUTED), gap(10)]
    for name, cols, rows in tables_of(data):
        story += [P(_label(name), look, 'Helvetica-Bold', 10), gap(3)]
        n = len(cols)
        aligns = ['r' if c.endswith(('_paise', '_hundredths')) else 'l' for c in cols]
        story += [grid([[_label(c) for c in cols]] + rows, [CW / n] * n, look, aligns, size=7.5), gap(10)]
    scalars = [(_label(k), _cell(k, v)) for k, v in data.items() if k not in SKIP_KEYS and isinstance(v, (int, str)) and not isinstance(v, bool)]
    if scalars:
        story += [grid([['Figure', 'Value']] + [[a, b] for a, b in scalars], [CW * 0.6, CW * 0.4], look, ['l', 'r'], size=8.5)]
    title = meta.get('title') or 'Report'
    return build_pdf(story, look, title[:30], f'{title} {period}')
