"""The firm-wide values every screen shares, from one place: the studio's time zone and today's date in it, the GST
rates, the TDS sections, the due-soon window, the project stages, the default payment terms, which task statuses
mean finished and the task priorities. Screens read these from GET /api/studio-facts
instead of keeping their own copies, so a change on the server reaches every form at once."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from .db import User
from .security import current_user

router = APIRouter(prefix='/api/studio-facts', tags=['Studio facts'])


def studio_facts() -> dict:
    from .books_details import DEFAULT_PAYMENT_TERMS_DAYS, DUE_SOON_DAYS
    from .form_field_defs import REGISTRY
    from .form_fields import PRIORITIES, PROJECT_TYPES
    from .work_rules_core import CLOSED_TASK_STATUSES, TASK_PRIORITIES
    from .project_budget import PROJECT_STAGES
    from .tax_engine import DEFAULT_GST_RATE_BPS, GST_RATES_BPS, TDS_SECTIONS
    from .time_rules import studio_today, studio_zone
    from .trade_list import firm_trades
    lists = {'project_types': list(PROJECT_TYPES), 'priorities': list(PRIORITIES)}
    return {
        'time_zone': getattr(studio_zone(), 'key', 'Asia/Kolkata'),
        'today': studio_today().isoformat(),
        'gst_rates_bps': list(GST_RATES_BPS),
        'default_gst_rate_bps': DEFAULT_GST_RATE_BPS,
        'tds_sections': [{'code': code, 'label': label, 'rate': rate} for code, label, rate in TDS_SECTIONS],
        'due_soon_days': DUE_SOON_DAYS,
        'project_stages': list(PROJECT_STAGES),
        'default_payment_terms_days': DEFAULT_PAYMENT_TERMS_DAYS,
        'closed_task_statuses': list(CLOSED_TASK_STATUSES),
        'task_priorities': list(TASK_PRIORITIES),
        'project_types': list(PROJECT_TYPES),
        'firm_trades': firm_trades(None),     # the firm's trade list, suggested in every trade box
        # Every create-form field the screens draw, from the one registry: {form: {key: {label, kind, max, required, options}}}.
        'form_fields': {form: {name: {'label': row['label'], 'kind': row['kind'], 'max': row['max'],
                                      'required': row['required'], 'options': lists.get(row['options'])}
                               for row in rows for name in {row['key'], row['ticket_key']}}   # a ticket may call it by another key
                        for form, rows in REGISTRY.items()},
    }


@router.get('')
def read_studio_facts(_user: User = Depends(current_user)):
    return studio_facts()
