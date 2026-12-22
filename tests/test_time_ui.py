"""Time screens (timework.js): drafts for time, leave, decisions, holidays and rates, using the server's field names."""
from studioos.time_rules import TIME_FIELDS
from tests.conftest import write
from tests.gk_harness import assert_wired, needs_node, run

SETUP = r"""
// The gap-screen harness does not load app.js; provide its per-form key helper.
let formKeySequence = 0;
const formRequestKey = () => "form-" + String(++formKeySequence).padStart(32, "0");
state.users = [{id: 1, display_name: 'Fictional Owner', active: true}, {id: 2, display_name: 'Fictional Architect', active: true}];
state.tasks = [{id: 5, title: 'Fictional drawing', status: 'open'}];
replies['/api/time/entries'] = [{id: 30, user_id: 1, task_id: 5, work_date: '2026-10-01', minutes: 90, status: 'draft'}];
replies['/api/time/entries?status=submitted'] = [{id: 31, user_id: 2, activity: 'Site visit', work_date: '2026-10-02', minutes: 60, status: 'submitted', note: ''},
                                                 {id: 32, user_id: 1, activity: 'Office', work_date: '2026-10-02', minutes: 30, status: 'submitted', note: ''}];
replies['/api/time/calendar'] = {holidays: [{id: 4, date: '2026-12-25', name: 'Fictional holiday'}], leave: [{id: 8, user_id: 1, start_date: '2026-11-01', end_date: '2026-11-02', kind: 'sick'}]};
replies['/api/time/settings'] = {time_daily_limit_minutes: 720, time_weekly_limit_minutes: 3600, work_daily_capacity_minutes: 480, work_monthly_hours: 200, work_week_off: [6]};
replies['/api/time/rates'] = [{id: 1, user_id: 2, rate_paise_per_hour: 45000, effective_from: '2026-04-01'}];
replies['/api/time/propose'] = {ticket_id: 70};
const sent = () => calls.filter(c => c[0] === '/api/time/propose').map(c => c[2]);
"""


def check_fields(drafts):
    for draft in drafts:
        extra = set(draft['data']) - TIME_FIELDS[draft['kind']]
        assert not extra, (draft['kind'], extra)


@needs_node
def test_time_edit_uses_the_entries_shown_by_home():
    got = run(['timework.js'], SETUP + r"""
(async () => {
  state.nw = {time: {entries: replies['/api/time/entries']}};
  await GK_SCREENS._any.submit.editTime({dataset: {id: '30'}, values: {
    task_id: '5', activity: '', work_date: '2026-10-01', hours: '1.5', note: 'Updated note'
  }});
  console.log(JSON.stringify(sent()));
})();
""")
    assert got[0]['data'] == {'entry_id': 30, 'note': 'Updated note'}


@needs_node
def test_my_time_panels_and_drafts():
    got = run(['timework.js'], SETUP + r"""
(async () => {
  const page = await settle(twMyPanels);
  const any = GK_SCREENS._any;
  await any.submit.add({values: {task_id: '5', activity: '', work_date: '2026-10-03', hours: '1.5', note: 'x'}});
  await any.submit.estimate({values: {task_id: '5', hours: '4'}});
  await any.click.submit({dataset: {id: '30'}});
  await any.click.edit({dataset: {id: '30'}});   // opens the entry's form, filled in; only the changed hours are sent
  await settle(twMyPanels);                       // the panel shows that form, from the entries it loaded
  await any.submit.editTime({dataset: {id: '30'}, values: {work_date: '2026-10-01', hours: '2', note: ''}});
  await any.click.cancelLeave({dataset: {id: '8'}});
  await any.submit.add({values: {task_id: '5', activity: 'also', work_date: '2026-10-03', hours: '1', note: ''}});
  console.log(JSON.stringify({page, sent: sent(), both: twTimeDraft().error}));
})();
""")
    assert 'data-gk-click="submit"' in got['page'] and 'Fictional drawing' in got['page'] and 'Sick' in got['page']
    assert [d['kind'] for d in got['sent']] == ['time_log', 'task_estimate', 'time_submit', 'time_edit', 'leave_cancel']
    assert got['sent'][0]['request_key'] == 'form-' + '0' * 31 + '1'
    assert got['sent'][0]['data'] == {'task_id': 5, 'work_date': '2026-10-03', 'minutes': 90, 'note': 'x', 'source': 'manual'}
    assert got['sent'][3]['data'] == {'entry_id': 30, 'minutes': 120}
    assert 'Choose one' in got['both']
    check_fields(got['sent'])


