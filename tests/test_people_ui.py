"""People screens (people.js): directory, org chart, one person and the work calendar draft changes with the server's
field names, and show only what the server sent. Fictional people only."""
from studioos.people_rules import PEOPLE_FIELDS
from studioos.time_rules import TIME_FIELDS
from tests.gk_harness import assert_wired, needs_node, run

SETUP = r"""
replies['/api/people'] = {can_edit: true, is_owner: true, people: [
  {id: 1, name: 'Fictional Owner', designation: 'Principal', department: 'Studio', manager_id: null, manager_name: '', work_location: 'Head office', work_state_name: 'Karnataka', status: 'active', status_label: 'Working'},
  {id: 2, name: 'Fictional Lead', designation: 'Studio lead', department: 'Design', manager_id: 1, manager_name: 'Fictional Owner', work_location: '', work_state_name: '', status: 'active', status_label: 'Working'},
  {id: 3, name: 'Fictional Supervisor', designation: 'Site supervisor', department: 'Execution', manager_id: 2, manager_name: 'Fictional Lead', work_location: '', work_state_name: '', status: 'exited', status_label: 'Left the firm', login_still_on: true},
  {id: 4, name: 'Loop A', designation: '', department: '', manager_id: 5, status: 'active', status_label: 'Working'},
  {id: 5, name: 'Loop B', designation: '', department: '', manager_id: 4, status: 'active', status_label: 'Working'}]};
replies['/api/people/2'] = {self: false, can_edit: true, is_owner: true, reports: [{id: 3, name: 'Fictional Supervisor'}],
  person: {id: 2, name: 'Fictional Lead', designation: 'Studio lead', department: 'Design', manager_id: 1, manager_name: 'Fictional Owner',
           work_state: 'KA', work_state_name: 'Karnataka', work_location: '', status: 'active', status_label: 'Working', employee_code: 'FIC-2',
           employment_type: 'permanent', employment_type_label: 'Permanent', joining_date: '2024-01-01', email: '', phone: '', last_working_day: ''},
  emergency_contact: {name: 'Fictional Kin', phone: '+91 90000 00000'}, daily_minutes: null,
  jobs: [{effective_from: '2025-04-01', designation: 'Studio lead', department: 'Design', manager_name: 'Fictional Owner', work_location: '', work_state_name: 'Karnataka', reason: 'Fictional promotion', opening: false},
         {effective_from: '2024-01-01', designation: 'Designer', department: 'Design', manager_name: '', work_location: '', work_state_name: '', reason: '', opening: true}],
  work: {month: '2026-06', open_tasks: 4, logged_minutes: 6000, capacity_minutes: 12000, use_percent: 50, leave_days_this_year: 3},
  cost: {year: 2026, monthly_hours: 208, hourly_cost_paise: 20000, cost_per_productive_hour_paise: 24500, productive_hours_a_month: 169.8,
         working_days: 300, paid_leave_days: 0, leave_policy_set: false, state_set: true, daily_minutes: 480},
  salary: {monthly_salary_paise: 4160000}, pay_history: [{effective_from: '2024-01-01', monthly_salary_paise: 4160000, reason: 'Fictional joining pay'}]};
replies['/api/people/choices'] = {employment_types: [{code: 'permanent', name: 'Permanent'}], statuses: [{code: 'active', name: 'Working'}, {code: 'exited', name: 'Left the firm'}],
  firm_states: [{code: 'KA', name: 'Karnataka'}], managers: [{id: 1, name: 'Fictional Owner'}, {id: 2, name: 'Fictional Lead'}]};
replies['/api/people/calendar?year=2026'] = {year: 2026, off_weekdays: [6], daily_minutes: 480, monthly_hours: 208, is_owner: true, can_edit_holidays: true,
  working_days: {firm: 300, KA: 299}, firm_states: [{code: 'KA', name: 'Karnataka'}], all_states: [{code: 'KA', name: 'Karnataka'}, {code: 'TS', name: 'Telangana'}],
  holidays: [{id: 9, date: '2026-11-01', name: 'Fictional state day', state: 'KA', state_name: 'Karnataka', half_day: false},
             {id: 10, date: '2026-10-20', name: 'Fictional half day', state: null, state_name: '', half_day: true}], leave_policy: null};
const LEAVE = {person: {id: 1, name: 'Fictional Owner'}, self: true, is_owner: true,
  leave_types: ['Casual', 'Sick', 'Earned', 'Comp-off', 'Loss of pay'],
  balances: {year: 2026, policy_set: true, monthly_limit: 2, other_leave_days: 1, types: [
    {type: 'Casual', allowed: 8, taken: 2, waiting: 1, left: 5, carried_in: 0, has_balance: true},
    {type: 'Earned', allowed: 14, taken: 0, waiting: 0, left: 14, carried_in: 6, has_balance: true},
    {type: 'Comp-off', allowed: 1.5, taken: 0, waiting: 0, left: 1.5, carried_in: 0, has_balance: true},
    {type: 'Loss of pay', taken: 0, waiting: 0, has_balance: false}]},
  attendance: {month: '2026-06', counts: {present: 9, leave: 2, no_time: 1}, days: [
    {date: '2026-06-01', weekday: 'Mon', status: 'leave', label: 'Casual', minutes: 0},
    {date: '2026-06-02', weekday: 'Tue', status: 'no_time', label: 'No time logged', minutes: 0},
    {date: '2026-06-07', weekday: 'Sun', status: 'off_worked', label: 'Worked on a weekly off', minutes: 300},
    {date: '2026-06-30', weekday: 'Tue', status: 'future', label: '', minutes: 0}]}};
replies['/api/people/1/leave?year=2026&month=2026-06'] = LEAVE;
replies['/api/people/2/leave?year=2026&month=2026-06'] = LEAVE;
replies['/api/people/requests'] = {can_decide: true,
  to_decide: [{ticket_id: 90, item_id: 1, user_id: 3, name: 'Fictional Supervisor', leave_type: 'Sick', from_date: '2026-06-22', to_date: '2026-06-22', reason: 'Fictional fever'}],
  mine: [{leave_id: 7, leave_type: 'Casual', from_date: '2026-06-29', to_date: '2026-06-29', status: 'approved'},
         {leave_id: 6, leave_type: 'Casual', from_date: '2026-06-01', to_date: '2026-06-01', status: 'approved'},
         {ticket_id: 91, leave_type: 'Casual', from_date: '2026-07-06', to_date: '2026-07-06', status: 'waiting'}],
  claims: {pending: [{date: '2026-06-03', amount_paise: 45000, note: 'Fictional cab'}], rejected: [], paid: []}};
replies['/api/people/leave?month=2026-06'] = {month: '2026-06', can_decide: true, leave: [
  {user_id: 3, name: 'Fictional Supervisor', from_date: '2026-06-22', to_date: '2026-06-22', leave_type: 'Sick', state: 'waiting'}]};
replies['/api/people/leave/ask'] = {ticket_id: 92};
replies['/api/people/leave/7/cancel'] = {ticket_id: 93};
replies['/api/people/propose'] = {ticket_id: 80};
replies['/api/time/propose'] = {ticket_id: 81};
const sent = url => calls.filter(c => c[0] === url).map(c => c[2]);
"""


