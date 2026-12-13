'use strict';
/* People (phase 1): the directory and org chart, one person's record with their dated job history, and the work
   calendar (state holidays, half days, the states the firm employs people in, and the yearly leave policy).
   People owns every fact about a person; Work and Books only read them. Every change drafts a change request
   (POST /api/people/propose, or /api/time/propose for holidays and pay), and nothing is saved until it is approved.
   What each part shows follows the server: it leaves out what a role may not see. Loaded after gapkit.js. */

const PE_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const PE_LEAVE_ROWS = 6;
const peHours = m => { m = Number(m) || 0; return `${Math.floor(m / 60)} h${m % 60 ? ' ' + (m % 60) + ' min' : ''}`; };
const peDays = n => `${Number(n)} ${Number(n) === 1 ? 'day' : 'days'}`;
const peKv = (label, value) => `<div class="g-kv"><div class="g-k">${esc(label)}</div><div class="g-v">${value || '<span class="muted">Not given</span>'}</div></div>`;
const peOpen = (id, name) => `<button type="button" class="cx-link" data-gk-click="openPerson" data-id="${Number(id)}">${esc(name)}</button>`;

async function pePropose(kind, data) {
  await gkDraft('/api/people/propose', {kind, data});
  gkForget('pe:');
}

async function peTime(kind, data) {
  await gkDraft('/api/time/propose', {kind, data});
  gkForget('pe:');
  gkForget('tw:');
}

function peOpenPerson(id) {
  state.gk.ui.personId = Number(id);
  gkForget('pe:person');
  switchView('person');
}

/* ------------------------------------------------------------ Directory and org chart ----------------- */

/* Who reports to whom, as nested lists. Someone whose manager is not listed starts a branch. A loop cannot hang
   the page: each person is drawn once. */
function peOrgChart(people) {
  const byManager = new Map();
  const ids = new Set(people.map(p => p.id));
  for (const p of people) {
    const key = p.manager_id && ids.has(p.manager_id) && p.manager_id !== p.id ? p.manager_id : 0;
    if (!byManager.has(key)) byManager.set(key, []);
    byManager.get(key).push(p);
  }
  const drawn = new Set();
  const branch = key => {
    const list = (byManager.get(key) || []).filter(p => !drawn.has(p.id));
    if (!list.length) return '';
    list.forEach(p => drawn.add(p.id));
    return `<ul class="g-link-list">${list.map(p => `<li>${peOpen(p.id, p.name)}` +
      (p.designation ? ` <small class="muted">${esc(p.designation)}</small>` : '') + branch(p.id) + '</li>').join('')}</ul>`;
  };
  let out = branch(0);
  const left = people.filter(p => !drawn.has(p.id));   // only people caught in a loop of managers are left
  if (left.length) out += `<p class="muted">These people report to each other in a loop; change one of their managers:</p>` +
    `<ul class="g-link-list">${left.map(p => `<li>${peOpen(p.id, p.name)}</li>`).join('')}</ul>`;
  return out || '<p class="muted">Nobody yet.</p>';
}

function pePeopleView() {
  const title = 'People';
  const data = gkGet('pe:directory', () => api('/api/people'));
  if (!data || data.gkError) return head(title, 'Everyone in the firm.') + gkWait(data);
  const people = data.people || [];
  const showLeavers = state.gk.ui.peLeavers;
  const shown = people.filter(p => showLeavers || p.status !== 'exited');
  const where = p => [p.work_location, p.work_state_name].filter(Boolean).map(esc).join(', ');
  const status = p => p.status === 'active' ? '' : pill(p.status_label, p.status === 'exited' ? 'critical' : 'warn');
  const list = gkStackTable(['Name', 'Designation', 'Department', 'Reports to', 'Place of work', ''], shown.map(p => [
    peOpen(p.id, p.name), esc(p.designation), esc(p.department), esc(p.manager_name), where(p), status(p)]), 'Nobody to show.') +
    (people.some(p => p.status === 'exited') ? gkButton('leavers', showLeavers ? 'Hide people who left' : 'Show people who left') : '');
  const attention = people.filter(p => p.login_still_on);
  return head(title, 'Everyone in the firm, their job today and who they report to.') +
    (attention.length ? gkPanel('Needs your attention', 'They have left the firm but can still sign in. Switch their login off under Settings, Team and roles.',
      gkStackTable(['Name', 'Status'], attention.map(p => [peOpen(p.id, p.name), esc(p.status_label)]), '')) : '') +
    gkSections('peSection', [
      ['directory', 'Directory', () => gkPanel('Directory', '', list)],
      ['org', 'Org chart', () => gkPanel('Org chart', 'Who reports to whom today.', peOrgChart(shown))],
    ]);
}

