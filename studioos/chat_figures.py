"""Produce the figures the chat may quote. All business arithmetic uses paise."""
from dataclasses import dataclass
from datetime import date
import re

from sqlalchemy import select

from . import mcp_protocol as protocol
from .access import visible_project_ids
from .chat_ux import inr
from .db import Project
from .operating_totals import period_expense, portfolio_totals
from .security import FINANCE_READ

BUDGET_SOURCE = {'label': 'Project budgets and posted Books entries', 'view': 'projects'}
BOOKS_SOURCE = {'label': 'Posted expense accounts in Books', 'view': 'books'}
NO_FIGURES = 'I could not verify those figures. Try asking for a project budget or expenses for a specific month.'
_PROJECT_ARG = {'type': 'string', 'maxLength': 200, 'description': 'A project name as shown in StudioOS.'}
_MONTH_ARG = {'type': 'string', 'maxLength': 10, 'description': 'YYYY-MM, this_month, or last_month. Defaults to this_month.'}
_MONEY_QUESTION = re.compile(
    r'\b(?:budgets?|spend|spent|spending|costs?|costing|amounts?|expenses?|outflow|payments?|pay|paid|budgeted)\b'
    r'|बजट|खर्च|भुगतान|बकाया|राशि|ఖర్చు|బడ్జెట్', re.I
)
_NUMBER = re.compile(r'\d')
# A money word up to six words before a number ("costs so far are 450000") or one word after it ("450000 spent"). Plain "pay" is left out: "pay attention".
_MONEY_WORD = (r'(?:budgets?|spend|spent|spending|costs?|costing|amounts?|expenses?|outflow|payments?|paid|budgeted'
               r'|बजट|खर्च|भुगतान|बकाया|राशि|ఖర్చు|బడ్జెట్)')
_MONEY_NEAR_NUMBER = re.compile(
    rf'(?:^|\W){_MONEY_WORD}\b(?:\W+[^\W\d]\w*){{0,6}}\W+\d|\d[\d,.]*(?:\W+[^\W\d]\w*)?\W+{_MONEY_WORD}\b', re.I)
_LIST_MARKER = re.compile(r'(?m)^\s*(?:\d{1,2}[.)]|[-*•])\s+')


@dataclass(frozen=True)
class Value:
    label: str
    display: str


@dataclass(frozen=True)
class Figures:
    title: str
    values: tuple[Value, ...]
    source: dict
    note: str

    def sentence(self, show=lambda value: value):
        return f'{self.title}: ' + '; '.join(f'{v.label} {show(v.display)}' for v in self.values) + '.'

    def card(self):
        return {
            'title': self.title,
            'rows': [{'label': v.label, 'value': v.display} for v in self.values],
            'source': self.source,
            'note': self.note,
        }


def _money(label, paise):
    return Value(label, inr(paise))


def _percent(paise, budget):
    numerator = abs(paise) * 10_000
    bps, remainder = divmod(numerator, budget)
    bps += int(remainder * 2 >= budget)
    whole, decimals = divmod(bps, 100)
    sign = '-' if paise < 0 and bps else ''
    return f'{sign}{whole}.{decimals:02d}%'


def _projects(db, allowed):
    query = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    if allowed is not None:
        query = query.where(Project.id.in_(allowed))
    return db.scalars(query).all()


def _named(projects, name):
    key = str(name or '').strip().casefold()
    match = next((row for row in projects if row.name.casefold() == key), None)
    if match is None:
        raise protocol.ToolError('Choose a project you can see.')
    return match


def _budgets(db, projects, project_totals):
    if project_totals is None:
        cost_rows = [portfolio_totals(db, row.id)[1] for row in projects]
    else:
        cost_rows = [project_totals.get(row.id, {}) for row in projects]
    from .project_budget import effective_budget_paise

    return (sum(effective_budget_paise(row) or 0 for row in projects),
            sum(row.get('actual_paise', 0) for row in cost_rows),
            sum(row.get('commitments_paise', 0) for row in cost_rows))


def _budget_values(budget, posted, open_orders, prefix=''):
    balance = budget - posted - open_orders
    return (_money(prefix + 'approved budget', budget),
            _money(prefix + 'costs so far (Books and staff time)', posted),
            _money(prefix + 'open purchase orders', open_orders),
            # Same rule as the Budget screen: costs so far (posted Books costs and approved staff time) plus open orders.
            Value(prefix + 'budget used', _percent(posted + open_orders, budget) if budget > 0 else 'No approved budget'),
            _money(prefix + ('remaining after orders' if balance >= 0 else 'over budget after orders'), abs(balance))
            if budget > 0 else Value(prefix + 'remaining after orders', 'No approved budget'))


def _month_dates(value):
    from .chart_of_accounts import local_today

    today = local_today()
    if value in (None, '', 'this_month'):
        first = today.replace(day=1)
    elif value == 'last_month':
        first = date(today.year - int(today.month == 1), (today.month - 2) % 12 + 1, 1)
    elif re.fullmatch(r'\d{4}-\d{2}', value):
        try:
            first = date.fromisoformat(value + '-01')
        except ValueError:
            raise protocol.ToolError('Choose a month such as 2025-04.') from None
    else:
        raise protocol.ToolError('Choose a month such as 2025-04.')
    if first.year == 9999 and first.month == 12:
        raise protocol.ToolError('Choose a month before December 9999.')
    last = date(first.year + int(first.month == 12), first.month % 12 + 1, 1)
    return first, last


