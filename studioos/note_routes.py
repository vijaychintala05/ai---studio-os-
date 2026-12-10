"""Where a free note goes when a governed place now exists (owner decision D1, 9 Dec 2026).

Before: a site defect became a `work_issue` or an unchecked `quality_issue` note depending on the wording, and a
payment could be saved as a free note instead of a Books draft.
Now:
* A new site defect always becomes a Work issue when the `work` pack is installed (`defect_target`).
* A money-like note (payment, client invoice, receipt ...) is still drafted as a note, because turning it into a Books
  entry means choosing an accounting meaning (expense, bill payment, receipt against an invoice) and the reader keeps
  those apart on purpose. But when Books is set up for the project, the draft carries a plain warning that the note does
  not change the accounts and the entry belongs in Books (`books_flag`).
Notes that already exist stay as they are: retire, never delete. This module only changes what is drafted from now on.
"""
import re

# old free-note kind -> governed type key that replaces it when that type is installed
RETIRED_NOTE_TARGETS = {'quality_issue': 'work_issue'}

_VALID_SEVERITY = {'low': 'Low', 'medium': 'Medium', 'high': 'High', 'critical': 'Critical'}


def _kind(record_type):
    return str(record_type or '').casefold().strip().replace(' ', '_')


def defect_target(db, record_type):
    """The installed governed type that replaces this free-note kind, or None (not retired, or not installed)."""
    key = RETIRED_NOTE_TARGETS.get(_kind(record_type))
    if not key:
        return None
    from . import graph_card
    return graph_card.named_type(db, key)


def defect_message(project, data) -> str:
    """One line the Work issue reader can parse, built from what the AI read into a quality note."""
    data = data or {}
    what = next((str(data[k]).strip() for k in ('description', 'area', 'title', 'note') if data.get(k)), 'site defect')
    severity = _VALID_SEVERITY.get(str(data.get('severity') or '').casefold())
    text = 'Snag' + (' at ' + project if project else '') + ': ' + re.sub(r'\s+', ' ', what)[:300]
    return text + (', severity ' + severity if severity else '')


MONEY_NOTE_KINDS = frozenset({'payment', 'advance_payment', 'client_receipt', 'client_invoice', 'invoice_record'})

BOOKS_FLAG = ('Books is set up for this project. This note does not change the accounts; record the money in Books '
              'so it is checked and approved there.')


def books_flag(db, details):
    """The warning for a money-like note on a project whose company is set up in Books, else None."""
    if _kind(details.get('record_type')) not in MONEY_NOTE_KINDS:
        return None
    from .finance_helpers import resolve_project
    project = resolve_project(db, details.get('project'))
    return BOOKS_FLAG if project is not None and project.company_id is not None else None


# Owner decision D3 (9 Dec 2026): the built tables are the record for milestones and hours. The universal pack types
# `milestone` and `timesheet_entry` stay for firms that do not use them, "linked, not copied": a draft that repeats
# something already in the built table carries a warning to use that one instead.
def built_duplicate_flag(db, type_key, data):
    """A plain warning when a draft pack record repeats a milestone or a day of time already in the built tables."""
    from sqlalchemy import select
    values = (data or {}).get('values') or {}
    if type_key == 'milestone':
        from .work_mgmt_models import ProjectMilestone
        title = re.sub(r'\s+', ' ', str(values.get('title') or '')).strip().casefold()
        project_id = (data or {}).get('project_id')
        if title and len(title) >= 4 and project_id:
            for built in db.scalars(select(ProjectMilestone.title).where(ProjectMilestone.project_id == project_id)):
                built = re.sub(r'\s+', ' ', built or '').strip().casefold()
                if len(built) >= 4 and (built == title or built in title or title in built):
                    return 'A milestone with this name is already on the Work hub (Milestones). Update that one instead of adding a copy.'
    if type_key == 'timesheet_entry':
        from .time_models import TimeEntry
        who, day = values.get('employee'), str(values.get('work_date') or '')[:10]
        if type(who) is int and day and db.scalar(select(TimeEntry.id).where(
                TimeEntry.user_id == who, TimeEntry.work_date == day).limit(1)):
            return 'Time is already logged for this person and day in My time. Edit that entry instead of adding a copy.'
    return None