@needs_node
def test_managers_decide_other_peoples_time_only():
    got = run(['timework.js'], SETUP + r"""
(async () => {
  const page = await settle(twSheetsView);
  state.user.role = 'manager';
  const managerPage = await settle(twSheetsView);
  GK_SCREENS._any.click.dcNext({dataset: {key: 'tw:sheets'}});    // the next card is the manager's own time
  const managerOwn = await settle(twSheetsView);
  GK_SCREENS._any.click.dcPrev({dataset: {key: 'tw:sheets'}});
  state.user.role = 'admin';
  const s = GK_SCREENS.timesheets.click;
  await s.approve({dataset: {id: '31'}});
  replies.reason = 'Wrong day';
  await s.back({dataset: {id: '31'}});
  await s.reject({dataset: {id: '31'}});
  console.log(JSON.stringify({page, managerPage, managerOwn, sent: sent()}));
})();
""")
    # Design change: one card at a time instead of a table. The first card is someone else's time, so it has the
    # buttons; the owner may decide on their own time (as the server allows); a manager needs someone else for theirs.
    assert '2 need your decision' in got['page'] and 'Fictional Architect' in got['page'] or 'Site visit' in got['page']
    assert got['page'].count('data-gk-click="approve"') == 1 and 'Your own time' not in got['page']
    assert got['managerPage'].count('data-gk-click="approve"') == 1
    assert 'Your own time' in got['managerOwn'] and got['managerOwn'].count('data-gk-click="approve"') == 0
    assert [d['kind'] for d in got['sent']] == ['time_approve', 'time_send_back', 'time_reject']
    check_fields(got['sent'])


@needs_node
def test_working_time_settings():
    # The limits and days off are one form, asked in hours, and only what changed is sent as one change request.
    got = run(['timework.js'], SETUP + r"""
replies['/api/time/propose-settings'] = {ticket_id: 77, state: 'pending'};
(async () => {
  const page = await settle(twSettingsView);
  const s = GK_SCREENS.worktime.submit;
  const form = {values: {work_daily_capacity_minutes: '8', time_daily_limit_minutes: '10', time_weekly_limit_minutes: '60',
                         work_monthly_hours: '208', day5: '5', day6: '6'}};
  await s.limits(form);
  await settle(twSettingsView);                        // the screen reads the settings again after a request
  await s.limits({values: {work_daily_capacity_minutes: '8', time_daily_limit_minutes: '12', time_weekly_limit_minutes: '60',
                           work_monthly_hours: '200', day6: '6'}});   // exactly what is saved: nothing is sent
  let refused = '';
  try { await s.limits({values: {...form.values, time_daily_limit_minutes: 'ten'}}); } catch (e) { refused = e.message; }
  await s.holiday({values: {date: '2026-12-31', name: 'Fictional'}});
  await s.rate({values: {user_id: '2', rupees: '450.50', effective_from: '2026-12-01'}});
  await GK_SCREENS.worktime.click.unholiday({dataset: {id: '4'}});
  const settings = calls.filter(c => c[0] === '/api/time/propose-settings').map(c => c[2]);
  console.log(JSON.stringify({page, sent: sent(), settings, refused}));
})();
""")
    page = got['page']
    assert 'Sunday' in page and 'Fictional holiday' in page and 'Rs 450' in page
    assert 'Working hours in a day' in page and '(minutes)' not in page and 'Draft change' not in page
    assert 'value="12"' in page and 'value="8"' in page                    # 720 and 480 minutes shown as hours
    assert got['settings'] == [{'changes': [{'key': 'time_daily_limit_minutes', 'value': 600},
                                            {'key': 'work_monthly_hours', 'value': 208},
                                            {'key': 'work_week_off', 'value': [5, 6]}]}]   # one request, only the changes
    assert 'give a number of hours' in got['refused']
    assert got['sent'][0]['data'] == {'date': '2026-12-31', 'name': 'Fictional'}
    assert got['sent'][1]['data'] == {'user_id': 2, 'rate_paise_per_hour': 45050, 'effective_from': '2026-12-01'}
    check_fields(got['sent'])