def check_fields(drafts, fields):
    for draft in drafts:
        extra = set(draft['data']) - fields[draft['kind']]
        assert not extra, (draft['kind'], extra)


@needs_node
def test_directory_and_org_chart():
    got = run(['people.js'], SETUP + r"""
(async () => {
  const page = await settle(pePeopleView);
  state.gk.ui.peLeavers = true;
  const all = pePeopleView();
  console.log(JSON.stringify({page, all}));
})();
""")
    assert 'Fictional Lead' in got['page'] and 'Fictional Supervisor' in got['page']          # shown in the attention list
    assert 'Needs your attention' in got['page'] and 'can still sign in' in got['page']
    assert 'report to each other in a loop' in got['page']                                    # a loop never hangs the chart
    assert got['all'].count('Fictional Supervisor') > got['page'].count('Fictional Supervisor')
    assert 'data-gk-click="openPerson" data-id="2"' in got['page']


@needs_node
def test_person_page_and_drafts():
    got = run(['people.js'], SETUP + r"""
(async () => {
  state.gk.ui.personId = 2;
  const page = await settle(pePersonView);
  const s = GK_SCREENS.person.submit;
  await s.job({dataset: {id: '2'}, values: {effective_from: '2026-07-01', designation: 'Senior lead', department: 'Design', manager_id: '1',
               work_state: 'KA', work_location: 'Head office', daily_hours: '', reason: 'Fictional'}});
  await s.details({dataset: {id: '2'}, values: {employee_code: 'FIC-2', employment_type: 'permanent', status: 'active', last_working_day: '',
                   emergency_contact_name: 'Fictional Kin', emergency_contact_phone: '+91 90000 00000'}});
  await s.pay({dataset: {id: '2'}, values: {rupees: '45,000', effective_from: '2026-07-01', reason: 'Fictional raise'}});
  let bad = '';
  try { await s.job({dataset: {id: '2'}, values: {effective_from: '2026-07-01', daily_hours: '75'}}); } catch (e) { bad = e.message; }
  console.log(JSON.stringify({page, people: sent('/api/people/propose'), time: sent('/api/time/propose'), bad}));
})();
""")
    page = got['page']
    for words in ('Fictional Kin', 'Job history', 'When the login was made', 'Cost per productive hour', 'Pay history', 'Fictional joining pay',
                  '50% of the time they can work', 'no leave policy is set for 2026', 'Draft job change'):
        assert words in page, words
    assert [d['kind'] for d in got['people']] == ['person_job_change', 'person_profile_set']
    job = got['people'][0]['data']                              # only what is different is sent: the manager stays as it was
    assert job['designation'] == 'Senior lead' and 'manager_id' not in job and 'daily_minutes' not in job
    assert got['time'] == [{'kind': 'staff_salary_set', 'data': {'user_id': 2, 'monthly_salary_paise': 4500000, 'effective_from': '2026-07-01', 'reason': 'Fictional raise'}}]
    assert 'from 1 to 24' in got['bad']
    check_fields(got['people'], PEOPLE_FIELDS)
    check_fields(got['time'], TIME_FIELDS)


