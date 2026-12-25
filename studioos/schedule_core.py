"""Project schedule rules, pure logic (no database, no web): what moves when a task moves, the critical path, spare days,
the expected finish, baseline slips, planned against actual, and a person's week.

Dates are whole days and both ends count. Moving a task moves it by working days, so it never lands on a weekly day off or a
holiday. A task may start on the day the task before it is due (the same rule as work_rules_core.check_can_start); a link's
wait days add working days to that. Only hard links move anything: a soft link warns, and the rest only connect.

A task here is {'id','title','start','due','status','progress'} with ISO dates or ''. A link is
{'predecessor_id','successor_id','kind','link_type','lag_days'}.
"""
from __future__ import annotations

import datetime as dt
from bisect import bisect_right

from .validators import day_or_none
from .work_rules_core import (CLOSED_TASK_STATUSES, LINK_TYPES, MAX_LAG_DAYS, NOT_STARTED_STATUSES,
                              SUCCESSFUL_TASK_STATUSES)

DEFAULT_LINK_TYPE = LINK_TYPES[0]
LINK_TYPE_WORDS = {'finish_to_start': 'starts after it finishes', 'start_to_start': 'starts after it starts',
                   'finish_to_finish': 'finishes after it finishes', 'start_to_finish': 'finishes after it starts'}
MAX_ROUNDS = 60


def day(value):
    return day_or_none(value if isinstance(value, dt.date) else str(value or '')[:10])


def words(value):
    d = value if isinstance(value, dt.date) else day(value)
    return f'{d.day} {d.strftime("%b %Y")}' if d else 'no date'


class Calendar:
    """The studio's working days: the weekly days off and the full-day holidays from Working time."""

    def __init__(self, off_weekdays=(6,), holidays=()):
        self.off = frozenset(off_weekdays)
        if len(self.off) > 6:
            raise ValueError('At least one day of the week must be a working day.')
        self.holidays = sorted({d for d in (day(h) for h in holidays) if d and d.weekday() not in self.off})
        self._closed = frozenset(self.holidays)

    def works(self, d):
        return d.weekday() not in self.off and d not in self._closed

    def on_or_after(self, d):
        while not self.works(d):
            d += dt.timedelta(days=1)
        return d

    def _upto(self, a, b):
        """Working days after a, up to and including b (a <= b)."""
        weeks, rest = divmod((b - a).days, 7)
        n = weeks * (7 - len(self.off))
        n += sum(1 for i in range(1, rest + 1) if (a + dt.timedelta(days=i)).weekday() not in self.off)
        return n - (bisect_right(self.holidays, b) - bisect_right(self.holidays, a))

    def gap(self, a, b):
        """Working days from a to b: 0 on the same day, below zero when b is earlier."""
        return self._upto(a, b) if b >= a else -self._upto(b, a)

    def count(self, a, b):
        """Working days from a to b, both ends counted."""
        if b < a:
            return 0
        return self._upto(a, b) + (1 if self.works(a) else 0)

    def add(self, d, n):
        """The day n working days after d (before it when n is below zero)."""
        step = 1 if n > 0 else -1
        try:
            while n:
                d += dt.timedelta(days=step)
                if self.works(d):
                    n -= step
        except OverflowError as error:
            raise ValueError('That date is too far away.') from error
        return d


# ---------------------------------------------------------------- one link

def link_type(link):
    return link.get('link_type') or DEFAULT_LINK_TYPE


def lag(link):
    return int(link.get('lag_days') or 0)


def span(task):
    """(start, due) used in the sums: a task with one date is a one-day task on that date. None without any date."""
    start, due = day(task.get('start')), day(task.get('due'))
    if start is None and due is None:
        return None
    start, due = start or due, due or start
    return (min(start, due), due)


def required(link, before, cal):
    """(which end of the later task is held, the earliest day it may be) from the earlier task's (start, due)."""
    kind = link_type(link)
    from_start = kind in ('start_to_start', 'start_to_finish')
    anchor = before[0] if from_start else before[1]
    end = 0 if kind in ('finish_to_start', 'start_to_start') else 1
    return end, cal.add(anchor, lag(link)) if lag(link) else anchor


def is_closed(task):
    return task.get('status', 'open') in CLOSED_TASK_STATUSES


