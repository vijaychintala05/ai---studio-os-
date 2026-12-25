"""The scheduling sums: moving linked tasks, critical path, expected finish, planned against actual, a person's week.
Pure, no database. 2030-06-03 is a Monday; Sunday is the weekly day off. Fictional data only."""
import datetime as dt

import pytest

from studioos import schedule_core as S
from studioos import work_rules_core as W

CAL = S.Calendar((6,), ('2030-06-12',))          # Wednesday 12 June is a holiday
MONDAY = dt.date(2030, 6, 3)


def D(text):
    return dt.date.fromisoformat('2030-' + text)


def task(i, start='', due='', status='open', progress=0, title=None):
    full = lambda x: f'2030-{x}' if x else ''
    return {'id': i, 'title': title or f'Task {i}', 'start': full(start), 'due': full(due), 'status': status, 'progress': progress}


def link(a, b, kind='hard', link_type='finish_to_start', lag=0):
    return {'predecessor_id': a, 'successor_id': b, 'kind': kind, 'link_type': link_type, 'lag_days': lag}


def move(tasks, links, changes, **more):
    changes = {i: tuple(f'2030-{x}' if x else '' for x in pair) for i, pair in changes.items()}
    return S.reschedule(tasks, links, changes, CAL, today=more.pop('today', MONDAY), **more)


def where(result):
    return {m['id']: (m['start'][5:], m['due'][5:]) for m in result['moves']}


# ------------------------------------------------------------------ working days

def test_working_days_skip_the_weekly_day_off_and_holidays():
    assert CAL.add(D('06-08'), 1) == D('06-10')                    # Saturday to Monday
    assert CAL.add(D('06-11'), 1) == D('06-13')                    # over the holiday
    assert CAL.add(D('06-13'), -1) == D('06-11')
    assert CAL.count(D('06-03'), D('06-15')) == 11                 # 13 days less a Sunday and the holiday
    assert (CAL.gap(D('06-03'), D('06-13')), CAL.gap(D('06-13'), D('06-03')), CAL.gap(D('06-03'), D('06-03'))) == (8, -8, 0)


def test_the_quick_day_count_matches_counting_one_by_one():
    for a in range(0, 20):
        for n in range(0, 25):
            start, end = MONDAY + dt.timedelta(days=a), MONDAY + dt.timedelta(days=a + n)
            slow = sum(CAL.works(start + dt.timedelta(days=i)) for i in range(n + 1))
            assert CAL.count(start, end) == slow


# ------------------------------------------------------------------ moving linked tasks

def test_a_delay_reaches_every_linked_task_and_keeps_their_length():
    tasks = [task(1, '06-03', '06-07'), task(2, '06-07', '06-11'), task(3, '06-11', '06-14'), task(4, '06-20', '06-21')]
    links = [link(1, 2), link(2, 3), link(3, 4)]
    r = move(tasks, links, {1: ('06-03', '06-14')})
    assert where(r) == {1: ('06-03', '06-14'), 2: ('06-14', '06-18'), 3: ('06-18', '06-20')}
    assert CAL.count(D('06-07'), D('06-11')) == CAL.count(D('06-14'), D('06-18')) == 4
    assert (r['finish_before'], r['finish_after']) == ('2030-06-21', '2030-06-21')          # the gap before task 4 took it up


def test_a_later_task_with_room_does_not_move():
    r = move([task(1, '06-03', '06-05'), task(2, '06-10', '06-11')], [link(1, 2)], {1: ('06-03', '06-10')})
    assert where(r) == {1: ('06-03', '06-10')}


def test_keeping_gaps_moves_everything_behind_by_the_same_working_days_both_ways():
    tasks = [task(1, '06-10', '06-11'), task(2, '06-17', '06-18'), task(3, '06-24', '06-25')]
    links = [link(1, 2), link(2, 3)]
    assert where(move(tasks, links, {1: ('06-13', '06-14')}, keep_gaps=True)) == {
        1: ('06-13', '06-14'), 2: ('06-19', '06-20'), 3: ('06-26', '06-27')}
    earlier = move(tasks, links, {1: ('06-07', '06-08')}, keep_gaps=True)
    assert where(earlier) == {1: ('06-07', '06-08'), 2: ('06-14', '06-15'), 3: ('06-21', '06-22')}


def test_moving_earlier_never_breaks_another_link_or_plans_the_past():
    tasks = [task(1, '06-10', '06-11'), task(2, '06-17', '06-18'), task(9, '06-10', '06-15')]
    r = move(tasks, [link(1, 2), link(9, 2)], {1: ('06-04', '06-05')}, keep_gaps=True)
    assert where(r)[2] == ('06-15', '06-17')                                                   # task 9 still holds it
    r = move(tasks[:2], [link(1, 2)], {1: ('06-04', '06-05')}, keep_gaps=True, today=D('06-14'))
    assert where(r)[2][0] == '06-14'


