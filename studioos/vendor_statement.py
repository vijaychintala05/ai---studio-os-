"""Plain-English Vendor Statement PDF renderer using ReportLab (M2-4).
Pure formatting from already-scoped Books data. No HTML/CSS/JS enters the PDF engine.
"""
from __future__ import annotations

def render_vendor_statement_pdf(data: dict, brand: dict | None = None, gstin: str = '') -> bytes:
    """A4 Vendor Statement from party_page() output, in the saved brand."""
    from .pdf_templates import Look, render_statement
    return render_statement(data, Look(brand, data.get('company_name') or '', gstin, 'vendor_statement'))
