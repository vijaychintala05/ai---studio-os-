"""Which accounting entity ("company") a chat Books request is about.

One rule for every entity-scoped Books tool the chat uses. A tool must never guess the company and must never take it
from an earlier mention in the conversation alone. In order:

1. an explicit choice made in this request (an id, or a name that matches exactly one company);
2. the company of the project the request is about, when the person may see that project;
3. the only company, when the firm has just one;
4. otherwise ``AMBIGUOUS_ENTITY`` with the companies the person may choose from (or ``none`` when there are no companies).

A choice that is not among the person's companies is refused (``not_allowed``); it is never replaced by a guess. That
covers an id that is not theirs, a typed name that matches none of their companies, and a project whose company they may
not use. ``explicit_id=0`` or another junk value is a choice too, so it is refused, not ignored.

``resolved`` means "a company was chosen", NOT "the person may do this Books action". Callers still check the role.

Note: StudioOS has no per-person company access list today, so ``authorized_entities`` returns every company. Callers
still check the person's role for the Books action itself. If per-person company access is added, change only that one
function and every tool follows.
"""
from dataclasses import dataclass

from sqlalchemy import select

from .access import can_access_project
from .db import AccountingEntity, Project

AMBIGUOUS_ENTITY = 'AMBIGUOUS_ENTITY'


@dataclass(frozen=True)
class EntityResolution:
    entity_id: int | None
    candidates: tuple          # ((id, name), ...) the person may choose from
    reason: str                # explicit | project | single | AMBIGUOUS_ENTITY | none | not_allowed

    @property
    def resolved(self) -> bool:
        return self.entity_id is not None


def authorized_entities(db, user) -> list[tuple[int, str]]:
    """The companies this person may use, as (id, name), lowest id first."""
    rows = db.execute(select(AccountingEntity.id, AccountingEntity.name).order_by(AccountingEntity.id)).all()
    return [(int(i), str(n)) for i, n in rows]


def _project_company(db, user, project_id) -> int | None:
    if type(project_id) is not int or not can_access_project(db, user, project_id):
        return None      # an unseen project says nothing: the same answer as no project
    project = db.get(Project, project_id)
    if project is None or project.deleted_at is not None:
        return None
    return project.company_id


def resolve_entity(db, user, *, explicit_id: int | None = None, project_id: int | None = None,
                   hint: str | None = None) -> EntityResolution:
    choices = tuple(authorized_entities(db, user))
    allowed = {i for i, _ in choices}
    if not choices:
        return EntityResolution(None, (), 'none')
    if explicit_id is not None:
        if type(explicit_id) is int and explicit_id in allowed:
            return EntityResolution(explicit_id, choices, 'explicit')
        return EntityResolution(None, choices, 'not_allowed')
    wanted = ' '.join(str(hint or '').split()).casefold()
    if wanted:
        matches = [i for i, name in choices if ' '.join(name.split()).casefold() == wanted]
        if len(matches) == 1:
            return EntityResolution(matches[0], choices, 'explicit')
        return EntityResolution(None, choices, AMBIGUOUS_ENTITY if matches else 'not_allowed')
    company = _project_company(db, user, project_id)
    if company is not None:
        if company in allowed:
            return EntityResolution(company, choices, 'project')
        return EntityResolution(None, choices, 'not_allowed')    # never move a project's costs to another company
    if len(choices) == 1:
        return EntityResolution(choices[0][0], choices, 'single')
    return EntityResolution(None, choices, AMBIGUOUS_ENTITY)