gkScreen('people', {
  title: 'People', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'], view: pePeopleView,
  click: {
    openPerson: el => peOpenPerson(el.dataset.id),
    leavers: () => { state.gk.ui.peLeavers = !state.gk.ui.peLeavers; },
  },
});

/* ------------------------------------------------------------ One person ------------------------------ */

function peJobForm(p, d, choices) {
  const managers = [['', 'No one'], ...(choices.managers || []).filter(m => m.id !== p.id).map(m => [m.id, m.name])];
  const states = [['', 'Not set'], ...(choices.firm_states || []).map(s => [s.code, s.name])];
  return gkForm('job',
    gkInput('Applies from', 'effective_from', 'required', 'date') +
    gkInput('Designation', 'designation', 'maxlength="100"', 'text', p.designation) +
    gkInput('Department', 'department', 'maxlength="100"', 'text', p.department) +
    gkSelect('Reports to', 'manager_id', managers, p.manager_id || '') +
    gkSelect('State they work in', 'work_state', states, p.work_state || '') +
    gkInput('Place of work', 'work_location', 'maxlength="120"', 'text', p.work_location) +
    gkInput('Working time a day in minutes (empty for the firm setting)', 'daily_minutes', 'inputmode="numeric"', 'text', d.daily_minutes ?? '') +
    gkInput('Why (optional)', 'reason', 'maxlength="300"'),
    'Draft job change', `data-id="${Number(p.id)}"`);
}

function peDetailsForm(p, d, choices) {
  const ec = d.emergency_contact || {};
  return gkForm('details',
    gkInput('Employee code', 'employee_code', 'maxlength="30"', 'text', p.employee_code) +
    gkSelect('Employment type', 'employment_type', [['', 'Not set'], ...(choices.employment_types || []).map(t => [t.code, t.name])], p.employment_type) +
    gkSelect('Status', 'status', (choices.statuses || []).map(s => [s.code, s.name]), p.status) +
    gkInput('Last working day (when on notice or leaving)', 'last_working_day', '', 'date', p.last_working_day || '') +
    gkInput('Emergency contact name', 'emergency_contact_name', 'maxlength="150"', 'text', ec.name || '') +
    gkInput('Emergency contact phone', 'emergency_contact_phone', 'maxlength="20" inputmode="tel"', 'text', ec.phone || ''),
    'Draft change to details', `data-id="${Number(p.id)}"`);
}

