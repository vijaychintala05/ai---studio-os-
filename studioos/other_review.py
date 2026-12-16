"""Monthly review of records filed under "Other" (owner decision D6, 9 Dec 2026).

Who: a Manager reviews; an Admin approves any new category (the existing Admin approval for new kinds of record).
What: everything saved with the value "Other" in a list that must always offer it, for one month, grouped by the words
people used, so the Manager can see "tiles" appearing five times and ask the Admin to add a category for it.
Read only: it never changes a record and never adds a category by itself. Only projects the person may see are listed.
"""
import re
from collections import Counter

from sqlalchemy import select

from .access import visible_project_ids
from .db import Document, Project
from .work_mgmt_models import DrawingRevision, LeaveRequest, ProjectMilestone

# (list shown to people, model, the column holding the governed value, the value that means "Other", text column, project column)
SOURCES = (
    ('Project type', Project, 'project_type', 'Other', 'name', 'id'),
    ('File category', Document, 'category', 'Other', 'name', 'project_id'),
    ('Drawing discipline', DrawingRevision, 'discipline', 'Other', 'title', 'project_id'),
    ('Milestone phase', ProjectMilestone, 'phase', 'Other', 'title', 'project_id'),
    ('Leave kind', LeaveRequest, 'kind', 'other', 'reason', None),
)

STOP = frozenset('the and for with from this that are was were has have had not but all new old one two out per our their '
                 'about into over under after before other misc etc'.split())
SUGGEST_AT = 3          # words used this many times in a month are offered as a possible new category


def _month(value):
    if value is None:
        from .chart_of_accounts import local_today   # the studio's month, not the server clock's
        return local_today().strftime('%Y-%m')
    if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', str(value)):
        raise ValueError('Month must look like 2026-12.')
    return str(value)


def _when(row):
    from .chart_of_accounts import local_date
    day = local_date(getattr(row, 'created_at', None))
    return day.strftime('%Y-%m') if day else ''


def review(db, user, month=None):
    """The month's "Other" records, grouped by list and by the words used. Raises ValueError for a bad month."""
    month = _month(month)
    allowed = visible_project_ids(db, user)
    names = {p.id: p.name for p in db.scalars(select(Project))}
    lists, words = [], Counter()
    for label, model, column, other, text_column, project_column in SOURCES:
        rows = []
        for row in db.scalars(select(model).where(getattr(model, column) == other)):
            if _when(row) != month:
                continue
            project_id = getattr(row, project_column) if project_column else None
            if project_column and allowed is not None and project_id not in allowed:
                continue
            text = (getattr(row, text_column, '') or '').strip()
            rows.append({'id': row.id, 'text': text[:160], 'project': names.get(project_id, '')})
            for word in set(re.findall(r'[a-z]{4,}', text.casefold())) - STOP:
                words[word] += 1
        if rows:
            lists.append({'list': label, 'count': len(rows), 'items': rows})
    groups = [{'word': w, 'count': n} for w, n in words.most_common(12) if n >= 2]
    suggestions = [f'Several records this month mention "{g["word"]}" ({g["count"]}). Ask the Admin whether it needs a category of its own.'
                   for g in groups if g['count'] >= SUGGEST_AT]
    return {'month': month, 'total': sum(x['count'] for x in lists), 'lists': lists, 'words': groups, 'suggestions': suggestions,
            'note': 'A Manager reviews this list each month. A new category is added only when the Admin approves it.'}