@needs_node
def test_person_page_shows_only_what_the_server_sent():
    got = run(['people.js'], SETUP + r"""
(async () => {
  replies['/api/people/3'] = {self: false, can_edit: false, is_owner: false, reports: [],
    person: {id: 3, name: 'Fictional Supervisor', designation: 'Site supervisor', department: 'Execution', manager_id: 2, manager_name: 'Fictional Lead',
             work_state: null, work_state_name: '', work_location: '', status: 'active', status_label: 'Working', employee_code: '', employment_type: '',
             employment_type_label: '', joining_date: '', email: '', phone: ''}};
  state.gk.ui.personId = 3;
  console.log(JSON.stringify({page: await settle(pePersonView)}));
})();
""")
    for words in ('Job history', 'Cost per', 'Pay history', 'Emergency contact', 'Draft job change'):
        assert words not in got['page'], words


@needs_node
def test_work_calendar_drafts():
    got = run(['people.js'], SETUP + r"""
(async () => {
  const page = await settle(peCalendarView);
  const s = GK_SCREENS.workcalendar.submit;
  await s.holiday({values: {date: '2026-12-01', name: 'Fictional state day', state: 'KA', half_day: 'yes'}});
  await s.holiday({values: {date: '2026-12-02', name: 'Fictional firm day', state: ''}});
  await s.states({values: {st_TS: 'TS', st_KA: 'KA'}});
  await s.leavePolicy({dataset: {year: '2026'}, values: {name0: 'Fictional leave', days0: '12', carry0: '', name1: '', days1: ''}});
  let bad = '';
  try { await s.leavePolicy({dataset: {year: '2026'}, values: {name0: 'Fictional leave', days0: ''}}); } catch (e) { bad = e.message; }
  await GK_SCREENS.workcalendar.click.unholiday({dataset: {id: '9'}});
  console.log(JSON.stringify({page, people: sent('/api/people/propose'), time: sent('/api/time/propose'), bad}));
})();
""")
    page = got['page']
    for words in ('Working days in Karnataka', 'Fictional state day', 'Half day', 'Not set for 2026', 'Draft states', 'Draft leave policy for 2026'):
        assert words in page, words
    assert got['time'][0] == {'kind': 'holiday_add', 'data': {'date': '2026-12-01', 'name': 'Fictional state day', 'state': 'KA', 'half_day': True}}
    assert got['time'][1]['data'] == {'date': '2026-12-02', 'name': 'Fictional firm day', 'state': None, 'half_day': False}
    assert got['time'][2] == {'kind': 'holiday_remove', 'data': {'holiday_id': 9}}
    assert got['people'] == [{'kind': 'people_states_set', 'data': {'states': ['KA', 'TS']}},
                             {'kind': 'people_leave_policy_set', 'data': {'year': 2026, 'types': [{'name': 'Fictional leave', 'yearly_days': 12, 'carry_forward_max': None}],
                                                                                      'monthly_limit': None, 'comp_off_expiry_days': None}}]
    assert 'whole number' in got['bad']
    check_fields(got['people'], PEOPLE_FIELDS)
    check_fields(got['time'], TIME_FIELDS)


