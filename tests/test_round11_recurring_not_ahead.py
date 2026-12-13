"""Round 11: a recurring template drafts an entry only once its period has come, like Zoho's recurring bills.

Before, pressing Generate Draft again went on to next month's bill, dated in the future. The draft then could not
be approved (bills and journals cannot be posted with a future date), so it only sat in the Inbox.
Fictional data only."""
from datetime import timedelta

from studioos.chart_of_accounts import local_today
from tests.conftest import write
from tests.test_recurring_schedule import _template


def test_the_next_period_is_not_drafted_before_its_day(admin):
    start = (local_today() - timedelta(days=1)).isoformat()
    entry_id = _template(admin, next_run=start)
    first = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert first.status_code == 200, first.text
    nxt = first.json()['next_run_date']
    assert nxt > local_today().isoformat()
    again = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert again.status_code == 422, again.text
    assert again.json()['detail'] == (f'The next copy of this template is due on {nxt}. '
                                      'It can be drafted on or after that day.')
    listed = [e for e in admin.get('/api/books/recurring').json()['entries'] if e['id'] == entry_id][0]
    assert listed['next_run_date'] == nxt and listed['due'] is False


def test_a_template_starting_in_the_future_waits_for_its_first_day(admin):
    entry_id = _template(admin, next_run=(local_today() + timedelta(days=3)).isoformat())
    listed = [e for e in admin.get('/api/books/recurring').json()['entries'] if e['id'] == entry_id][0]
    assert listed['due'] is False
    r = write(admin, 'post', f'/api/books/recurring/{entry_id}/generate-draft', {})
    assert r.status_code == 422, r.text


def test_the_page_shows_a_waiting_template_as_not_due():
    from pathlib import Path
    src = Path('studioos/static/reports.js').read_text()
    assert 'r.due === false' in src and 'Due on' in src
