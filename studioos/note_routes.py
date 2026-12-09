"""Where a free note goes when a governed place now exists (owner decision D1, 9 Dec 2026).

Before: a site defect became a `work_issue` or an unchecked `quality_issue` note depending on the wording, and a
payment could be saved as a free note instead of a Books draft.
Now:
* A new site defect always becomes a Work issue when the `work` pack is installed (`defect_target`).
* Money-like notes (payment, client invoice ...) are NOT changed here yet: the offline reader and the 37-case benchmark
  pin `payment` notes, so moving them to Books drafts is its own change (see AI_ONTOLOGY_AUDIT.md, R1).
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