def test_the_whole_settings_form_is_one_change_request_checked_by_the_same_rule(admin):
    r = write(admin, 'post', '/api/time/propose-settings', {'changes': [
        {'key': 'time_daily_limit_minutes', 'value': 600}, {'key': 'work_week_off', 'value': [5, 6]}]})
    assert r.status_code == 200, r.text
    ticket = admin.get(f"/api/tickets/{r.json()['ticket_id']}").json()
    assert [i['item_type'] for i in ticket['items']] == ['time_setting', 'time_setting'] and ticket['status'] != 'committed'
    bad = write(admin, 'post', '/api/time/propose-settings', {'changes': [{'key': 'time_daily_limit_minutes', 'value': 5}]})
    assert bad.status_code == 400 and 'from 1 to 24 hours' in bad.json()['detail']
    twice = write(admin, 'post', '/api/time/propose-settings', {'changes': [{'key': 'work_monthly_hours', 'value': 200}] * 2})
    assert twice.status_code == 400


def test_wired():
    assert_wired('timework.js', 'timesheets', accounts=False)
    assert_wired('timework.js', 'worktime', accounts=False)


@needs_node
def test_note_only_edit_preserves_a_quarter_hour_and_one_minute():
    got = run(['timework.js'], SETUP + r"""
(async () => {
  const [entry] = replies['/api/time/entries'];
  await settle(twMyPanels);
  for (const minutes of [1, 15, 75]) {
    entry.minutes = minutes;
    await settle(twMyPanels);
    const hours = twEditForm(entry).match(/name="hours" value="([^"]+)"/)[1];
    await twAny.submit.editTime({dataset: {id: '30'}, values: {hours, note: 'Fictional note correction'}});
  }
  console.log(JSON.stringify(sent()));
})();
""")
    assert [draft['data'] for draft in got] == [
        {'entry_id': 30, 'note': 'Fictional note correction'}
    ] * 3


@needs_node
def test_time_submit_ignores_a_second_click_while_pending():
    run(['timework.js'], SETUP + r"""
(async () => {
  let release;
  replies['/api/time/propose'] = new Promise(resolve => { release = resolve; });
  const button = {dataset: {id: '30'}, disabled: false};
  const first = twAny.click.submit(button);
  const second = twAny.click.submit({dataset: button.dataset});
  assert.equal(sent().length, 1);
  assert.equal(button.disabled, true);
  release({direct_saved: true});
  await Promise.all([first, second]);
  console.log(JSON.stringify(true));
})();
""")


@needs_node
def test_time_form_retains_unsaved_values_after_bad_date():
    got = run(['timework.js'], SETUP + r"""
(async () => {
  const values = {task_id: '5', work_date: '2099-10-01', hours: '1.25', note: 'Fictional takeoff'};
  replies['/api/time/propose'] = Promise.reject(new Error('Time cannot be logged for a future date.'));
  try { await twAny.submit.add({values}); } catch (_) {}
  const page = await settle(twMyPanels);
  console.log(JSON.stringify(page));
})();
""")
    assert 'value="1.25"' in got
    assert 'value="2099-10-01"' in got
    assert 'Fictional takeoff' in got