def is_started(task):
    return not is_closed(task) and (task.get('status', 'open') not in NOT_STARTED_STATUSES + ('blocked',) or (task.get('progress') or 0) > 0)


def _hard(links, ids):
    return [l for l in links if l['kind'] == 'hard' and l['predecessor_id'] in ids and l['successor_id'] in ids]


def link_sentence(link, before, after, need):
    end, earliest = need
    verb = 'finish' if end else 'start'
    return (f'"{after["title"]}" {"finishes" if end else "starts"} on {words(span(after)[end])}, but it is linked to '
            f'"{before["title"]}" and cannot {verb} before {words(earliest)}.')


def broken_links(tasks, links, cal):
    """Hard links whose dates do not fit, among work that is not finished: [{'link','task_id','before_id','text','days'}]."""
    by_id = {t['id']: t for t in tasks}
    out = []
    for link in _hard(links, by_id):
        before, after = by_id[link['predecessor_id']], by_id[link['successor_id']]
        a, b = span(before), span(after)
        if a is None or b is None or is_closed(before) or is_closed(after):
            continue
        need = required(link, a, cal)
        if b[need[0]] < need[1]:
            out.append({'link': link, 'task_id': after['id'], 'before_id': before['id'],
                        'days': max(1, cal.gap(b[need[0]], need[1])), 'text': link_sentence(link, before, after, need)})
    return sorted(out, key=lambda x: (x['task_id'], x['before_id']))


def _order(ids, links):
    """Task ids, each after every task it is linked behind."""
    waiting = {i: 0 for i in ids}
    after = {}
    for l in links:
        waiting[l['successor_id']] += 1
        after.setdefault(l['predecessor_id'], []).append(l['successor_id'])
    ready, out = sorted(i for i, n in waiting.items() if not n), []
    while ready:
        node = ready.pop()
        out.append(node)
        for nxt in after.get(node, ()):
            waiting[nxt] -= 1
            if not waiting[nxt]:
                ready.append(nxt)
    if len(out) != len(waiting):
        raise ValueError('Some tasks are linked in a loop. Remove one of those links first.')
    return out


# ---------------------------------------------------------------- moving tasks

