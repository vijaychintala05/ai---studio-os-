"""Pure unit tests for studioos.mywork_core (no DB, no web, no AI). Fictional data only."""
import datetime as dt

from studioos import mywork_core as core

TODAY = dt.date(2026, 12, 3)


def _item(**kw):
    defaults = dict(
        item_id='task:1',
        title='Fictional kitchen elevation',
        work_type='task',
        expected_outcome='Mark the task done',
        project_id=1,
        project_name='Fictional Villa Rao',
        responsible_person='Asha',
        assigned_by='Manager',
        priority='Medium',
        due_date='2026-12-03',
        status='open',
        next_action='Start',
        today=TODAY,
    )
    defaults.update(kw)
    return core.make_work_item(**defaults)


def test_make_work_item_has_all_18_fields_and_overdue_flag():
    it = _item(priority='Urgent', due_date='2026-12-01', status='in_progress')
    required = {
        'id', 'title', 'work_type', 'expected_outcome', 'project_id', 'project_name',
        'responsible_person', 'assigned_by', 'priority', 'due_date', 'status', 'overdue',
        'next_action', 'dependency', 'waiting_on', 'source', 'impact', 'attachments_count',
        'updated_at',
    }
    assert required <= set(it.keys())
    assert it['priority'] == 'critical'          # Urgent -> critical
    assert it['status'] == 'in_progress'         # overdue is a flag, never a status
    assert it['overdue'] is True


def test_done_item_is_never_overdue_and_goes_to_done_recently_within_14_days():
    recent = _item(item_id='task:2', status='done', due_date='2026-11-01', completed_at='2026-11-25T10:00:00+00:00')
    old = _item(item_id='task:3', status='done', due_date='2026-10-01', completed_at='2026-11-10T10:00:00+00:00')
    assert recent['overdue'] is False
    assert recent['sections'] == ['done_recently']
    assert old['sections'] == []


def test_overlapping_sections_and_kpi_counts():
    overdue_in_prog = _item(item_id='task:10', due_date='2026-12-01', status='in_progress')
    blocked = _item(item_id='task:11', due_date='2026-12-05', status='blocked', blocked_by=[99])
    approval = _item(item_id='ticket:5', work_type='approval', due_date='', can_decide=True)
    money_wait = _item(item_id='cost:7', work_type='money_approval', due_date='', can_decide=False, status='waiting')
    upcoming = _item(item_id='task:12', due_date='2026-12-20', status='open')

    assert 'today' in overdue_in_prog['sections'] and 'assigned' in overdue_in_prog['sections']
    assert 'waiting_blocked' in blocked['sections'] and 'upcoming' in blocked['sections']
    assert 'approvals' in approval['sections'] and 'today' in approval['sections']
    assert 'waiting_blocked' in money_wait['sections'] and 'approvals' not in money_wait['sections']
    assert 'upcoming' in upcoming['sections'] and 'today' not in upcoming['sections']

    counts = core.section_counts([overdue_in_prog, blocked, approval, money_wait, upcoming])
    assert counts['today'] == 2
    assert counts['assigned'] == 3
    assert counts['waiting_blocked'] == 2
    assert counts['approvals'] == 1
    assert counts['upcoming'] == 2


def test_time_filters_at_exact_edges():
    overdue = _item(item_id='task:1', due_date='2026-12-02')
    due_today = _item(item_id='task:2', due_date='2026-12-03')
    day6 = _item(item_id='task:3', due_date='2026-12-09')          # today + 6 (in week)
    day7 = _item(item_id='task:4', due_date='2026-12-10')          # today + 7 (outside week)
    day30 = _item(item_id='task:5', due_date='2027-01-02')         # today + 30 (in upcoming)
    day31 = _item(item_id='task:6', due_date='2027-01-03')         # today + 31 (outside upcoming)
    undated = _item(item_id='task:7', due_date='')

    assert core.matches_period(overdue, 'overdue', TODAY) is True
    assert core.matches_period(due_today, 'overdue', TODAY) is False

    assert core.matches_period(overdue, 'today', TODAY) is True
    assert core.matches_period(due_today, 'today', TODAY) is True
    assert core.matches_period(day6, 'today', TODAY) is False

    assert core.matches_period(day6, 'week', TODAY) is True
    assert core.matches_period(day7, 'week', TODAY) is False

    assert 'upcoming' in day30['sections']
    assert 'upcoming' not in day31['sections']

    # Undated items appear only under 'all'
    assert core.matches_period(undated, 'today', TODAY) is False
    assert core.matches_period(undated, 'week', TODAY) is False
    assert core.matches_period(undated, 'overdue', TODAY) is False
    assert core.matches_period(undated, 'all', TODAY) is True


def test_fixed_sort_key_order():
    items = [
        _item(item_id='task:low', priority='Low', due_date='2026-12-03'),
        _item(item_id='task:high', priority='High', due_date='2026-12-03'),
        _item(item_id='task:blocking', priority='Low', due_date='2026-12-05', blocking=[50]),
        _item(item_id='task:overdue_new', priority='Low', due_date='2026-12-02'),
        _item(item_id='task:overdue_old', priority='Low', due_date='2026-11-28'),
    ]
    ordered = [i['id'] for i in sorted(items, key=core.sort_key)]
    assert ordered == ['task:overdue_old', 'task:overdue_new', 'task:blocking', 'task:high', 'task:low']


def test_needs_attention_and_day_plan_groups():
    blocker = _item(item_id='task:1', title='Finalize kitchen drawing', blocking=[2], blocking_labels=["Ravi's 'Order hardware'"])
    blocked = _item(item_id='task:2', title='Install cabinets', blocked_by=[1], blocked_by_labels=["Asha's 'Finalize kitchen drawing'"], status='blocked')
    approval = _item(item_id='ticket:3', title='Approve fixture order', work_type='approval', due_date='', can_decide=True)
    later = _item(item_id='task:4', title='Mood board draft', due_date='2026-12-15')

    attn = core.build_needs_attention([later, blocked, blocker, approval])
    assert [a['kind'] for a in attn] == ['blocking_others', 'blocked']
    assert attn[0]['item_id'] == 'task:1'
    assert attn[1]['item_id'] == 'task:2'

    plan = {g['key']: [i['id'] for i in g['items']] for g in core.build_day_plan([blocker, blocked, approval, later])}
    assert plan['do_first'] == ['task:1']
    assert plan['quick_decisions'] == ['ticket:3']
    assert plan['blocked_chase'] == ['task:2']
    assert plan['later'] == ['task:4']


def test_day_plan_puts_work_due_today_in_do_first_not_later():
    overdue = _item(item_id='task:1', due_date='2026-12-01')
    due_today = _item(item_id='task:2', priority='Urgent', due_date='2026-12-03')
    next_week = _item(item_id='task:3', due_date='2026-12-12')
    plan = {g['key']: [i['id'] for i in g['items']] for g in core.build_day_plan([next_week, due_today, overdue])}
    assert plan['do_first'] == ['task:1', 'task:2']
    assert plan['later'] == ['task:3']
