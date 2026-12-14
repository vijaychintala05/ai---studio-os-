"""The firm-wide values every screen shares, from one place: the studio's time zone and today's date in it, the GST
rates, the TDS sections, the due-soon window and the project stages. Screens read these from GET /api/studio-facts
instead of keeping their own copies, so a change on the server reaches every form at once."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .db import User
from .security import current_user

router = APIRouter(prefix='/api/studio-facts', tags=['Studio facts'])


def studio_facts() -> dict:
    from .books_details import DUE_SOON_DAYS
    from .project_budget import PROJECT_STAGES
    from .tax_engine import GST_RATES_BPS, TDS_SECTIONS
    from .time_rules import studio_today, studio_zone
    return {
        'time_zone': getattr(studio_zone(), 'key', 'Asia/Kolkata'),
        'today': studio_today().isoformat(),
        'gst_rates_bps': list(GST_RATES_BPS),
        'tds_sections': [{'code': code, 'label': label, 'rate': rate} for code, label, rate in TDS_SECTIONS],
        'due_soon_days': DUE_SOON_DAYS,
        'project_stages': list(PROJECT_STAGES),
    }


@router.get('')
def read_studio_facts(_user: User = Depends(current_user)):
    return studio_facts()