def test_people_screens_are_wired():
    assert_wired('people.js', 'people')
    assert_wired('people.js', 'workcalendar')


@needs_node
def test_leave_screen_asks_cancels_and_shows_balances():
    got = run(['people.js'], SETUP + r"""
(async () => {
  const page = await settle(peLeaveView);
  const s = GK_SCREENS.leave;
  await s.submit.ask({setAttribute() {}, querySelector() {return null;}, values: {leave_type: 'Earned', from_date: '2026-07-13', to_date: '2026-07-14', reason: 'Fictional trip'}});
  await s.click.cancelLeave({dataset: {id: '7'}});
  await GK_SCREENS.person.submit.adjust({dataset: {id: '2', year: '2026'}, values: {leave_type: 'Earned', days: '-1.5', note: 'Fictional correction'}});
  let bad = '';
  try { await GK_SCREENS.person.submit.adjust({dataset: {id: '2', year: '2026'}, values: {leave_type: 'Earned', days: '0.3', note: 'x'}}); } catch (e) { bad = e.message; }
  state.gk.ui.personId = 2;
  const person = await settle(pePersonView);
  console.log(JSON.stringify({page, person, ask: sent('/api/people/leave/ask'), cancel: sent('/api/people/leave/7/cancel'),
                              people: sent('/api/people/propose'), bad}));
})();
""")
    page = got['page']
    for words in ('Up to 2 days a month', '1 day of leave was saved without a leave type', 'Carried in from last year: Earned 6 days',
                  'Fictional Supervisor', 'Review', 'Waiting for a decision', 'Fictional cab', 'No time logged', 'Worked on a weekly off'):
        assert words.lower() in page.lower(), words
    assert page.count('data-gk-click="cancelLeave"') == 1             # only approved leave still to come can be cancelled
    assert got['ask'] == [{'leave_type': 'Earned', 'from_date': '2026-07-13', 'to_date': '2026-07-14', 'reason': 'Fictional trip'}]
    assert got['cancel'] == [{}]
    assert got['people'] == [{'kind': 'people_leave_adjust', 'data': {'user_id': 2, 'year': 2026, 'leave_type': 'Earned', 'days': -1.5,
                                                                       'note': 'Fictional correction'}}]
    assert 'half days' in got['bad']
    check_fields(got['people'], PEOPLE_FIELDS)
    assert 'Draft balance change for 2026' in got['person'] and 'Leave in 2026' in got['person']