function pePersonView() {
  const id = state.gk.ui.personId;
  const back = `<p>${gkButton('backToPeople', 'Back to People')}</p>`;
  if (!id) return head('Person', 'Choose someone under People.') + back;
  const d = gkGet(`pe:person:${id}`, () => api(`/api/people/${Number(id)}`));
  if (!d || d.gkError) return head('Person', '') + back + gkWait(d);
  const p = d.person;
  const choices = d.can_edit ? gkGet('pe:choices', () => api('/api/people/choices')) : null;
  const details = `<div class="g-values">` + [
    peKv('Designation', esc(p.designation)), peKv('Department', esc(p.department)),
    peKv('Reports to', p.manager_id ? peOpen(p.manager_id, p.manager_name) : ''),
    peKv('People who report to them', (d.reports || []).map(r => peOpen(r.id, r.name)).join(', ')),
    peKv('Place of work', esc([p.work_location, p.work_state_name].filter(Boolean).join(', '))),
    peKv('Status', esc(p.status_label) + (p.last_working_day ? ` <small class="muted">last day ${esc(p.last_working_day)}</small>` : '')),
    peKv('Employee code', esc(p.employee_code)), peKv('Employment type', esc(p.employment_type_label)),
    peKv('Joined', esc(p.joining_date)), peKv('Email', esc(p.email)), peKv('Phone', esc(p.phone)),
    d.emergency_contact ? peKv('Emergency contact', esc([d.emergency_contact.name, d.emergency_contact.phone].filter(Boolean).join(', '))) : '',
  ].join('') + `</div>` + (p.login_still_on ? `<p>${pill('Left the firm but can still sign in', 'warn')}</p>` : '');

  const parts = [['details', 'Details', () => gkPanel('Details', '', details)]];
  if (d.work) {
    const w = d.work;
    const use = w.use_percent === null ? 'No working time this month' : `${Number(w.use_percent)}% of the time they can work`;
    parts.push(['work', 'Work', () => gkPanel(`Work in ${w.month}`, 'Logged time against the time they can work this month, after holidays and leave.',
      `<div class="g-values">${peKv('Open tasks', String(Number(w.open_tasks)))}${peKv('Time logged', esc(peHours(w.logged_minutes)))}` +
      `${peKv('Time they can work', esc(peHours(w.capacity_minutes)))}${peKv('Use', esc(use))}${peKv('Leave days this year', esc(peDays(w.leave_days_this_year)))}</div>`)]);
  }
  if (d.cost) {
    const c = d.cost;
    const notes = [!c.state_set && 'their state is not set, so only firm-wide holidays count',
      !c.leave_policy_set && `no leave policy is set for ${c.year}, so no paid leave is taken off`].filter(Boolean);
    parts.push(['cost', 'Cost', () => gkPanel('What an hour costs', `Salary ÷ ${Number(c.monthly_hours)} hours is the cost used on timesheets, as before. The second figure counts only the hours they can really work.`,
      `<div class="g-values">${peKv('Cost per hour', esc(gkRs(c.hourly_cost_paise)))}` +
      `${peKv('Cost per productive hour', c.cost_per_productive_hour_paise ? esc(gkRs(c.cost_per_productive_hour_paise)) : '')}` +
      `${peKv('Productive hours a month', esc(String(c.productive_hours_a_month)))}` +
      `${peKv(`Working days in ${c.year}`, esc(String(c.working_days)))}${peKv('Paid leave days', esc(String(c.paid_leave_days)))}</div>` +
      (notes.length ? `<p class="muted">Worked out roughly: ${esc(notes.join('; '))}.</p>` : ''))]);
  }
  if (d.jobs) {
    parts.push(['jobs', 'Job history', () => gkPanel('Job history', 'Every change, newest first. The last row is what was saved when their login was made.',
      gkStackTable(['From', 'Designation', 'Department', 'Reports to', 'Place of work', 'Why'], d.jobs.map(j => [
        esc(j.effective_from || (j.opening ? 'Start' : '')), esc(j.designation), esc(j.department), esc(j.manager_name),
        esc([j.work_location, j.work_state_name].filter(Boolean).join(', ')), esc(j.opening ? 'When the login was made' : j.reason)]), 'No job recorded.'))]);
  }
  if (d.pay_history) {
    parts.push(['pay', 'Pay', () => gkPanel('Pay history', 'Only you see salaries. A pay change starts on its date; the earlier rows stay.',
      gkStackTable(['From', 'Monthly salary', 'Why'], d.pay_history.map(r => [esc(r.effective_from), esc(gkRs(r.monthly_salary_paise)), esc(r.reason)]), 'No salary recorded.') +
      gkForm('pay', gkInput('Monthly salary (₹)', 'rupees', 'required inputmode="decimal"') + gkInput('Applies from', 'effective_from', 'required', 'date') +
        gkInput('Why (optional)', 'reason', 'maxlength="300"'), 'Draft pay change', `data-id="${Number(p.id)}"`))]);
  }
  if (d.can_edit) {
    let forms = gkWait(choices);
    if (choices && !choices.gkError) {
      forms = `<h3 class="panel-sub">Job</h3>` + peJobForm(p, d, choices) + `<h3 class="panel-sub">Details</h3>` + peDetailsForm(p, d, choices);
    }
    parts.push(['edit', 'Change', () => gkPanel('Change', 'Your change goes for approval; nothing changes until it is approved.', forms)]);
  }
  return head(p.name, [p.designation, p.department].filter(Boolean).join(', ')) + back + gkSections('pePersonSection', parts);
}

