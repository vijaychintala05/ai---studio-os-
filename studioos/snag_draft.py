"""A snag said in chat ("Crack in the kitchen tiles at Lake House, Sharma to fix by Friday") as the same change request the Site work
screen makes. Names are matched here on the server, against that project only. Nothing is saved: the card still has to be approved."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Party, ProjectParty, User
from .sitework_rules import _project, allowed_role, snags_ready
from .validators import day_or_none
from .work_models import ProjectArea
from .trade_list import listed

KIND = 'sitework_snag'
SEVERITIES = ('Low', 'Medium', 'High', 'Critical')


class SnagChatIn(BaseModel):
    """Something wrong on site that has to be fixed. room, trade, contractor and owner are names, as the person said them."""
    project_id: int = Field(gt=0)
    title: str = Field(min_length=2, max_length=200)
    detail: Optional[str] = Field(default=None, max_length=1800)
    severity: Optional[str] = Field(default=None, max_length=20)
    room: Optional[str] = Field(default=None, max_length=80)
    trade: Optional[str] = Field(default=None, max_length=80)
    contractor: Optional[str] = Field(default=None, max_length=200)
    owner: Optional[str] = Field(default=None, max_length=150)
    due_date: Optional[str] = Field(default=None, min_length=10, max_length=10)


def _same(text) -> str:
    return ' '.join(str(text or '').casefold().split())


def _one(said, rows, names, what):
    """The one row whose name was said: the full name, or a part of it that only one row has."""
    want = _same(said)
    exact = {row.id: row for row in rows if want in {_same(n) for n in names(row)}}
    part = {row.id: row for row in rows if any(f' {want} ' in f' {_same(n)} ' for n in names(row))}
    found = list((exact or part).values())
    if len(found) > 1:
        raise ValueError(f'More than one {what} matches that name. Ask the person which one. Nothing was saved.')
    return found[0] if found else None


def settle(db, user, payload: dict) -> dict:
    """Chat fields -> the Site work snag's own fields. ValueError says what to ask the person."""
    from .access import can_access_project
    d = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.items()}
    d = {k: v for k, v in d.items() if v not in (None, '')}
    if not allowed_role(KIND, d, user.role):
        raise ValueError('Their role cannot report a snag. Nothing was saved.')
    if not snags_ready(db):
        raise ValueError('Snags are not set up yet. The owner can add the Work pack in Records and workflows. Nothing was saved.')
    project = _project(db, user, d)
    out = {'project_id': project.id, 'title': d['title']}
    if 'severity' in d:
        level = next((s for s in SEVERITIES if s.casefold() == d['severity'].casefold()), None)
        if level is None:
            raise ValueError('How serious is it: ' + ', '.join(SEVERITIES) + '? Nothing was saved.')
        out['severity'] = level
    if 'due_date' in d:
        if day_or_none(d['due_date']) is None:
            raise ValueError('By which date should it be fixed? Nothing was saved.')
        out['due_date'] = d['due_date']
    areas = db.scalars(select(ProjectArea).where(ProjectArea.project_id == project.id, ProjectArea.archived.is_(False))).all()
    detail = d.get('detail', '')
    if 'room' in d:
        room = _one(d['room'], [a for a in areas if a.kind == 'room'], lambda a: (a.name, f'{a.zone} {a.name}'), 'room')
        out.update({'room_id': room.id} if room else {'place': d['room']})     # a place not on the list is kept as typed
    if 'trade' in d:
        trade = _one(d['trade'], [a for a in areas if a.kind == 'trade'], lambda a: (a.name,), 'trade')
        if trade:
            out['trade_id'] = trade.id
        elif listed(db, d['trade']):                                           # on the firm's list, not yet on the project
            out['trade'] = listed(db, d['trade'])
        else:                                                                  # never lost, and never stops the report
            detail = f"{detail}\nTrade: {d['trade']}".strip()
    if 'contractor' in d:
        parties = db.scalars(select(Party).join(ProjectParty, ProjectParty.party_id == Party.id).where(
            ProjectParty.project_id == project.id, ProjectParty.removed_at.is_(None), Party.deleted_at.is_(None),
            ProjectParty.role.in_(('vendor', 'contractor')))).unique().all()
        party = _one(d['contractor'], parties, lambda p: (p.name,), 'contractor')
        if party is None:
            raise ValueError('That contractor is not on this project. Ask whether to report the snag without a contractor, or to '
                             'add them to the project first. Nothing was saved.')
        out['contractor_id'] = party.id
    if 'owner' in d:
        staff = [u for u in db.scalars(select(User).where(User.active.is_(True)))
                 if allowed_role(KIND, d, u.role) and can_access_project(db, u, project.id)]
        owner = user if _same(d['owner']) in ('me', 'myself') else _one(
            d['owner'], staff, lambda u: (u.display_name or u.username, u.username), 'person')
        if owner is None:
            raise ValueError('Nobody of that name works on this project. Ask who should fix it. Nothing was saved.')
        out['owner'] = owner.id
    if detail:
        out['detail'] = detail
    return out