@needs_node
def test_leave_screen_half_days_fixes_and_comp_off_notes():
    got = run(['people.js'], SETUP + r"""
(async () => {
  LEAVE.fix_statuses = {present: 'Present', half_day: 'Present half the day', absent: 'Absent'};
  LEAVE.can_decide = true;
  LEAVE.balances.types[0].prorated_from = '2026-03-10';
  LEAVE.balances.types[0].this_year_days = 6.5;
  Object.assign(LEAVE.balances.types[2], {expiry_days: 30, expired: 1, expiring: [{earned_on: '2026-06-07', lapses_on: '2026-07-07', days: 0.5}]});
  LEAVE.attendance.days.push({date: '2026-06-03', weekday: 'Wed', status: 'half_leave', label: 'Half-day leave: Casual, first half', minutes: 240},
                             {date: '2026-06-04', weekday: 'Thu', status: 'present', label: 'Present (fixed: Fictional site day)', minutes: 0});
  replies['/api/people/requests'].to_decide.push({kind: 'attendance', ticket_id: 94, user_id: 3, name: 'Fictional Supervisor', date: '2026-06-02',
                                                  fix: 'Present', reason: 'Fictional site day'});
  replies['/api/people/attendance/fix'] = {ticket_id: 95};
  const page = await settle(peLeaveView);
  const s = GK_SCREENS.leave.submit;
  await s.ask({setAttribute() {}, querySelector() {return null;}, values: {leave_type: 'Casual', from_date: '2026-07-13', to_date: '2026-07-13', half_day: 'second', reason: ''}});
  await s.fix({dataset: {id: '1'}, values: {date: '2026-06-02', status: 'present', note: 'Fictional site day'}});
  await GK_SCREENS.person.submit.fix({dataset: {id: '2'}, values: {date: '2026-06-02', status: 'absent', note: 'Fictional absence'}});
  console.log(JSON.stringify({page, ask: sent('/api/people/leave/ask'), fix: sent('/api/people/attendance/fix')}));
})();
""")
    page = got['page']
    for words in ('Half-day leave: Casual, first half', 'Present (fixed: Fictional site day)', 'Attendance: Present',
                  'Joined on 2026-03-10', 'Casual 6.5 days', 'Comp-off lapses 30 days', '1 day of comp-off lapsed unused',
                  'lapses on 2026-07-07', 'Ask for a fix', 'Second half'):
        assert words in page, words
    assert got['ask'] == [{'leave_type': 'Casual', 'from_date': '2026-07-13', 'to_date': '2026-07-13', 'reason': '', 'half_day': 'second'}]
    assert got['fix'] == [{'user_id': 1, 'date': '2026-06-02', 'status': 'present', 'note': 'Fictional site day'},
                          {'user_id': 2, 'date': '2026-06-02', 'status': 'absent', 'note': 'Fictional absence'}]


@needs_node
def test_leave_calendar_switches_policy_and_request_uses_first_day_year():
    got = run(['people.js'], SETUP + r"""
(async () => {
  const next = {...LEAVE, leave_types: ['Fictional 2027 leave', 'Loss of pay'],
    balances: {...LEAVE.balances, year: 2027}, attendance: {...LEAVE.attendance, month: '2027-01'}};
  replies['/api/people/1/leave?year=2027&month=2027-01'] = next;
  replies['/api/people/1/leave?year=2027'] = next;
  replies['/api/people/leave?month=2027-01'] = {leave: []};
  GK_SCREENS.leave.click.month({dataset:{month:'2027-01'}});
  const january = await settle(peLeaveView);
  GK_SCREENS.leave.click.month({dataset:{month:'2026-06'}});
  const values = {from_date: '2027-01-04', to_date: '2027-01-05', leave_type: 'Casual', reason: 'Keep my reason'};
  GK_SCREENS.leave.change?.leaveDate?.({form: {dataset: {gkSubmit: 'ask'}, values}});
  const askAhead = await settle(peLeaveView);
  console.log(JSON.stringify({january, askAhead}));
})();
""")
    assert 'My leave in 2027' in got['january']
    assert 'value="Fictional 2027 leave"' in got['january']
    assert 'My leave in 2026' in got['askAhead']
    assert 'value="Fictional 2027 leave"' in got['askAhead']
    assert 'value="Keep my reason"' in got['askAhead']