def reschedule(tasks, links, changes, cal, *, today, parents=None, keep_gaps=False):
    """What else moves when some tasks get new dates.

    changes: {task_id: (start, due)} as ISO text ('' for none). A later task moves only as far as its links need; with
    keep_gaps every later task moves by the same number of working days, forward or back. A subtask moves with its parent.
    Finished tasks and tasks already begun never move by themselves: they are listed under 'left'.
    Returns {'moves': [...], 'left': [...], 'warnings': [...], 'finish_before', 'finish_after'}."""
    by_id = {t['id']: t for t in tasks}
    parents = parents or {}
    hard = _hard(links, by_id)
    order = _order(by_id, hard)
    into, out_of, children = {}, {}, {}
    for l in hard:
        into.setdefault(l['successor_id'], []).append(l)
        out_of.setdefault(l['predecessor_id'], []).append(l['successor_id'])
    for child, parent in parents.items():
        if child in by_id and parent in by_id:
            children.setdefault(parent, []).append(child)

    where = {i: span(t) for i, t in by_id.items()}
    was = dict(where)
    for tid, (start, due) in changes.items():
        if tid not in by_id:
            raise ValueError('Choose tasks from this project.')
        if (start and not day(start)) or (due and not day(due)):
            raise ValueError('Choose real dates.')
        if start and due and start > due:
            raise ValueError(f'"{by_id[tid]["title"]}" would finish before it starts. Choose a later due date.')
        where[tid] = span({'start': start, 'due': due})
        if where[tid] is None:
            raise ValueError(f'Choose a due date for "{by_id[tid]["title"]}".')
    length = {i: max(1, cal.count(*s)) for i, s in was.items() if s}
    held = {i for i, t in by_id.items() if is_closed(t) or is_started(t)} | set(changes)
    left = {}

    def shift(tid, days):
        """Move a task by working days and keep the working days it takes."""
        start, due = where[tid]
        size = length[tid]
        if size == 1:
            due = cal.on_or_after(cal.add(due, days))
            where[tid] = (due, due)
        else:
            start = cal.on_or_after(cal.add(start, days))
            where[tid] = (start, cal.add(start, size - 1))

    moved = set(changes)
    if keep_gaps:
        deltas = [cal.gap(was[t][1], where[t][1]) for t in changes if was[t]]
        delta = max(deltas, key=abs) if deltas else 0
        reach, stack = set(), list(changes)
        while stack:
            for nxt in out_of.get(stack.pop(), ()):
                if nxt not in reach:
                    reach.add(nxt)
                    stack.append(nxt)
        for tid in reach - held:
            if where[tid] and delta:
                before = where[tid]
                shift(tid, delta)
                if delta < 0 and before[0] >= today > where[tid][0]:      # never plan a start that is already past
                    shift(tid, cal.gap(where[tid][0], cal.on_or_after(today)))
                moved.add(tid)

    followed = {}
    for _ in range(MAX_ROUNDS):
        again = False
        for tid in order:
            if tid in changes or not where[tid]:
                continue
            need = 0
            for l in into.get(tid, ()):
                before = l['predecessor_id']
                if not {before, tid} & moved or not where[before] or is_closed(by_id[before]):
                    continue
                end, earliest = required(l, where[before], cal)
                if where[tid][end] < earliest:
                    need = max(need, cal.gap(where[tid][end], cal.on_or_after(earliest)), 1)
                    if tid in held and not is_closed(by_id[tid]):
                        left[tid] = {'id': tid, 'title': by_id[tid]['title'],
                                     'reason': f'It has already begun, so it stays. "{by_id[before]["title"]}" now runs past its link.'}
            if need and tid not in held:
                shift(tid, need)
                moved.add(tid)
                again = True
        for parent in list(moved):
            if not was[parent] or not where[parent]:
                continue
            delta = cal.gap(was[parent][0], where[parent][0])
            extra = delta - followed.get(parent, 0)
            if not extra:
                continue
            followed[parent] = delta
            for child in children.get(parent, ()):
                if child not in held and where[child]:
                    shift(child, extra)
                    moved.add(child)
                    again = True
        if not again:
            break
    else:
        raise ValueError('These tasks keep pushing each other. Check the links between the parent tasks and their subtasks.')

    moves, changed = [], False       # a chosen task is listed even when it stays: it is what the others follow
    for tid in order:
        if tid not in moved or where[tid] is None:
            continue
        t = by_id[tid]
        if tid in changes:
            start, due = (x or '' for x in changes[tid])
        else:
            start = where[tid][0].isoformat() if t.get('start') else ''
            due = where[tid][1].isoformat() if t.get('due') else ''
        same = (start, due) == ((t.get('start') or ''), (t.get('due') or ''))
        if same and tid not in changes:
            continue
        changed = changed or not same
        moves.append({'id': tid, 'title': t['title'], 'from_start': t.get('start') or '', 'from_due': t.get('due') or '',
                      'start': start, 'due': due, 'chosen': tid in changes,
                      'days': cal.gap(was[tid][1], where[tid][1]) if was[tid] else 0})
    if not changed:
        moves = []
    after = with_moves(tasks, moves)
    return {'moves': moves, 'left': sorted(left.values(), key=lambda x: x['id']),
            'warnings': _warnings(after, links, cal, moved, parents),
            'finish_before': _iso(finish(tasks)), 'finish_after': _iso(finish(after))}


def with_moves(tasks, moves):
    new = {m['id']: m for m in moves}
    return [{**t, 'start': new[t['id']]['start'], 'due': new[t['id']]['due']} if t['id'] in new else t for t in tasks]


def _iso(d):
    return d.isoformat() if d else ''


def _warnings(tasks, links, cal, moved, parents):
    by_id = {t['id']: t for t in tasks}
    out = []
    for l in links:
        a, b = by_id.get(l['predecessor_id']), by_id.get(l['successor_id'])
        if l['kind'] != 'soft' or not a or not b or not {a['id'], b['id']} & moved or is_closed(a) or is_closed(b):
            continue
        if span(a) and span(b):
            end, earliest = required(l, span(a), cal)
            if span(b)[end] < earliest:
                out.append(f'"{b["title"]}" should follow "{a["title"]}" but now comes before it is ready. This is only a warning link, so it stays.')
    for child in sorted(moved):
        parent = by_id.get(parents.get(child))
        if parent and span(parent) and span(by_id[child]) and span(by_id[child])[1] > span(parent)[1]:
            out.append(f'"{by_id[child]["title"]}" now finishes after its parent task "{parent["title"]}".')
    return out


