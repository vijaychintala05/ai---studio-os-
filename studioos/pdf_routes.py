"""Settings for how PDFs look (logo, brand colour, company block) and a sample preview of each layout.
Read: Admin, Manager, Accounts. Change: Admin only, with an audit entry. This is a display preference, never a business record.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from .db import User, add_audit
from .deps import get_db
from .pdf_branding import DESIGNS, STYLES, draft_brand, load_brand, save_brand
from .pdf_templates import DOCUMENT_TYPES, sample_pdf
from .security import FINANCE_WRITE, permit

ONE_DESIGN = ('payment_voucher', 'remittance_advice')    # these two have a single design

router = APIRouter(prefix='/api/settings/pdf-branding', tags=['pdf-branding'])


class PdfBrandingIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=300)
    contact: str | None = Field(default=None, max_length=160)
    footer: str | None = Field(default=None, max_length=200)
    colour: str | None = Field(default=None, max_length=7)
    logo_png_base64: str | None = Field(default=None, max_length=420_000)   # '' removes the logo
    show_payments_default: bool | None = None
    styles: dict[str, str] | None = None          # {document key: 'standard' or 'compact'}
    designs: dict[str, str] | None = None         # {document key: 'a' or 'b'}
    bank_details: str | None = Field(default=None, max_length=300)
    upi_id: str | None = Field(default=None, max_length=120)
    pay_link: str | None = Field(default=None, max_length=200)


def _public(brand: dict) -> dict:
    return {**brand, 'has_logo': bool(brand['logo_png_base64']),
            'documents': [{'key': k, 'label': label, 'about': about, 'style': brand['styles'].get(k, 'standard'),
                           'design': brand['designs'].get(k, 'a'), 'designs': 1 if k in ONE_DESIGN else 2}
                          for k, label, about in DOCUMENT_TYPES]}


@router.get('')
def get_pdf_branding(user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    return _public(load_brand(db))


@router.put('')
def save_pdf_branding(v: PdfBrandingIn, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    try:
        brand = save_brand(db, v.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    add_audit(db, 'update', 'setting', 0, 'Updated how PDFs look (logo, brand colour or company details)', actor=user.username)
    db.commit()
    return {**_public(brand), 'message': 'Saved. New PDFs will use this look.'}


@router.get('/preview.pdf')
def preview_pdf(doc: str = Query('sales_invoice', max_length=40), payments: bool = False,
                design: str | None = Query(None, max_length=1), style: str | None = Query(None, max_length=10),
                user: User = Depends(permit(*FINANCE_WRITE)), db: Session = Depends(get_db)):
    """A fictional sample of one layout in the saved look. No real record is read."""
    if (design is not None and design not in DESIGNS) or (style is not None and style not in STYLES):
        raise HTTPException(422, 'Design must be a or b, and style standard or compact.')
    try:
        pdf = sample_pdf(doc, load_brand(db), with_payments=payments, design=design, style=style)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return Response(content=pdf, media_type='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="sample-{doc}.pdf"'})


@router.post('/preview.pdf')
def preview_draft_pdf(v: PdfBrandingIn, doc: str = Query('sales_invoice', max_length=40),
                      user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    """Render one fictional sample without changing the studio's settings."""
    try:
        brand = draft_brand(db, v.model_dump(exclude_unset=True))
        pdf = sample_pdf(doc, brand, with_payments=brand['show_payments_default'])
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return Response(content=pdf, media_type='application/pdf', headers={'Cache-Control': 'no-store'})
