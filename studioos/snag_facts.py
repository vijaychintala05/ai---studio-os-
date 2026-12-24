"""What Site work keeps beside a snag (place, trade, contractor, steps), for reports, chat lookups and the AI's data copy.

A snag is one `work_issue` record; `site_snags` holds the rest (sitework_models). Nothing here writes, and every caller passes
only records or projects the person may already see."""
from __future__ import annotations

import re

from sqlalchemy import select

from .db import Party, User
from .sitework_models import SiteSnag, SiteSnagEvent
from .work_models import ProjectArea

SNAG = 'work_issue'
# Read-only report fields of a snag. 'virtual': not inside the record's own data, so the database cannot filter or index them.
REPORT_FIELDS = tuple({'name': n, 'type': 'text', 'meaning': m, 'virtual': True}
                      for n, m in (('place', 'Place'), ('trade', 'Trade'), ('contractor', 'Contractor')))
COPY_COLUMNS = (('place', 'Where it is: zone and room, then any typed words'), ('trade', 'Trade'),
                ('contractor', 'Contractor who has to fix it'), ('site_detail', 'What the person on site wrote'),
                ('fixed_by', 'Who fixed it'), ('fixed_on', 'When it was fixed'), ('checked_by', 'Who checked the fix'),
                ('checked_on', 'When the fix was checked'), ('sent_back_reason', 'Why it was last sent back or reopened'))


def facts(db, record_ids=None) -> dict:
    """{record id: values} for snags made or worked on through Site work. A snag saved another way has none."""
    query = select(SiteSnag)
    events = select(SiteSnagEvent).order_by(SiteSnagEvent.id)
    if record_ids is not None:
        ids = set(record_ids) or {-1}
        query, events = query.where(SiteSnag.record_id.in_(ids)), events.where(SiteSnagEvent.record_id.in_(ids))
    sides = db.scalars(query).all()
    back = {}
    for e in db.scalars(events):
        if e.step in ('sent_back', 'reopened'):
            back[e.record_id] = e.note
        elif e.step == 'verified':
            back.pop(e.record_id, None)
    parties = {s.contractor_id for s in sides if s.contractor_id}
    names = dict(db.execute(select(Party.id, Party.name).where(Party.id.in_(parties or {-1}))).all())
    people = {u.id: u.display_name or u.username for u in db.scalars(select(User))}
    day = lambda at: at.isoformat() if at else None  # noqa: E731
    return {s.record_id: {'place': s.place or None, 'trade': s.trade or None, 'contractor': names.get(s.contractor_id),
                          'contractor_id': s.contractor_id, 'site_detail': s.detail or None,
                          'fixed_by': people.get(s.fixed_by), 'fixed_on': day(s.fixed_at),
                          'checked_by': people.get(s.verified_by), 'checked_on': day(s.verified_at),
                          'sent_back_reason': back.get(s.record_id) or None} for s in sides}


def known_values(db, allowed_projects) -> dict:
    """The places, trades and contractors a question can name, from the projects the person may see (None: all of them)."""
    areas = select(ProjectArea).where(ProjectArea.archived.is_(False))
    snags = select(SiteSnag)
    if allowed_projects is not None:
        ids = set(allowed_projects) or {-1}
        areas, snags = areas.where(ProjectArea.project_id.in_(ids)), snags.where(SiteSnag.project_id.in_(ids))
    place, trade, parties = set(), set(), set()
    for a in db.scalars(areas):
        if a.kind == 'room':
            place |= {a.name, a.zone}
        elif a.kind == 'trade':
            trade.add(a.name)
    for s in db.scalars(snags):
        place |= set(re.split(r'\s*(?:,|/)\s*', s.place or ''))
        trade.add(s.trade)
        if s.contractor_id:
            parties.add(s.contractor_id)
    contractor = set(db.scalars(select(Party.name).where(Party.id.in_(parties or {-1}))))
    return {key: sorted(v for v in values if v) for key, values in
            (('place', place), ('trade', trade), ('contractor', contractor))}