def finish(tasks):
    """The last due day of the work: open tasks first, or the last finished day when everything is closed."""
    ends = [span(t)[1] for t in tasks if span(t) and not is_closed(t)] or [span(t)[1] for t in tasks if span(t)]
    return max(ends, default=None)


# ---------------------------------------------------------------- critical path, spare days, expected finish

def spare_days(tasks, links, cal):
    """{task_id: working days it may slip before the project finishes later}. 0 is on the critical path.
    Finished tasks and tasks without a date are left out."""
    open_tasks = {t['id']: t for t in tasks if span(t) and not is_closed(t)}
    end = finish(open_tasks.values())
    hard = _hard(links, open_tasks)
    out_of = {}
    for l in hard:
        out_of.setdefault(l['predecessor_id'], []).append(l)
    spare = {}
    for tid in reversed(_order(open_tasks, hard)):
        mine = span(open_tasks[tid])
        best = cal.gap(mine[1], end)
        for l in out_of.get(tid, ()):
            later = span(open_tasks[l['successor_id']])
            held_end, earliest = required(l, mine, cal)
            best = min(best, max(0, cal.gap(earliest, later[held_end])) + spare[l['successor_id']])
        spare[tid] = max(0, best)
    return spare


def forecast(tasks, links, cal, today):
    """When the work is likely to finish if nobody catches up: {task_id: expected due}, and the last of them.

    A task that has not begun cannot begin before today. A late task still needs the unfinished share of its working days,
    counted from today. Everything linked behind them moves on accordingly."""
    open_tasks = {t['id']: t for t in tasks if span(t) and not is_closed(t)}
    hard = _hard(links, open_tasks)
    into = {}
    for l in hard:
        into.setdefault(l['successor_id'], []).append(l)
    first_day = cal.on_or_after(today)
    where = {}
    for tid in _order(open_tasks, hard):
        t = open_tasks[tid]
        start, due = span(t)
        size = max(1, cal.count(start, due))
        if is_started(t):
            if due < today:
                unfinished = -(-size * (100 - min(99, max(0, t.get('progress') or 0))) // 100)
                due = cal.add(first_day, max(1, unfinished) - 1)
        elif start < first_day and (size > 1 or due < first_day):
            start = first_day
            due = cal.add(start, size - 1)
        for l in into.get(tid, ()):
            end, earliest = required(l, where[l['predecessor_id']], cal)
            if is_started(t) and not end:
                continue
            if (start, due)[end] < earliest:
                earliest = cal.on_or_after(earliest)
                if end:
                    due = earliest
                    start = start if is_started(t) else cal.add(due, 1 - size)
                else:
                    start, due = earliest, cal.add(earliest, size - 1)
        where[tid] = (start, due)
    return {tid: s[1] for tid, s in where.items()}, max((s[1] for s in where.values()), default=None)


# ---------------------------------------------------------------- baseline

def slips(frozen, task):
    """Days a task moved since the baseline, start and due (positive = later), or None where a date is missing."""
    def diff(a, b):
        a, b = day(a), day(b)
        return (b - a).days if a and b else None
    if not frozen:
        return {'start': None, 'due': None}
    return {'start': diff(frozen.get('start_date'), task.get('start')), 'due': diff(frozen.get('due_date'), task.get('due'))}


# ---------------------------------------------------------------- planned against actual

def leaves(tasks, parents):
    """The tasks work is counted on: not cancelled, and not a parent whose subtasks already carry the work."""
    dropped = {t['id'] for t in tasks if is_closed(t) and t['status'] not in SUCCESSFUL_TASK_STATUSES}
    with_children = {p for c, p in parents.items() if c in {t['id'] for t in tasks} - dropped}
    return [t for t in tasks if t['id'] not in dropped and t['id'] not in with_children]


def progress_shares(rows, cal, today):
    """rows: [{'start','due','minutes','done' 0-100}]. How much of the work should be finished by today, and how much is, in
    hundredths of a percent. Weighed by estimated hours when every row has them, else by working days. None without dates."""
    rows = [r for r in rows if span(r)]
    if not rows:
        return None
    by_hours = all((r.get('minutes') or 0) > 0 for r in rows)
    total = planned = done = 0
    for r in rows:
        start, due = span(r)
        size = max(1, cal.count(start, due))
        weight = r['minutes'] if by_hours else size
        passed = 0 if today < start else size if today >= due else min(size, cal.count(start, today))
        total += weight
        planned += weight * 10000 * passed // size
        done += weight * 100 * max(0, min(100, r.get('done') or 0))
    return {'planned_bps': planned // total, 'done_bps': done // total, 'basis': 'hours' if by_hours else 'days'}


def earned_value(budget_paise, spent_paise, planned_bps, done_bps):
    """The work due by today and the work done, both at budget, against what was spent. Whole paise.
    schedule and cost say how many rupees of work are done for every 100 planned or spent (None when there is nothing to compare)."""
    planned, earned = budget_paise * planned_bps // 10000, budget_paise * done_bps // 10000
    return {'planned_paise': planned, 'earned_paise': earned, 'spent_paise': spent_paise,
            'schedule_per_100': earned * 100 // planned if planned > 0 else None,
            'cost_per_100': earned * 100 // spent_paise if spent_paise > 0 else None}


# ---------------------------------------------------------------- a person's weeks

def week_start(d):
    return d - dt.timedelta(days=d.weekday())


# One set of words for how busy a person is, on every screen that says it (Weekly workload, the team board and the chat).
LOAD_WORDS = {'away': 'Away', 'away_work': 'Away, but has work', 'over': 'Too much', 'full': 'Full', 'room': 'Has room', 'free': 'Free',
              'unknown': 'Not known: tasks have no hours'}


def load_key(planned, capacity, unestimated=0):
    """planned and capacity in minutes. With no planned hours but open tasks that carry none, nobody can say the person is free."""
    if not capacity:
        return 'away_work' if planned else 'away'
    if not planned:
        return 'unknown' if unestimated else 'free'
    share = 100 * planned / capacity
    return 'over' if share > 100 else 'full' if share >= 80 else 'room'


def person_weeks(tasks, weeks, *, daily_minutes, cal, leave_days, today):
    """One person's planned minutes in each week against the minutes they can work. tasks: [{'id','minutes','start','due'}].
    The estimate is spread evenly over the task's working days, the same way the workload check spreads it; days already
    past are not counted again. Late and unestimated tasks are listed apart, because no day holds them."""
    from .time_rules_core import spread_minutes, working_days
    first, last = weeks[0], weeks[-1] + dt.timedelta(days=6)
    holidays = {h.isoformat() for h in cal.holidays}
    out = [{'week': w.isoformat(), 'planned': 0, 'capacity': 0, 'tasks': []} for w in weeks]
    index = {w: i for i, w in enumerate(weeks)}
    d = max(first, today)
    while d <= last:
        if cal.works(d) and d.isoformat() not in leave_days:
            out[index[week_start(d)]]['capacity'] += daily_minutes
        d += dt.timedelta(days=1)
    late, unestimated, undated = [], [], []
    for t in tasks:
        due = day(t.get('due'))
        if due is None:
            undated.append(t['id'])
            continue
        if due < today:
            late.append(t['id'])
            continue
        if not t.get('minutes'):
            unestimated.append(t['id'])
        start = day(t.get('start')) or min(today, due)
        days = [x for x in working_days(min(start, due), due, cal.off, holidays) if x.isoformat() not in leave_days]
        mine = {}
        for x, minutes in (spread_minutes(t['minutes'], days) if t.get('minutes') else dict.fromkeys(days, 0)).items():
            if max(first, today) <= x <= last:
                mine[week_start(x)] = mine.get(week_start(x), 0) + minutes
        for w, minutes in mine.items():
            out[index[w]]['planned'] += minutes
            out[index[w]]['tasks'].append({'id': t['id'], 'minutes': minutes})
    no_hours = {t['id'] for t in tasks if not t.get('minutes')}
    for w in out:
        w['load'] = load_key(w['planned'], w['capacity'], sum(1 for t in w['tasks'] if t['id'] in no_hours) or (len(late) + len(undated) if w is out[0] else 0))
        w['words'] = LOAD_WORDS[w['load']]
    return {'weeks': out, 'late': late, 'unestimated': unestimated, 'undated': undated}