@pytest.mark.parametrize('link_type,lag,expected', [
    ('finish_to_start', 0, ('06-14', '06-15')), ('finish_to_start', 2, ('06-17', '06-18')), ('finish_to_start', -1, ('06-13', '06-14')),
    ('start_to_start', 0, None), ('start_to_start', 5, ('06-13', '06-14')),
    ('finish_to_finish', 0, ('06-13', '06-14')), ('finish_to_finish', 1, ('06-14', '06-15')),
    ('start_to_finish', 0, None), ('start_to_finish', 7, ('06-14', '06-15')),
])
def test_each_link_type_and_its_wait_days(link_type, lag, expected):
    # Task 1 now runs 6 to 14 June; task 2 was planned for 7 and 8 June.
    r = move([task(1, '06-03', '06-07'), task(2, '06-07', '06-08')], [link(1, 2, link_type=link_type, lag=lag)], {1: ('06-06', '06-14')})
    assert where(r).get(2) == expected


def test_work_already_begun_stays_and_is_named():
    r = move([task(1, '06-03', '06-05'), task(2, '06-05', '06-07', 'in_progress', 40)], [link(1, 2)], {1: ('06-03', '06-10')})
    assert where(r) == {1: ('06-03', '06-10')}
    assert r['left'][0]['id'] == 2 and 'already begun' in r['left'][0]['reason']


def test_finished_work_and_other_kinds_of_link_never_move_and_a_soft_link_warns():
    tasks = [task(1, '06-03', '06-05'), task(2, '06-05', '06-06', 'done', 100), task(3, '06-05', '06-06'), task(4, '06-05', '06-06')]
    r = move(tasks, [link(1, 2), link(1, 3, 'soft'), link(1, 4, 'related')], {1: ('06-03', '06-10')})
    assert where(r) == {1: ('06-03', '06-10')} and r['left'] == []
    assert len(r['warnings']) == 1 and 'Task 3' in r['warnings'][0]


def test_subtasks_move_with_their_parent():
    tasks = [task(1, '06-03', '06-05'), task(2, '06-05', '06-11'), task(3, '06-05', '06-07'), task(4, '06-10', '06-11'), task(5, '06-10', '06-10', 'done')]
    r = move(tasks, [link(1, 2)], {1: ('06-03', '06-07')}, parents={3: 2, 4: 2, 5: 2})
    assert where(r) == {1: ('06-03', '06-07'), 2: ('06-07', '06-14'), 3: ('06-07', '06-10'), 4: ('06-13', '06-14')}


def test_a_task_with_only_a_due_date_keeps_only_a_due_date():
    r = move([task(1, '', '06-05'), task(2, '', '06-06')], [link(1, 2)], {1: ('', '06-10')})
    assert where(r) == {1: ('', '06-10'), 2: ('', '06-10')}


def test_bad_dates_are_refused():
    with pytest.raises(ValueError, match='finish before it starts'):
        move([task(1, '06-03', '06-05')], [], {1: ('06-10', '06-05')})
    with pytest.raises(ValueError, match='due date'):
        move([task(1, '06-03', '06-05')], [], {1: ('', '')})


def test_dates_that_do_not_fit_a_link_are_found():
    tasks = [task(1, '06-03', '06-10', title='Tiling'), task(2, '06-05', '06-07', title='Joinery')]
    found = S.broken_links(tasks, [link(1, 2)], CAL)
    assert found[0]['task_id'] == 2 and found[0]['days'] == 4
    assert found[0]['text'] == '"Joinery" starts on 5 Jun 2030, but it is linked to "Tiling" and cannot start before 10 Jun 2030.'
    assert S.broken_links([{**tasks[0], 'status': 'done'}, tasks[1]], [link(1, 2)], CAL) == []


# ------------------------------------------------------------------ critical path and the expected finish

def test_the_critical_path_has_no_spare_days_and_the_rest_show_theirs():
    tasks = [task(1, '06-03', '06-07'), task(2, '06-07', '06-18'), task(3, '06-07', '06-10'), task(4, '06-18', '06-20')]
    spare = S.spare_days(tasks, [link(1, 2), link(1, 3), link(2, 4), link(3, 4)], CAL)
    assert spare == {1: 0, 2: 0, 3: 6, 4: 0}
    r = move(tasks, [link(1, 2), link(1, 3), link(2, 4), link(3, 4)], {3: ('06-07', '06-18')})     # use up exactly the spare days
    assert r['finish_after'] == '2030-06-20' and set(where(r)) == {3}
    r = move(tasks, [link(1, 2), link(1, 3), link(2, 4), link(3, 4)], {3: ('06-07', '06-19')})
    assert r['finish_after'] == '2030-06-21'


