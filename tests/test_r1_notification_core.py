"""R1 notification core: pure rules, no database. Fictional data only.

Rules pinned here (from the reminders plan, 4 Dec 2026):
- Quiet hours are 9 pm to 7 am IST by default. Normal and Needs-action alerts wait until 7 am.
- Only Urgent alerts break quiet hours.
- One event goes to one channel. Push is not built yet (R2), so every event is in-app for now.
- A lock-screen title never shows an amount, a rupee sign or a long number.
"""
import datetime as dt

import pytest

from studioos import notification_core as c

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def ist(hour, minute=0, day=4):
    """A fixed IST time on 4 Dec 2026, returned in UTC as the server stores it."""
    local = dt.datetime(2026, 12, day, hour, minute, tzinfo=IST)
    return local.astimezone(dt.timezone.utc)


def as_ist(utc_value):
    return utc_value.astimezone(IST)


# ---------------------------------------------------------------- quiet hours

@pytest.mark.parametrize('hour, quiet', [(8, False), (9, False), (20, False), (21, True), (23, True), (0, True), (6, True), (7, False)])
def test_default_quiet_hours_are_9pm_to_7am(hour, quiet):
    assert c.is_quiet(ist(hour), c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END) is quiet


def test_quiet_hours_can_be_set_per_person():
    # A person who works nights can move the window.
    assert c.is_quiet(ist(23), 23, 6) is True
    assert c.is_quiet(ist(12), 23, 6) is False


# ---------------------------------------------------------------- delivery time

def test_normal_alert_at_night_waits_until_seven_am_ist():
    at, held = c.plan_delivery('normal', ist(22, 15), c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END)
    assert held is True
    assert as_ist(at) == dt.datetime(2026, 12, 5, 7, 0, tzinfo=IST)


def test_normal_alert_just_after_midnight_waits_until_seven_am_same_day():
    at, held = c.plan_delivery('normal', ist(0, 30, day=5), c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END)
    assert held is True
    assert as_ist(at) == dt.datetime(2026, 12, 5, 7, 0, tzinfo=IST)


def test_needs_action_at_night_also_waits_only_urgent_breaks_through():
    now = ist(22, 15)
    at, held = c.plan_delivery('needs_action', now, c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END)
    assert held is True and as_ist(at).hour == 7
    at, held = c.plan_delivery('urgent', now, c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END)
    assert held is False and at == now


def test_daytime_alert_is_delivered_at_once():
    now = ist(11, 5)
    at, held = c.plan_delivery('normal', now, c.DEFAULT_QUIET_START, c.DEFAULT_QUIET_END)
    assert held is False and at == now


def test_unknown_urgency_is_refused():
    with pytest.raises(ValueError, match='urgency'):
        c.plan_delivery('loud', ist(11), 21, 7)


# ---------------------------------------------------------------- one event, one channel

def test_every_event_is_in_app_until_push_is_built():
    for urgency in c.URGENCIES:
        assert c.channel_for(urgency, push_ready=False) == 'inbox'


def test_once_push_is_ready_only_needs_action_and_urgent_go_to_push():
    assert c.channel_for('normal', push_ready=True) == 'inbox'
    assert c.channel_for('needs_action', push_ready=True) == 'push'
    assert c.channel_for('urgent', push_ready=True) == 'push'


# ---------------------------------------------------------------- lock-screen title

@pytest.mark.parametrize('title', ['Site report due for Project 4', 'Time to check in', 'Holiday on Monday'])
def test_safe_titles_pass(title):
    assert c.lock_screen_title_problems(title) == []


@pytest.mark.parametrize('title', ['Payment of ₹2,40,000 waiting', 'Rs. 24000 due', 'INR 5 lakh approval', 'Bill 1,25,000', 'Amount 24000'])
def test_titles_with_money_are_refused(title):
    assert c.lock_screen_title_problems(title), title


def test_empty_or_long_title_is_refused():
    assert c.lock_screen_title_problems('') != []
    assert c.lock_screen_title_problems('x' * (c.TITLE_MAX + 1)) != []


def test_title_over_limit_message_is_plain_english():
    problems = c.lock_screen_title_problems('Payment of ₹2,40,000 waiting')
    assert any('amount' in p.lower() for p in problems)


# ---------------------------------------------------------------- preferences

def test_quiet_hours_must_be_whole_hours_from_0_to_23():
    c.check_quiet_hours(21, 7)
    with pytest.raises(ValueError):
        c.check_quiet_hours(24, 7)
    with pytest.raises(ValueError):
        c.check_quiet_hours(21, -1)
    with pytest.raises(ValueError):
        c.check_quiet_hours(True, 7)
    c.check_quiet_hours(21, 21)   # the same hour twice means no quiet hours, as the bell tells people
    assert c.plan_delivery('normal', ist(23), 21, 21) == (ist(23), False)
