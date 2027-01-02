"""How a supplier is treated for GST on a bill (plan 18.1), taken from its tax profile.

The newest registration entry that has begun by the bill date wins (the contact's tax profile, recorded by an approved
change); with none, the contact's own GST treatment field. A registered supplier may charge GST. A composition supplier
may not (it issues a bill of supply). An unregistered or overseas supplier cannot either, and some purchases from them
fall under reverse charge, where the buyer pays the tax and claims it back in the same return."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import Party
from .period_models import PartyTaxProfile

RCM_KINDS = {
    'gta_unregistered': 'Goods transport agency (5%)',
    'legal_advocate': 'Legal services from an advocate (18%)',
    'import_of_services': 'Import of services (18%)',
    'commercial_rent_unreg': 'Commercial rent from an unregistered landlord (18%)',
}


def _normal(value: str) -> str:
    v = (value or '').strip().lower()
    if 'compos' in v:
        return 'composition'
    if v.startswith('unreg') or v in ('consumer', 'none'):
        return 'unregistered'
    if 'overseas' in v or 'sez' in v and 'unreg' in v:
        return 'overseas'
    return 'regular'


def supplier_treatment(db: Session, supplier_id: int, on_date: str | None = None) -> dict:
    party = db.get(Party, supplier_id)
    if party is None:
        raise ValueError('Supplier not found.')
    q = select(PartyTaxProfile).where(PartyTaxProfile.party_id == supplier_id)
    if on_date:
        q = q.where(PartyTaxProfile.effective_from <= on_date)
    row = db.scalars(q.order_by(PartyTaxProfile.effective_from.desc(), PartyTaxProfile.id.desc()).limit(1)).first()
    reg = _normal(row.registration_type if row is not None and row.registration_type else party.gst_treatment)
    can = reg == 'regular'
    note = {'regular': 'Registered supplier: the bill can carry GST and the credit can be claimed.',
            'composition': 'Composition supplier: it cannot charge GST, so enter the bill without GST. No credit can be claimed.',
            'unregistered': 'Unregistered supplier: it cannot charge GST. Some purchases from it (such as transport or rent) are under reverse charge: choose the kind under Reverse charge.',
            'overseas': 'Overseas supplier: no GST on the bill. Import of services is under reverse charge: choose it under Reverse charge.'}[reg]
    return {'supplier_id': supplier_id, 'registration': reg, 'can_charge_gst': can, 'reverse_charge_possible': reg in ('unregistered', 'overseas'),
            'note': note, 'reverse_charge_kinds': [{'key': k, 'label': v} for k, v in RCM_KINDS.items()]}