def test_the_expected_finish_counts_late_work_from_today():
    tasks = [task(1, '06-03', '06-06', 'in_progress', 50), task(2, '06-06', '06-08'), task(3, '06-24', '06-25')]
    ends, last = S.forecast(tasks, [link(1, 2), link(2, 3)], CAL, D('06-10'))
    assert ends[1] == D('06-11')                                  # half of four days is still to do, from today
    assert ends[2] == D('06-14')                                  # three days behind it, over the holiday
    assert last == D('06-25')
    assert S.forecast([], [], CAL, MONDAY) == ({}, None)


def test_a_plan_on_time_is_expected_to_finish_as_planned():
    tasks = [task(1, '06-03', '06-07', 'in_progress', 0), task(2, '06-10', '06-14')]
    assert S.forecast(tasks, [link(1, 2)], CAL, MONDAY)[1] == D('06-14')


# ------------------------------------------------------------------ baseline, planned against actual

def test_a_baseline_slip_shows_start_and_due():
    assert S.slips({'start_date': '2030-06-03', 'due_date': '2030-06-07'}, task(1, '06-05', '06-06')) == {'start': 2, 'due': -1}
    assert S.slips(None, task(1, '06-05', '06-06')) == {'start': None, 'due': None}


def test_planned_and_done_shares_and_the_value_of_the_work():
    rows = [{'start': '2030-06-03', 'due': '2030-06-06', 'minutes': 600, 'done': 100}, {'start': '2030-06-07', 'due': '2030-06-10', 'minutes': 200, 'done': 0},
            {'start': '2030-06-13', 'due': '2030-06-14', 'minutes': 200, 'done': 0}]
    shares = S.progress_shares(rows, CAL, D('06-10'))
    assert shares == {'planned_bps': 8000, 'done_bps': 6000, 'basis': 'hours'}
    assert S.earned_value(100_000_00, 75_000_00, 8000, 6000) == {
        'planned_paise': 80_000_00, 'earned_paise': 60_000_00, 'spent_paise': 75_000_00, 'schedule_per_100': 75, 'cost_per_100': 80}
    rows[0]['minutes'] = None
    assert S.progress_shares(rows, CAL, D('06-10'))['basis'] == 'days'
    assert S.progress_shares([{'start': '', 'due': '', 'minutes': 5, 'done': 0}], CAL, MONDAY) is None
    assert S.earned_value(0, 0, 5000, 5000)['schedule_per_100'] is None


def test_work_is_counted_on_subtasks_and_never_on_cancelled_tasks():
    tasks = [task(1), task(2), task(3, status='cancelled'), task(4), task(5, status='cancelled')]
    assert [t['id'] for t in S.leaves(tasks, {2: 1, 5: 4})] == [2, 4]


# ------------------------------------------------------------------ a person's week

def test_a_week_adds_up_the_hours_and_the_days_the_person_works():
    weeks = [MONDAY, D('06-10')]
    tasks = [{'id': 1, 'minutes': 1200, 'start': '2030-06-06', 'due': '2030-06-11'}, {'id': 2, 'minutes': 60, 'start': '', 'due': '2030-05-30'},
             {'id': 3, 'minutes': 0, 'start': '', 'due': '2030-06-11'}, {'id': 4, 'minutes': 60, 'start': '', 'due': ''}]
    r = S.person_weeks(tasks, weeks, daily_minutes=480, cal=CAL, leave_days={'2030-06-13'}, today=MONDAY)
    assert [w['planned'] for w in r['weeks']] == [720, 480]          # 240 a day over 6, 7, 8, 10 and 11 June
    assert [w['capacity'] for w in r['weeks']] == [6 * 480, 4 * 480]  # the second week loses a holiday and a leave day
    assert (r['late'], r['unestimated'], r['undated']) == ([2], [3], [4])


# ------------------------------------------------------------------ links

def test_a_link_from_a_start_stops_holding_once_the_work_has_begun():
    links = [link(1, 2, link_type='start_to_start')]
    assert W.blocking_open_predecessors(2, links, {1: 'open'}) == [1]
    assert W.blocking_open_predecessors(2, links, {1: 'in_progress'}) == []
    assert W.blocking_open_predecessors(2, [link(1, 2)], {1: 'in_progress'}) == [1]


def test_link_terms_are_checked():
    W.check_link_terms('finish_to_start', -3)
    for bad in (('sideways', 0), ('finish_to_start', 400), ('finish_to_start', 1.5), ('finish_to_start', True)):
        with pytest.raises(ValueError):
            W.check_link_terms(*bad)