function peNumberOrNull(raw, what) {
  if (raw === '' || raw === undefined) return null;
  const n = Number(raw);
  if (!Number.isInteger(n)) throw new Error(`${what} is a whole number, or left empty.`);
  return n;
}

gkScreen('person', {
  title: 'Person', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'], view: pePersonView,
  click: {
    openPerson: el => peOpenPerson(el.dataset.id),
    backToPeople: () => switchView('people'),
  },
  submit: {
    job: async form => {
      const v = gkValues(form);
      await pePropose('person_job_change', {
        user_id: Number(form.dataset.id), effective_from: v.effective_from, designation: v.designation || '', department: v.department || '',
        manager_id: v.manager_id ? Number(v.manager_id) : null, work_state: v.work_state || null, work_location: v.work_location || '',
        daily_minutes: peNumberOrNull(v.daily_minutes, 'Working time a day'), reason: v.reason || ''});
    },
    details: async form => {
      const v = gkValues(form);
      await pePropose('person_profile_set', {
        user_id: Number(form.dataset.id), employee_code: v.employee_code || null, employment_type: v.employment_type || null,
        status: v.status, last_working_day: v.last_working_day || null,
        emergency_contact_name: v.emergency_contact_name || '', emergency_contact_phone: v.emergency_contact_phone || ''});
    },
    pay: async form => {
      const v = gkValues(form), paise = gkPaise(v.rupees);
      if (!paise) throw new Error('Give the monthly salary in rupees, for example 45000.');
      await peTime('staff_salary_set', {user_id: Number(form.dataset.id), monthly_salary_paise: paise, effective_from: v.effective_from, reason: v.reason || ''});
    },
  },
});

/* ------------------------------------------------------------ Work calendar --------------------------- */

function peLeaveForm(year, policy) {
  const rows = [...(policy || [])];
  while (rows.length < PE_LEAVE_ROWS) rows.push({name: '', yearly_days: '', carry_forward_max: ''});
  return gkForm('leavePolicy', rows.map((t, i) =>
    gkInput(`Leave type ${i + 1}`, `name${i}`, 'maxlength="60"', 'text', t.name) +
    gkInput('Days a year', `days${i}`, 'inputmode="numeric"', 'text', t.yearly_days ?? '') +
    gkInput('Most days carried to next year (empty for no limit)', `carry${i}`, 'inputmode="numeric"', 'text', t.carry_forward_max ?? '')).join(''),
  `Draft leave policy for ${year}`, `data-year="${Number(year)}"`);
}