def calculate(db, user, args):
    """Read only the named, permitted project or a portfolio the role can read."""
    if user.role not in FINANCE_READ:
        raise protocol.ToolError('Only people with financial access can see these figures.')
    allowed = visible_project_ids(db, user)
    projects = _projects(db, allowed)
    primary = _named(projects, args['project']) if args.get('project') else None
    kind = args['kind']
    if kind == 'monthly_expenses':
        start, end = _month_dates(args.get('month'))
        ids = [primary.id] if primary else allowed
        total = period_expense(db, start.isoformat(), end.isoformat(), ids)
        title = f'Expenses for {start:%B %Y}' + (f' · {primary.name}' if primary else '')
        return Figures(title, (_money('Net posted expenses', total),), BOOKS_SOURCE,
                       'Includes reversing entries posted in the month. Open orders are separate.')
    note = ('Budget used compares costs so far (posted Books costs and approved staff time) with the approved budget. '
            'The balance also accounts for open purchase orders.')
    if kind == 'compare':
        other = _named(projects, args.get('compare_with'))
        if primary is None or primary.id == other.id:
            raise protocol.ToolError('Choose two different projects you can see.')
        first = _budgets(db, [primary], None)
        second = _budgets(db, [other], None)
        values = (
            *_budget_values(*first, prefix=f'{primary.name} · '),
            *_budget_values(*second, prefix=f'{other.name} · '),
            _money('Difference in costs so far', abs(first[1] - second[1])),
        )
        return Figures('Project budget comparison', values, BUDGET_SOURCE, note)
    if kind != 'budget':
        raise protocol.ToolError('Choose a budget, monthly expenses, or a project comparison.')
    selected = [primary] if primary else projects
    project_totals = portfolio_totals(db)[0] if allowed is None and not primary else None
    return Figures(primary.name if primary else 'Project budgets',
                   _budget_values(*_budgets(db, selected, project_totals)), BUDGET_SOURCE, note)


TOOL = protocol.Tool(
    'calculate_financial_figures', 'Verified figures',
    'Calculate a project budget and remaining amount, compare budgets between two projects, '
    'or get the net posted expenses for a month. Use this for every question about money.',
    {'kind': {'type': 'string', 'enum': ['budget', 'monthly_expenses', 'compare']},
     'project': _PROJECT_ARG, 'compare_with': _PROJECT_ARG, 'month': _MONTH_ARG}, ['kind'],
    handler=calculate,
)


def money_question(message):
    return bool(_MONEY_QUESTION.search(message))


def unverified_numbers(message, reply):
    """A finance question cannot be answered with digits written by the model."""
    from .privacy_mask import AMOUNT, PH

    raw = PH.sub('', reply)
    if AMOUNT.search(raw) or re.search(r'[$€£]\s*\d', raw):
        return True
    if money_question(message) and _NUMBER.search(raw):
        return True            # the person asked for money: digits written by the model are never verified figures
    # Any other question: block only when the reply puts a money word right next to a number. A digit and a money word
    # far apart ("3 open tasks ... payment schedule on the Projects screen", a numbered agenda) state no amount.
    return bool(_MONEY_NEAR_NUMBER.search(_LIST_MARKER.sub('', raw)))


def record_values(records, masked_records):
    """Link fallback prompt placeholders to the exact figures from each record."""
    values = {}
    for project, masked in zip(records.get('projects', []), masked_records.get('projects', []), strict=True):
        for field, label in (('budget', 'approved budget'), ('spent', 'costs so far')):
            reference = masked.get(field)
            if isinstance(reference, str) and re.fullmatch(r'\[AMOUNT_\d+\]', reference):
                values.setdefault(reference, []).append(Value(f'{project["name"]} · {label}', project[field]))
    return values


def guard_answer(extracted, original_message, known_values):
    """Only the calculator or backend references may contribute monetary values."""
    from .privacy_mask import PH

    if extracted.get('intent') != 'answer' or extracted.get('figures'):
        return extracted
    text = extracted['reply']
    refs = list(dict.fromkeys(match.group() for match in PH.finditer(text) if match.group(1) == 'AMOUNT'))
    if not refs and money_question(original_message) and 'not from your records' not in text.casefold():
        return {**extracted, 'reply': NO_FIGURES}
    if unverified_numbers(original_message, text) or any(ref not in known_values for ref in refs):
        return {**extracted, 'reply': NO_FIGURES}
    if refs:
        values = tuple(value for ref in refs for value in known_values[ref])
        figures = Figures('Verified project figures', values, BUDGET_SOURCE,
                          'These amounts come from the approved project budgets, posted Books costs and approved staff time.')
        return {**extracted, 'reply': figures.sentence(), 'figures': [figures.card()]}
    return extracted