@needs_node
def test_attendance_rejection_keeps_the_date_and_note_until_success():
    got = run(['people.js'], SETUP + r"""
(async () => {
  LEAVE.fix_statuses = {present: 'Present'};
  await settle(peLeaveView);
  const s = GK_SCREENS.leave;
  const form = {dataset: {id: '1', gkSubmit: 'fix'}, values: {date: '2026-06-14', status: 'present', note: 'Fictional site notes'}};
  let failure = '';
  try { await s.submit.fix(form); } catch (e) { failure = e.message; }
  const afterRejection = peLeaveView();
  replies['/api/people/attendance/fix'] = {ticket_id: 95};
  await s.submit.fix(form);
  const afterSuccess = await settle(peLeaveView);
  console.log(JSON.stringify({failure, afterRejection, afterSuccess}));
})();
""")
    assert got['failure']
    assert 'value="2026-06-14"' in got['afterRejection']
    assert 'value="Fictional site notes"' in got['afterRejection']
    assert 'value="Fictional site notes"' not in got['afterSuccess']


@needs_node
def test_leave_validation_stays_in_form_and_corrected_retry_is_single():
    got = run(['people.js'], SETUP + r"""
(async () => {
  await settle(peLeaveView);
  const button = {disabled: false};
  const form = {setAttribute() {}, querySelector() {return button;}, values: {
    leave_type: 'Casual', from_date: '2026-06-15', to_date: '2026-06-15', half_day: '', reason: 'Fictional appointment'}};
  const normalApi = api;
  let attempts = 0, allow;
  api = async (url, opts) => {
    if (url !== '/api/people/leave/ask') return normalApi(url, opts);
    attempts++;
    if (attempts === 1) throw Object.assign(new Error('Time is already logged <check date>'), {status: 400});
    await new Promise(resolve => { allow = resolve; });
    return normalApi(url, opts);
  };
  const ask = GK_SCREENS.leave.submit.ask;
  await ask(form);
  const invalid = peLeaveView(), retained = peFields('ask');
  form.values = {...form.values, from_date: '2026-06-16', to_date: '2026-06-16', half_day: 'second'};
  button.disabled = false;
  const pending = ask(form);
  const busy = peLeaveView(), disabled = button.disabled;
  await ask(form);   // even if a render replaced the original button, do not submit twice
  allow();
  await pending;
  const after = await settle(peLeaveView);
  console.log(JSON.stringify({invalid, retained, busy, disabled, attempts, after, draft:peFields('ask'),
                              sent:sent('/api/people/leave/ask'), notices:calls.filter(c => c[0] === 'notify')}));
})();
""")
    assert 'role="alert">Time is already logged &lt;check date>' in got['invalid']
    assert got['retained']['reason'] == 'Fictional appointment'
    assert got['retained']['from_date'] == '2026-06-15'
    assert 'aria-busy="true"' in got['busy'] and got['disabled']
    assert 'Time is already logged' not in got['busy']
    assert got['attempts'] == 2
    assert len(got['sent']) == 1 and got['sent'][0]['half_day'] == 'second'
    assert got['sent'][0]['from_date'] == '2026-06-16'
    assert got['draft'] == {} and 'Time is already logged' not in got['after']
    assert not [n for n in got['notices'] if n[2]]


@needs_node
def test_team_form_and_staff_home():
    got = run(['people.js'], SETUP + r"""
(async () => {
  state.view = 'people';
  const screen = GK_SCREENS.people;
  replies['/api/people'].people[0].active = true;
  replies['/api/people'].teams = [{id: 9, name:'Concept Studio', lead_id:1, member_ids:[1,2]}];
  const home = await settle(pePeopleView);
  screen.click.toggleTeam();
  const form = pePeopleView();
  await screen.submit.createTeam({dataset:{},values:{name:'Site team',lead_id:'1',member_1:'1',member_2:'2'}});
  state.user = {id:2,role:'site_engineer'};
  replies['/api/people/2'].can_edit = false;
  gkForget();
  const staff = await settle(pePeopleView);
  console.log(JSON.stringify({home,form,staff,draft:sent('/api/people/propose')[0]}));
})();
""")
    assert 'Concept Studio' in got['home'] and 'Create team' in got['home']
    assert 'member_1' in got['form'] and 'member_3' not in got['form']
    assert got['draft'] == {'kind': 'people_team_create', 'data': {'name': 'Site team', 'lead_id': 1, 'member_ids': [1, 2]}}
    assert 'Switch profile' not in got['staff'] and 'Create team' not in got['staff']
    assert 'Fictional Lead' in got['staff']
