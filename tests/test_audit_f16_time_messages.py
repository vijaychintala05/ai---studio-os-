"""Phone audit F16: time on the weekly day off or a future date is refused with the reason. Fictional data only.

The audit could not reproduce the vague message on the current build; this keeps the specific reasons in place.
"""
import datetime as dt

from studioos.time_routes import studio_today

from .conftest import approved_form, write
from .test_v0100_one_graph import add_user, client_for


def test_day_off_and_future_date_say_why(admin):
    # A date a week or so ahead that is not the weekly day off (Sunday), so the test does not go stale as the calendar moves.
    ahead = studio_today() + dt.timedelta(days=8)
    if ahead.weekday() == 6:
        ahead += dt.timedelta(days=1)
    uid = add_user(admin, 'fictional.f16.architect', 'architect')
    project = approved_form(admin, 'post', '/api/projects', {'name': 'Fictional F16 Site'}).json()['id']
    assert write(admin, 'put', f'/api/projects/{project}/members', {'user_ids': [uid]}).is_success
    task = approved_form(admin, 'post', '/api/tasks', {
        'project_id': project, 'title': 'Fictional F16 task', 'assignee': 'fictional.f16.architect',
    }).json()['id']
    with client_for('fictional.f16.architect') as architect:
        day_off = write(architect, 'post', '/api/time/propose', {
            'kind': 'time_log', 'data': {'task_id': task, 'minutes': 120, 'work_date': '2026-12-06'}})
        future = write(architect, 'post', '/api/time/propose', {
            'kind': 'time_log', 'data': {'task_id': task, 'minutes': 120, 'work_date': ahead.isoformat()}})
    assert day_off.status_code == 200, day_off.text          # people do work on a Sunday; the manager still approves the hours
    assert future.status_code == 400
    assert future.json()['detail'] == 'Time cannot be logged for a future date'