function peCalendarView() {
  const title = 'Work calendar';
  const year = state.gk.ui.peYear || Number(localTodayIso().slice(0, 4));
  const cal = gkGet(`pe:cal:${year}`, () => api(`/api/people/calendar?year=${year}`));
  if (!cal || cal.gkError) return head(title, '') + gkWait(cal);
  const yearBar = `<p>${gkButton('year', `← ${year - 1}`, `data-year="${year - 1}"`)} <strong>${Number(year)}</strong> ${gkButton('year', `${year + 1} →`, `data-year="${year + 1}"`)}</p>`;
  const days = Object.entries(cal.working_days).map(([where, n]) => peKv(where === 'firm' ? 'Working days, firm-wide holidays only' :
    `Working days in ${(cal.firm_states.find(s => s.code === where) || {}).name || where}`, esc(String(n)))).join('');
  const off = (cal.off_weekdays || []).map(d => PE_DAYS[d]).join(', ') || 'none';
  const summary = `<div class="g-values">${days}${peKv('Weekly days off', esc(off))}${peKv('Working time a day', esc(peHours(cal.daily_minutes)))}</div>` +
    (cal.is_owner ? `<p class="muted">Weekly days off and working time a day are changed under Settings, Working time.</p>` : '');
  const where = [['', 'Every state'], ...cal.firm_states.map(s => [s.code, s.name])];
  const holidays = gkStackTable(['Date', 'Holiday', 'Where', 'Length', ''], cal.holidays.map(h => [esc(h.date), esc(h.name),
    esc(h.state_name || 'Every state'), h.half_day ? 'Half day' : 'Full day',
    cal.can_edit_holidays ? gkButton('unholiday', 'Remove', `data-id="${Number(h.id)}"`) : '']), `No holidays in ${year} yet.`) +
    (cal.can_edit_holidays ? gkForm('holiday', gkInput('Date', 'date', 'required', 'date') + gkInput('Name', 'name', 'required maxlength="120"') +
      gkSelect('Where', 'state', where, '') + `<label class="g-field"><span>Half day</span><input type="checkbox" name="half_day" value="yes"></label>`, 'Draft holiday') : '');
  const statesNow = cal.firm_states.length ? esc(cal.firm_states.map(s => s.name).join(', ')) : '';
  const states = (statesNow ? `<p>${statesNow}</p>` : `<p class="muted">${cal.is_owner ? 'Not chosen yet. Tick the states you employ people in; state holidays and each person\'s state use this list.' : 'The owner has not chosen these yet.'}</p>`) +
    (cal.is_owner ? gkForm('states', cal.all_states.map(s => `<label class="g-field"><span>${esc(s.name)}</span><input type="checkbox" name="st_${esc(s.code)}" value="${esc(s.code)}"${cal.firm_states.some(f => f.code === s.code) ? ' checked' : ''}></label>`).join(''),
      'Draft states') : '');
  const policy = cal.leave_policy;
  const leave = (policy ? gkStackTable(['Leave type', 'Days a year', 'Carried to next year'], policy.map(t => [esc(t.name), esc(String(t.yearly_days)),
    t.carry_forward_max === null ? 'No limit' : esc(peDays(t.carry_forward_max))]), 'No leave types: nobody gets paid leave this year.')
    : `<p class="muted">${cal.is_owner ? `Not set for ${year}. Until it is, the cost per productive hour takes no paid leave off.` : `The owner has not set the leave policy for ${year} yet.`}</p>`) +
    (cal.is_owner ? peLeaveForm(year, policy) : '');
  return head(title, 'The days the firm works, and the holidays and leave that take time off.') + yearBar + gkSections('peCalSection', [
    ['summary', 'Working days', () => gkPanel(`Working days in ${year}`, 'A half-day holiday counts as half a day.', summary)],
    ['holidays', 'Holidays', () => gkPanel('Holidays', 'A state holiday is a day off only for people who work in that state.', holidays)],
    ['states', 'States', () => gkPanel('States you employ people in', '', states)],
    ['leave', 'Leave policy', () => gkPanel(`Leave policy for ${year}`, 'Paid leave a person gets each year.', leave)],
  ]);
}

/* Leave rows typed on the form to the server's list. Empty rows are left out. */
function peLeaveTypes(v) {
  const out = [];
  for (let i = 0; i < PE_LEAVE_ROWS; i++) {
    const name = v[`name${i}`] || '';
    if (!name) continue;
    const days = Number(v[`days${i}`]);
    if (v[`days${i}`] === '' || !Number.isInteger(days)) throw new Error(`Give the days a year for ${name} as a whole number.`);
    out.push({name, yearly_days: days, carry_forward_max: peNumberOrNull(v[`carry${i}`], `The carry-forward limit for ${name}`)});
  }
  return out;
}

gkScreen('workcalendar', {
  title: 'Work calendar', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'], view: peCalendarView,
  click: {
    year: el => { state.gk.ui.peYear = Number(el.dataset.year); },
    unholiday: async el => { if (await askConfirm('Draft removing this holiday?', 'Draft removal')) await peTime('holiday_remove', {holiday_id: Number(el.dataset.id)}); },
  },
  submit: {
    holiday: async form => {
      const v = gkValues(form);
      await peTime('holiday_add', {date: v.date, name: v.name, state: v.state || null, half_day: v.half_day === 'yes'});
    },
    states: async form => {
      const v = gkValues(form);
      await pePropose('people_states_set', {states: Object.keys(v).filter(k => k.startsWith('st_')).map(k => v[k]).sort()});
    },
    leavePolicy: async form => { await pePropose('people_leave_policy_set', {year: Number(form.dataset.year), types: peLeaveTypes(gkValues(form))}); },
  },
});
