'use strict';
/* People: the directory and org chart, one person's record with their dated job history, the work calendar (state
   holidays, half days, the states the firm employs people in, and the yearly leave policy), and (phase 2) leave:
   balances, asking for leave, the team leave calendar, requests to decide and the daily attendance status.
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
    return `<ul class="pe-org">${list.map(p => `<li>${card(p)}${branch(p.id)}</li>`).join('')}</ul>`;
  };
  const card = p => `<div class="pe-org-card">${peMember(p)}<small class="muted">${esc([p.designation, p.department].filter(Boolean).join(', ') || 'No job title')}</small></div>`;
  // Someone with nobody above or below them is not part of the chart yet: listed after it, so the chart itself stays readable.
  const tops = byManager.get(0) || [], alone = tops.filter(p => !byManager.has(p.id));
  byManager.set(0, tops.filter(p => byManager.has(p.id)));
  let out = branch(0);
  alone.forEach(p => drawn.add(p.id));
  if (alone.length) out += `<h3 class="pe-org-loose-title">No manager set yet (${alone.length})</h3><p class="muted">Open a person and use Change to say who they report to.</p>` +
    `<ul class="pe-org-loose">${alone.map(p => `<li>${card(p)}</li>`).join('')}</ul>`;
  const left = people.filter(p => !drawn.has(p.id));   // only people caught in a loop of managers are left
  if (left.length) out += `<p class="muted">These people report to each other in a loop; change one of their managers:</p>` +
    `<ul class="g-link-list">${left.map(p => `<li>${peOpen(p.id, p.name)}</li>`).join('')}</ul>`;
  return out || '<p class="muted">Nobody yet.</p>';
}

/* Two letters for a person's mark: first and last word of the name ("Fictional Owner" -> "FO"). */
function peInitials(name) {
  const words = String(name || '').trim().split(/\s+/).filter(Boolean);
  return ((words[0] || '?')[0] + (words.length > 1 ? words[words.length - 1][0] : '')).toUpperCase();
}

const peDirectory = () => gkGet('pe:directory', () => api('/api/people'));
const peCanBrowse = () => roleIn('PEOPLE_DIRECTORY_ROLES');
const peCurrent = p => p.status !== 'exited';

function peTeamList(data, people) {
  const departments = new Map();
  for (const p of people) {
    if (!p.department) continue;
    if (!departments.has(p.department)) {
      departments.set(p.department, {key: 'department:' + p.department, name: p.department, members: []});
    }
    departments.get(p.department).members.push(p);
  }
  const teams = (data.teams || []).map(team => {
    const ids = new Set(team.member_ids);
    return {key: 'team:' + team.id, name: team.name, lead: data.people.find(p => p.id === team.lead_id),
      members: people.filter(p => ids.has(p.id))};
  });
  return [...teams, ...departments.values()].sort((a, b) => a.name.localeCompare(b.name));
}

function peMember(p) {
  return `<span class="pe-name"><span class="pe-initials" aria-hidden="true">${esc(peInitials(p.name))}</span>${peOpen(p.id, p.name)}</span>`;
}

function peTeams(data, teams) {
  if (data.is_owner && state.gk.ui.peCreating) return peCreateForm(data);
  const create = data.is_owner ? gkButton('toggleTeam', '+ Create team', '', true) : '';
  if (!teams.length) return `<div class="empty"><h3>No teams yet</h3><p class="muted">A team groups people who work together, with one lead. You can then list People and the hours logged by team. ${data.is_owner ? 'A department written on someone’s page shows here too.' : 'The owner makes them.'}</p>${create}</div>`;
  return `<div class="pe-tools"><strong>Teams and departments (${teams.length})</strong>${create}</div>` +
    '<div class="pe-grid">' + teams.map(team => {
      const active = team.members.filter(peCurrent);
      const lead = team.lead ? 'Team lead · ' + team.lead.name : 'Department';
      const rows = team.members.map(p => `<div class="pe-row">${peMember(p)}<small>${esc(p.designation || 'No job title')}${peCurrent(p) ? '' : ' · Left'}</small></div>`).join('');
      return gkPanel(team.name, `${lead} · ${active.length} current`, rows +
        gkButton('viewTeam', 'View team', `data-team="${esc(team.key)}"`));
    }).join('') + '</div>';
}

function peFilter(label, key, items) {
  return `<select class="form-input" aria-label="${esc(label)}" data-gk-change="peFilter" data-key="${key}">` +
    gkOptions([['', label], ...items], state.gk.ui[key]) + '</select>';
}

function peRoster(people) {
  const ui = state.gk.ui;
  const text = (ui.peSearch || '').trim().toLowerCase();
  const shown = people.filter(p => (!ui.peState || p.work_state_name === ui.peState) &&
    (!ui.peStatus || p.status_label === ui.peStatus) &&
    [p.name, p.employee_code, p.designation, p.department, p.manager_name, p.work_location, p.work_state_name]
      .join(' ').toLowerCase().includes(text));
  if (ui.peSort) shown.sort((a, b) => a.name.localeCompare(b.name));
  const columns = [
    ['Role', p => roleDisplayLabel(p.role)], [fieldLabel('person', 'designation'), p => p.designation], [fieldLabel('person', 'department'), p => p.department],
    ['Reports to', p => p.manager_name], ['Place of work', p => [p.work_location, p.work_state_name].filter(Boolean).join(', ')]
  ].filter(([, cell]) => people.some(p => cell(p)));
  return gkStackTable(['Name', ...columns.map(c => c[0]), 'Status'], shown.map(p => [
    peMember(p), ...columns.map(([, cell]) => esc(cell(p)) || '<span class="muted">Not set</span>'),
    pill(p.status_label || '', peCurrent(p) ? (p.status === 'active' ? 'good' : 'warn') : 'critical')
  ]), 'No matching people.');
}

function peWorkload(team, asSummary = false) {
  const data = gkGet('pe:workload', () => api('/api/people?include_work=true'));
  if (!data || data.gkError) return gkWait(data);
  const ids = team && new Set(team.members.map(p => p.id));
  const rows = data.people.filter(p => p.work && (!ids || ids.has(p.id))).sort((a, b) => b.work.open_tasks - a.work.open_tasks);
  const total = key => rows.reduce((sum, p) => sum + p.work[key], 0);
  const summary = `<div class="g-values">${peKv('Current members', String(rows.length))}${peKv('Open tasks', String(total('open_tasks')))}` +
    peKv('Hours logged / available', peHours(total('logged_minutes')) + ' / ' + peHours(total('capacity_minutes'))) +
    peKv('On notice', String(rows.filter(p => p.status === 'on_notice').length)) + '</div>';
  if (asSummary) return summary;
  return gkPanel('Hours logged', `Time people entered${rows[0]?.work.month ? ' in ' + dayText(rows[0].work.month + '-01').replace(/^\d+ /, '') : ' this month'}. The work planned for them is in Weekly workload.`, summary +
    '<div class="row-actions">' + gkButton('openWorkload', 'Open Weekly workload') + '</div>' +
    gkStackTable(['Name', 'Open tasks', 'Logged', 'Available', 'Remaining', 'Use'], rows.map(p => {
      const w = p.work;
      return [peMember(p), String(w.open_tasks), peHours(w.logged_minutes), peHours(w.capacity_minutes),
        peHours(Math.max(0, w.capacity_minutes - w.logged_minutes)), w.use_percent === null ? '—' : Number(w.use_percent) + '%'];
    }), 'No current members.'));
}

function peSelection() {
  const data = peDirectory();
  const people = data.people.filter(p => state.gk.ui.peLeavers || peCurrent(p));
  const teams = peTeamList(data, people);
  const team = teams.find(t => t.key === state.gk.ui.peTeam);
  return {teams, team, people: team ? team.members : people};
}

function peAttention(people) {
  const rows = [];
  for (const p of people) {
    if (p.login_still_on) rows.push([peMember(p), 'Left, but can still sign in', 'Settings → Team and roles']);
    if (p.open_tasks_left) rows.push([peMember(p), `Left with ${Number(p.open_tasks_left)} open task${p.open_tasks_left === 1 ? '' : 's'}`, gkButton('tasksOf', 'See the tasks', `data-name="${esc(p.name)}"`)]);
    if (peCurrent(p) && !p.designation) rows.push([peMember(p), 'No job title', gkButton('editPerson', 'Add job title', `data-id="${p.id}"`)]);
    if (p.status === 'on_notice') rows.push([peMember(p), 'On notice', gkButton('editPerson', 'Review details', `data-id="${p.id}"`)]);
  }
  return gkPanel('Profile checks', '', gkStackTable(['Name', 'Needs attention', 'Next step'], rows, 'All caught up.')) +
    gkPanel('Requests', '', '<div class="row-actions">' + gkButton('reviewLeave', 'Leave and attendance fixes') +
      (isAdmin() ? gkButton('reviewCheckins', 'Check-ins') : '') + '<button class="btn btn-secondary" data-view="tickets">Change requests</button></div>');
}

function peDirectoryBar(teams, options) {
  const ui = state.gk.ui;
  const filters = [['peTeam', 'Team', 'All teams', teams.map(t => [t.key, t.name])], ['peState', 'Today', 'All states', options('work_state_name')],
    ['peStatus', 'Status', 'All statuses', options('status_label')]];
  const chips = filters.filter(([key]) => ui[key]).map(([key, label, , items]) =>
    ({label, value: items.find(([k]) => k === ui[key])?.[1] || ui[key], attrs: `data-gk-click="dropPeople" data-key="${key}"`}));
  return `<div class="sbar"><label class="sb-search">${icon('search', 14)}<input type="search" id="peSearch" aria-label="Search people" placeholder="Search name, job or code" value="${esc(ui.peSearch || '')}"></label>` +
    uiFilterMenu('people', chips.length, '<div class="sb-fields">' + filters.map(([key, label, all, items]) => uiFilterField(label, peFilter(all, key, items))).join('') + '</div>') +
    `<button type="button" class="sb-toggle" data-gk-click="sortPeople" aria-pressed="${Boolean(ui.peSort)}">Sort A–Z</button></div>` + uiFilterChips(chips, 'data-gk-click="clearPeople"');
}

function pePeopleView() {
  const ui = state.gk.ui;
  if (!peCanBrowse()) {
    ui.personId = state.user.id;
    return pePersonView();
  }
  const data = peDirectory();
  if (!data || data.gkError) return head('People', '') + gkWait(data);
  const {teams, team, people} = peSelection();
  const shown = data.people.filter(p => ui.peLeavers || peCurrent(p));
  const missing = shown.filter(p => peCurrent(p) && !p.designation).length;
  const nudge = data.can_edit && missing ? `<p class="pe-nudge">${missing === 1 ? 'One person has' : missing + ' people have'} no job title yet. Open a person to add their job, team and manager.</p>` : '';
  const attention = data.people.filter(p => p.login_still_on);
  const options = key => [...new Set(shown.map(p => p[key]).filter(Boolean))].sort().map(v => [v, v]);
  const filter = peFilter('All teams', 'peTeam', teams.map(t => [t.key, t.name]));
  const tools = '<div class="pe-tools">' + (isAdmin() ? '<button type="button" class="btn btn-primary" data-action="user">Add person</button>' : '') + gkButton('openPerson', 'My profile', `data-id="${state.user.id}"`) +
    (data.people.some(p => !peCurrent(p)) ? gkButton('leavers', ui.peLeavers ? 'Hide people who left' : 'Show people who left') : '') + '</div>';
  return head('People', `${shown.filter(peCurrent).length} current ${shown.filter(peCurrent).length === 1 ? 'person' : 'people'} · ${teams.length} ${teams.length === 1 ? 'team or department' : 'teams and departments'}`) + tools +
    (attention.length ? '<div class="pe-alert"><strong>Needs your attention</strong> ' + attention.map(peMember).join(' ') +
      ' left the firm but can still sign in. Switch their login off under Settings, Team and roles.</div>' : '') +
    gkSections('peSection', [
      ['directory', 'Directory', () => gkPanel(team?.name || 'Directory', '', (team ? peWorkload(team, true) : '') + nudge +
        peDirectoryBar(teams, options) +
        '<div id="peRows">' + peRoster(people) + '</div>')],
      ['teams', 'Teams', () => peTeams(data, teams)],
      ['org', 'Org chart', () => gkPanel('Org chart', 'Who reports to whom today.', peOrgChart(shown))],
      ['workload', 'Hours logged', () => filter + peWorkload(team)],
      ['attention', 'Needs attention', () => peAttention(data.people)]
    ]);
}

document.addEventListener('input', event => {
  if (event.target.id !== 'peSearch') return;
  state.gk.ui.peSearch = event.target.value;
  document.getElementById('peRows').innerHTML = peRoster(peSelection().people);
});

/* Open tasks in one person's name, on the Tasks screen. */
function peTasksOf(name) {
  switchView('tasks');
  state.ovFilter = {...(state.ovFilter || {status: 'all', mine: false, due: 'all', sort: 'due'}), status: 'open', mine: false, q: name};
  render();
}

// People opened from the menu starts with everyone: a filter from last time would hide the rest without a word.
document.addEventListener('click', event => {
  if (event.target.closest('[data-view="people"]')) peClearFilters();
}, true);

function peClearFilters() {
  for (const key of ['peSearch', 'peState', 'peStatus', 'peSort', 'peTeam']) delete state.gk.ui[key];
}

function peCreateForm(data) {
  const draft = state.gk.ui.peTeamDraft || {};
  const roster = data.people.filter(p => peCurrent(p) && p.active);
  const members = roster.map(p => `<label><input type="checkbox" name="member_${p.id}" value="${p.id}"${draft['member_' + p.id] ? ' checked' : ''}> ${esc(p.name)} <small>${esc(p.department)}</small></label>`);
  return gkPanel('Create team', 'The lead joins automatically. Members keep their department and can join several teams.',
    gkForm('createTeam', gkInput('Team name', 'name', 'required maxlength="80"', 'text', draft.name || '') +
      gkSelect('Team lead', 'lead_id', [['', 'Choose a lead'], ...roster.map(p => [p.id, p.name])], draft.lead_id || '', 'required') +
      '<fieldset class="pe-members"><legend>Additional members</legend>' + members.join('') + '</fieldset>' +
      gkButton('toggleTeam', 'Cancel'), 'Draft for approval'));
}

async function peSubmitTeam(form) {
  if (form.dataset.sending) return;
  const values = gkValues(form);
  state.gk.ui.peTeamDraft = values;
  const members = Object.keys(values).filter(k => k.startsWith('member_')).map(k => Number(values[k]));
  const lead = Number(values.lead_id);
  const ids = [...new Set([lead, ...members])];
  const names = peDirectory().people.filter(p => ids.includes(p.id)).map(p => p.name);
  form.dataset.sending = 'yes';
  try {
    if (!await askConfirm(`Draft team “${values.name}” with ${names.join(', ')} for approval?`, 'Draft team')) return;
    await pePropose('people_team_create', {name: values.name, lead_id: lead, member_ids: ids});
    delete state.gk.ui.peTeamDraft;
    state.gk.ui.peCreating = false;
  } finally {
    delete form.dataset.sending;
  }
}

gkScreen('people', {
  title: 'People', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'], view: pePeopleView,
  submit: {createTeam: peSubmitTeam, fix: peSendFix},
  change: {peFilter: el => { state.gk.ui[el.dataset.key] = el.value; }},
  click: {
    openPerson: el => { state.gk.ui.pePersonSection = 'details'; peOpenPerson(el.dataset.id); },
    editPerson: el => { state.gk.ui.pePersonSection = 'edit'; peOpenPerson(el.dataset.id); },
    toggleTeam: () => { delete state.gk.ui.peTeamDraft; state.gk.ui.peCreating = !state.gk.ui.peCreating; },
    clearPeople: peClearFilters,
    tasksOf: el => peTasksOf(el.dataset.name),
    dropPeople: el => { delete state.gk.ui[el.dataset.key]; },
    sortPeople: () => { state.gk.ui.peSort = !state.gk.ui.peSort; },
    viewTeam: el => {
      peClearFilters();
      state.gk.ui.peTeam = el.dataset.team;
      state.gk.ui.peSection = 'directory';
    },
    openWorkload: () => { state.wm.tab = 'workload'; state.wm.loaded = false; switchView('workmgmt'); },
    reviewLeave: () => { state.gk.ui.peLeaveSection = 'decide'; switchView('leave'); },
    reviewCheckins: () => { state.gk.ui.atSection = 'approve'; switchView('attendance'); },
    month: el => { state.gk.ui.peMonth = el.dataset.month; },
    leavers: () => { state.gk.ui.peLeavers = !state.gk.ui.peLeavers; },
  },
});

/* ------------------------------------------------------------ One person ------------------------------ */

/* A person's own working days, for part-time staff. Kept as one readable line, which the approver sees as it is. */
const PE_WEEK = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
function peWeekFields(text) {
  const have = Object.fromEntries([...String(text || '').matchAll(/(\w{3}) (\d\d:\d\d)-(\d\d:\d\d)/g)].map(m => [m[1], [m[2], m[3]]]));
  const late = /late after (\d+) min/.exec(text || '')?.[1] ?? 30;
  return `<fieldset class="pe-week"><legend>Own working days (part-time)</legend><p class="muted">Leave every day unticked to follow the firm’s working days and times.</p>` +
    PE_WEEK.map((day, i) => `<div class="pe-week-day"><label><input type="checkbox" name="wd_${day}" value="yes"${have[day] ? ' checked' : ''}> ${day}</label>` +
      `<input class="form-input" type="time" name="ws_${day}" value="${esc(have[day]?.[0] || '10:00')}" aria-label="${PE_DAYS[i]} starts">` +
      `<input class="form-input" type="time" name="we_${day}" value="${esc(have[day]?.[1] || '19:00')}" aria-label="${PE_DAYS[i]} ends"></div>`).join('') +
    gkInput('Late after this many minutes', 'week_late', 'min="0" max="240" step="1"', 'number', late) + '</fieldset>';
}
function peWeekText(v) {
  const days = PE_WEEK.filter(day => v[`wd_${day}`] === 'yes');
  if (!days.length) return null;
  return days.map(day => {
    const start = String(v[`ws_${day}`] || '').slice(0, 5), end = String(v[`we_${day}`] || '').slice(0, 5);
    if (!start || !end || end <= start) throw new Error(`Give a start time and a later end time for ${day}.`);
    return `${day} ${start}-${end}`;
  }).join(', ') + `, late after ${Number(v.week_late || 0)} min`;
}

function peJobForm(p, d, choices) {
  const managers = [['', 'No one'], ...(choices.managers || []).filter(m => m.id !== p.id).map(m => [m.id, m.name])];
  const states = [['', 'Not set'], ...(choices.firm_states || []).map(s => [s.code, s.name])];
  return gkForm('job',
    gkInput('Applies from', 'effective_from', 'required', 'date') +
    gkInput(fieldLabel('person', 'designation'), 'designation', 'maxlength="100"', 'text', p.designation) +
    gkInput(fieldLabel('person', 'department'), 'department', 'maxlength="100"', 'text', p.department) +
    gkSelect('Reports to', 'manager_id', managers, p.manager_id || '') +
    gkSelect('State they work in', 'work_state', states, p.work_state || '') +
    (states.length > 1 ? '' : `<p class="muted">No states are listed yet. ${isAdmin() ? '<button type="button" class="link-btn" data-view="workcalendar">Choose your firm’s states in Work calendar</button>' : 'The owner chooses them in Work calendar.'}</p>`) +
    gkInput('Place of work', 'work_location', 'maxlength="120"', 'text', p.work_location) +
    gkInput('Working hours a day, like 9 or 8.5 (empty for the firm setting)', 'daily_hours', 'inputmode="decimal" maxlength="5"', 'text', d.daily_minutes ? String(Math.round(d.daily_minutes / 0.6) / 100) : '') +
    peWeekFields(d.work_week) +
    gkInput('Why (optional)', 'reason', 'maxlength="300"') +
    '<p class="muted" data-pe-job-carry>A change dated before a later job change carries into it, for each field the later change left as it was.</p>',
    'Draft job change', `data-id="${Number(p.id)}"`);
}

function peDetailsForm(p, d, choices) {
  const ec = d.emergency_contact || {};
  return gkForm('details',
    // The name, email, phone and joining date the New person form asks for, filled with what was saved.
    // The username they sign in with is not changed here.
    gkInput('Display name', 'display_name', 'maxlength="150"', 'text', p.display_name || '') +
    gkInput('Email', 'email', 'maxlength="200"', 'email', p.email || '') +
    gkInput('Phone', 'phone', 'maxlength="20" inputmode="tel"', 'tel', p.phone || '') +
    gkInput('Joining date', 'joining_date', '', 'date', p.joining_date || '') +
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
  const back = !peCanBrowse() ? '' : `<p>${gkButton('backToPeople', 'Back to People')}</p>`;
  if (!id) return head('Person', 'Choose someone under People.') + back;
  const d = gkGet(`pe:person:${id}`, () => api(`/api/people/${Number(id)}`));
  if (!d || d.gkError) return head('Person', '') + back + gkWait(d);
  const p = d.person;
  const directory = peCanBrowse() ? peDirectory() : null;
  const picker = directory?.people ? '<div class="pe-tools">' +
    gkSelect('Switch profile', 'peProfile', directory.people.map(row => [row.id, row.name]), id, 'data-gk-change="peProfile"') +
    peTeamList(directory, directory.people).filter(t => t.members.some(m => m.id === id)).map(t =>
      gkButton('profileTeam', t.name, `data-team="${esc(t.key)}"`)).join('') + '</div>' : '';
  const choices = d.can_edit ? gkGet('pe:choices', () => api('/api/people/choices')) : null;
  const details = `<div class="g-values">` + [
    peKv(fieldLabel('person', 'designation'), esc(p.designation)), peKv(fieldLabel('person', 'department'), esc(p.department)),
    peCanBrowse() ? peKv('Reports to', p.manager_id ? peOpen(p.manager_id, p.manager_name) : '') : '',
    peCanBrowse() ? peKv('People who report to them', (d.reports || []).map(r => peOpen(r.id, r.name)).join(', ')) : '',
    peKv('Place of work', esc([p.work_location, p.work_state_name].filter(Boolean).join(', '))),
    d.work_week ? peKv('Own working days', esc(d.work_week)) : '',
    peKv('Status', esc(p.status_label) + (p.last_working_day ? ` <small class="muted">last day ${esc(dayText(p.last_working_day))}</small>` : '')),
    peKv('Employee code', esc(p.employee_code)), peKv('Employment type', esc(p.employment_type_label)),
    peKv(fieldLabel('person', 'joining_date'), esc(p.joining_date ? dayText(p.joining_date) : '')), peKv(fieldLabel('person', 'email'), esc(p.email)), peKv(fieldLabel('person', 'phone'), esc(p.phone)),
    d.emergency_contact ? peKv('Emergency contact', esc([d.emergency_contact.name, d.emergency_contact.phone].filter(Boolean).join(', '))) : '',
  ].join('') + `</div>` + (p.login_still_on ? `<p>${pill('Left the firm but can still sign in', 'warn')}</p>` : '');

  const left = p.status === 'exited' ? `<div class="notice warn"><span><strong>${esc(p.name)} has left the firm${p.last_working_day ? ' (last day ' + esc(dayText(p.last_working_day)) + ')' : ''}.</strong>${
    d.open_tasks_left ? ` ${Number(d.open_tasks_left)} open task${d.open_tasks_left === 1 ? ' is' : 's are'} still in their name. Give ${d.open_tasks_left === 1 ? 'it' : 'them'} to someone else.` : ''}</span>${
    d.open_tasks_left ? gkButton('tasksOf', 'See the tasks', `data-name="${esc(p.name)}"`) : ''}</div>` : '';
  const parts = [['details', 'Details', () => gkPanel('Details', '', details)]];
  if (d.work) {
    const w = d.work;
    const use = w.use_percent === null ? 'No working time this month' : `${Number(w.use_percent)}% of the time they can work`;
    parts.push(['work', 'Work', () => gkPanel(`Work in ${dayText(w.month + '-01').replace(/^\d+ /, '')}`, 'Logged time against the time they can work this month, after holidays and leave.',
      `<div class="g-values">${peKv('Open tasks', String(Number(w.open_tasks)))}${peKv('Time logged', esc(peHours(w.logged_minutes)))}` +
      `${peKv('Time they can work', esc(peHours(w.capacity_minutes)))}${peKv('Use', esc(use))}${peKv('Leave days this year', esc(peDays(w.leave_days_this_year)))}</div>`)]);
  }
  if (d.projects) parts.push(['projects', 'Projects', () => pePersonProjects(p, d)]);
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
      gkStackTable(['From', fieldLabel('person', 'designation'), fieldLabel('person', 'department'), 'Reports to', 'Place of work', 'Why'], d.jobs.map(j => [
        esc(j.effective_from ? dayText(j.effective_from) : j.opening ? 'Start' : ''), esc(j.designation), esc(j.department), esc(j.manager_name),
        esc([j.work_location, j.work_state_name].filter(Boolean).join(', ')), esc(j.opening ? 'When the login was made' : j.reason)]), 'No job recorded.'))]);
  }
  if (d.pay_history) {
    parts.push(['pay', 'Pay', () => gkPanel('Pay history', 'Only you see salaries. A pay change starts on its date; the earlier rows stay.',
      gkStackTable(['From', 'Monthly salary', 'Why'], d.pay_history.map(r => [esc(dayText(r.effective_from)), esc(gkRs(r.monthly_salary_paise)), esc(r.reason)]), 'No salary recorded.') +
      gkForm('pay', gkInput('Monthly salary (₹)', 'rupees', 'required inputmode="decimal"') + gkInput('Applies from', 'effective_from', 'required', 'date') +
        gkInput('Why (optional)', 'reason', 'maxlength="300"'), 'Draft pay change', `data-id="${Number(p.id)}"`))]);
  }
  if (d.jobs) parts.push(['leave', 'Leave', () => peLeavePanels(p.id, d.is_owner)]);
  if (d.can_edit) {
    let forms = gkWait(choices);
    if (choices && !choices.gkError) {
      forms = `<h3 class="panel-sub">Job</h3>` + peJobForm(p, d, choices) + `<h3 class="panel-sub">Details</h3>` + peDetailsForm(p, d, choices);
    }
    parts.push(['edit', 'Change', () => gkPanel('Change', 'Your change goes for approval; nothing changes until it is approved.', forms)]);
  }
  return head(p.name, [p.designation, p.department].filter(Boolean).join(', ')) + back + left + picker + gkSections('pePersonSection', parts);
}

/* The projects a person is on, and (for the owner) a way to add them to one from here. */
function pePersonProjects(p, d) {
  if (d.projects.all) return gkPanel('Projects', '', '<p class="muted">Their role sees every project, so they are not added one by one.</p>');
  const on = new Set(d.projects.list.map(x => x.id));
  const rest = (state.projects || []).filter(x => !on.has(x.id));
  const rows = d.projects.list.length ? `<ul class="g-link-list">${d.projects.list.map(x =>
    `<li>${gkButton('openProject', x.name, `data-id="${Number(x.id)}"`)}</li>`).join('')}</ul>` : '<p>Not on any project yet, so they see no project work.</p>';
  const add = !d.is_owner ? '<p class="muted">The owner adds people to a project.</p>'
    : rest.length ? gkForm('addToProject', gkSelect('Add to a project', 'project_id', [['', 'Choose a project'], ...rest.map(x => [x.id, x.name])], '', 'required'), 'Add', `data-id="${Number(p.id)}"`)
      : '<p class="muted">They are on every project.</p>';
  return gkPanel('Projects', 'They see the tasks, files and site reports of these projects only.', rows + add);
}

async function peAddToProject(form) {
  const project = Number(gkValues(form).project_id), person = Number(form.dataset.id);
  if (!project) throw new Error('Choose a project first.');
  const url = `/api/projects/${project}/members`;
  const now = (await api(url)).members.map(m => m.user_id);
  if (!now.includes(person)) await api(url, {method: 'PUT', body: JSON.stringify({user_ids: [...now, person]})});
  gkForget('pe:person');
  notify('Added to the project.');
}

function peNumberOrNull(raw, what) {
  if (raw === '' || raw === undefined) return null;
  const n = Number(raw);
  if (!Number.isInteger(n)) throw new Error(`${what} is a whole number, or left empty.`);
  return n;
}

/* Working hours a day as people say them ("9", "8.5", "8:30"), kept in minutes. Checked here with the server's own limits. */
function peDailyMinutes(raw) {
  const said = String(raw ?? '').trim();
  if (!said) return null;
  const clock = /^(\d{1,2}):([0-5]\d)$/.exec(said);
  const n = clock ? Number(clock[1]) * 60 + Number(clock[2]) : /^\d{1,2}(\.\d{1,2})?$/.test(said) ? Math.round(Number(said) * 60) : NaN;
  if (!(n >= 60 && n <= 1440)) throw new Error('Working hours a day are from 1 to 24, like 9 or 8.5. Leave it empty for the firm setting.');
  return n;
}

/* Only the boxes that are different from what is saved go into the request, so the approver reads the change and nothing else. */
function peOnlyChanged(said, was) {
  const out = Object.fromEntries(Object.entries(said).filter(([k, v]) => String(v ?? '') !== String(was[k] ?? '')));
  if (!Object.keys(out).length) throw new Error('Nothing is different from what is saved now.');
  return out;
}

gkScreen('person', {
  title: 'Person', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts', 'viewer'], view: pePersonView,
  crumb: () => state.gk.data[`pe:person:${state.gk.ui.personId}`]?.value?.person?.name,   // the top bar names who is open
  change: {peProfile: el => { state.gk.ui.pePersonSection = 'details'; peOpenPerson(el.value); }},
  click: {
    tasksOf: el => peTasksOf(el.dataset.name),
    profileTeam: el => {
      GK_SCREENS.people.click.viewTeam(el);
      switchView('people');
    },
    openPerson: el => peOpenPerson(el.dataset.id),
    openProject: el => openProject(Number(el.dataset.id)),
    backToPeople: () => switchView('people'),
    month: el => { state.gk.ui.peMonth = el.dataset.month; },
  },
  submit: {
    fix: peSendFix,
    addToProject: peAddToProject,
    adjust: async form => {
      const v = gkValues(form), days = Number(v.days);
      if (!v.days || !Number.isFinite(days) || days * 2 !== Math.round(days * 2)) throw new Error('Give the days in half days, like 1.5 or -2.');
      await pePropose('people_leave_adjust', {user_id: Number(form.dataset.id), year: Number(form.dataset.year), leave_type: v.leave_type,
        days, note: v.note || ''});
    },
    job: async form => {
      const v = gkValues(form);
      // One job change a day per person (the job history keeps one row a day): say so before drafting.
      const jobs = state.gk.data[`pe:person:${Number(form.dataset.id)}`]?.value?.jobs || [];
      if (v.effective_from && jobs.some(j => j.effective_from === v.effective_from)) {
        throw new Error('A job change on that date already exists for this person. Choose another date for this change.');
      }
      const job = { designation: v.designation || '', department: v.department || '',
        manager_id: v.manager_id ? Number(v.manager_id) : null, work_state: v.work_state || null, work_location: v.work_location || '',
        daily_minutes: peDailyMinutes(v.daily_hours), work_week: peWeekText(v)};
      const now = state.gk.data[`pe:person:${Number(form.dataset.id)}`]?.value;
      const was = {...now?.person, daily_minutes: now?.daily_minutes ?? null, work_week: now?.work_week || null};
      await pePropose('person_job_change', {user_id: Number(form.dataset.id), effective_from: v.effective_from, ...peOnlyChanged(job, was), reason: v.reason || ''});
    },
    details: async form => {
      const v = gkValues(form);
      const said = {display_name: v.display_name || '', email: v.email || '', phone: v.phone || '',
        joining_date: v.joining_date || '', employee_code: v.employee_code || null, employment_type: v.employment_type || null,
        status: v.status, last_working_day: v.last_working_day || null,
        emergency_contact_name: v.emergency_contact_name || '', emergency_contact_phone: v.emergency_contact_phone || ''};
      const now = state.gk.data[`pe:person:${Number(form.dataset.id)}`]?.value, ec = now?.emergency_contact || {};
      await pePropose('person_profile_set', {user_id: Number(form.dataset.id),
        ...peOnlyChanged(said, {...now?.person, emergency_contact_name: ec.name, emergency_contact_phone: ec.phone})});
    },
    pay: async form => {
      const v = gkValues(form), paise = gkPaise(v.rupees);
      if (!paise) throw new Error('Give the monthly salary in rupees, for example 45000.');
      await peTime('staff_salary_set', {user_id: Number(form.dataset.id), monthly_salary_paise: paise, effective_from: v.effective_from, reason: v.reason || ''});
    },
  },
});

/* ------------------------------------------------------------ Work calendar --------------------------- */

// A year without a policy starts from the year before it, so the owner checks it instead of typing it again.
function peLeaveStart(year, cal) {
  if (cal.leave_policy) return peLeaveForm(year, cal.leave_policy, cal.monthly_limit, cal.comp_off_expiry_days);
  const before = gkGet(`pe:cal:${year - 1}`, () => api(`/api/people/calendar?year=${year - 1}`));
  if (!before) return gkWait(before);
  if (before.gkError || !before.leave_policy) return peLeaveForm(year, null, cal.monthly_limit, cal.comp_off_expiry_days);
  return `<div class="notice"><span>Filled in from ${year - 1}. Check it, change what is different, and send it.</span></div>` + peLeaveForm(year, before.leave_policy, before.monthly_limit, before.comp_off_expiry_days);
}
function peLeaveForm(year, policy, monthly, expiry) {
  const rows = [...(policy || [])];
  while (rows.length < PE_LEAVE_ROWS) rows.push({name: '', yearly_days: '', carry_forward_max: ''});
  return gkForm('leavePolicy', rows.map((t, i) => `<div class="pe-leave-type">` +
    gkInput(`Leave type ${i + 1}`, `name${i}`, 'maxlength="60"', 'text', t.name) +
    gkInput('Days a year', `days${i}`, 'inputmode="numeric"', 'text', t.yearly_days ?? '') +
    gkInput('Most days carried to next year (empty for no limit)', `carry${i}`, 'inputmode="numeric"', 'text', t.carry_forward_max ?? '') + '</div>').join('') +
    gkInput('Most paid leave days in a month (empty for no limit)', 'monthly_limit', 'inputmode="numeric"', 'text', monthly ?? '') +
    gkInput('Comp-off lapses after this many days (empty: it does not lapse)', 'comp_off_expiry_days', 'inputmode="numeric"', 'text', expiry ?? ''),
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
  const holidays = gkStackTable(['Date', 'Holiday', 'Where', 'Length', ''], cal.holidays.map(h => [esc(dayText(h.date)), esc(h.name),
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
    (policy && cal.monthly_limit ? `<p>Up to ${esc(peDays(cal.monthly_limit))} of paid leave a month. Sick leave is outside this limit.</p>` : '') +
    (policy && cal.comp_off_expiry_days ? `<p>Comp-off lapses ${esc(String(Number(cal.comp_off_expiry_days)))} days after the day it is earned.</p>` : '') +
    (cal.is_owner ? peLeaveStart(year, cal) : '');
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
    leavePolicy: async form => {
      const v = gkValues(form);
      await pePropose('people_leave_policy_set', {year: Number(form.dataset.year), types: peLeaveTypes(v),
        monthly_limit: peNumberOrNull(v.monthly_limit, 'The most leave days in a month'),
        comp_off_expiry_days: peNumberOrNull(v.comp_off_expiry_days, 'The days before comp-off lapses')});
    },
  },
});

/* ------------------------------------------------------------ Leave (phases 2 and 3) ------------------ */
/* Balances are worked out by the server from the policy, carry-forward, comp-off earned, approved leave and requests
   still waiting. Asking for leave drafts a request that a manager or the owner approves. */

const PE_STATUS = {leave: ['On leave', 'warn'], half_leave: ['Half-day leave', 'warn'], off: ['Weekly off', ''], holiday: ['Holiday', ''],
  off_worked: ['Worked on a day off', 'good'], present: ['Present', 'good'], half_day: ['Present half the day', 'warn'],
  absent: ['Absent', 'critical'], waiting: ['Waiting for approval', 'warn'], no_time: ['No time logged', 'critical'], future: ['', '']};


const peMonthNow = () => state.gk.ui.peMonth || localTodayIso().slice(0, 7);
const peMonthYear = month => Number(month.slice(0, 4));
function peLeaveAtMonth(id, month) {
  return gkGet(`pe:leave:${id}:${month}`, () => api(`/api/people/${Number(id)}/leave?year=${peMonthYear(month)}&month=${month}`));
}
const peDraftKey = (kind, id = '') => `peDraft:${Number(state.user?.id)}:${kind}:${id}`;
const peFields = (kind, id) => state.gk.ui[peDraftKey(kind, id)] || {};
function peRemember(form) {
  const kind = form.dataset.gkSubmit;
  const id = form.dataset.id;
  return state.gk.ui[peDraftKey(kind, id)] = Object.fromEntries(new FormData(form));
}

// Keep edits through async repaints and validation failures, but never share them between users or records.
document.addEventListener('input', e => {
  const form = e.target.form;
  if (form && ['ask', 'changeLeave', 'fix'].includes(form.dataset.gkSubmit)) peRemember(form);
});
function peLeaveFields(v, profile, fallbackYear, userId) {
  const year = /^\d{4}-\d{2}-\d{2}$/.test(v.from_date || '') ? peMonthYear(v.from_date) : fallbackYear;
  const data = year === profile?.balances?.year ? profile :
    gkGet(`pe:policy:${userId}:${year}`, () => api(`/api/people/${Number(userId)}/leave?year=${year}`));
  const types = data?.leave_types || [];
  const selected = types.includes(v.leave_type) ? v.leave_type : '';
  return gkInput('First day', 'from_date', 'required data-gk-change="leaveDate"', 'date', v.from_date || '') +
    gkInput('Last day', 'to_date', 'required', 'date', v.to_date || '') +
    gkSelect(`Leave type (${year})`, 'leave_type', [['', 'Choose leave type'], ...types.map(t => [t, t])], selected, 'required') +
    (data?.balances && !data.balances.policy_set ? `<p class="muted">${isAdmin() ? `There is no leave policy for ${year} yet, so only Comp-off and Loss of pay can be chosen. Set it in Work calendar, Leave policy.` : `Only Comp-off and Loss of pay can be chosen, because the owner has not set the leave policy for ${year} yet. Ask the owner to set it, then ask for leave.`}</p>` : '') +
    (data?.leave_types ? '' : gkWait(data) + (data?.gkError ?
      gkButton('retryLeavePolicy', 'Try again', `data-year="${year}"`) : '')) +
    gkSelect('Half day (first and last day the same)', 'half_day', [['', 'Full days'], ['first', 'First half'], ['second', 'Second half']], v.half_day || '') +
    gkInput('Reason (optional)', 'reason', 'maxlength="300"', 'text', v.reason || '');
}
const peShiftMonth = (ym, by) => { const [y, m] = ym.split('-').map(Number); const d = new Date(Date.UTC(y, m - 1 + by, 1)); return d.toISOString().slice(0, 7); };
const peMonthBar = ym => `<p>${gkButton('month', '← Earlier', `data-month="${peShiftMonth(ym, -1)}"`)} <strong>${esc(dayText(ym + '-01').replace(/^\d+ /, ''))}</strong> ${gkButton('month', 'Later →', `data-month="${peShiftMonth(ym, 1)}"`)}</p>`;
const peNum = n => (n === null || n === undefined) ? '' : esc(String(Number(n)));

function peBalances(b) {
  const rows = (b.types || []).filter(t => t.has_balance || t.taken || t.waiting).map(t => [
    esc(t.type), t.has_balance ? peNum(t.allowed) : 'No limit', peNum(t.taken), peNum(t.waiting), t.has_balance ? `<strong>${peNum(t.left)}</strong>` : '']);
  const notes = [];
  if (!b.policy_set) notes.push(`${isAdmin() ? `You have not set the leave policy for ${b.year} yet (Work calendar, Leave policy)` : `The owner has not set the leave policy for ${b.year} yet`}, so only comp-off and loss of pay can be asked for.`);
  if (b.monthly_limit) notes.push(`Paid leave is up to ${peDays(b.monthly_limit)} a month; sick leave is outside this limit.`);
  if (b.other_leave_days) notes.push(`${peDays(b.other_leave_days)} of leave was saved without a leave type and is not counted above.`);
  const carried = (b.types || []).filter(t => t.carried_in);
  if (carried.length) notes.push('Carried in from last year: ' + carried.map(t => `${t.type} ${peDays(t.carried_in)}`).join(', ') + '.');
  const prorated = (b.types || []).filter(t => t.prorated_from);
  if (prorated.length) notes.push(`Joined on ${prorated[0].prorated_from}, so this year's days are for the months worked: ` +
    prorated.map(t => `${t.type} ${peDays(t.this_year_days)}`).join(', ') + '.');
  const comp = (b.types || []).find(t => t.type === 'Comp-off');
  if (comp && comp.expiry_days) notes.push(`Comp-off lapses ${comp.expiry_days} days after the day it is earned.`);
  if (comp && comp.expired) notes.push(`${peDays(comp.expired)} of comp-off lapsed unused.`);
  (comp?.expiring || []).forEach(e => notes.push(`${peDays(e.days)} of comp-off earned on ${e.earned_on} lapses on ${e.lapses_on}.`));
  return gkStackTable(['Leave type', 'Days this year', 'Taken', 'Waiting', 'Left'], rows, 'No leave types.') +
    notes.map(n => `<p class="muted">${esc(n)}</p>`).join('');
}

function peAttendance(a) {
  const counts = a.counts || {};
  const summary = ['present', 'waiting', 'half_day', 'leave', 'half_leave', 'absent', 'no_time', 'off_worked'].filter(k => counts[k])
    .map(k => `${PE_STATUS[k][0]}: ${peDays(counts[k])}`).join(' · ');
  // One short line a day, on a phone too, newest first: the day, how it counts, and the time logged.
  const rows = (a.days || []).filter(x => x.status !== 'future' && x.date <= localTodayIso()).reverse().map(x => `<li><span class="pe-day-date">${esc(String(x.weekday || '').slice(0, 3))} ${esc(dayText(x.date).replace(/ \d{4}$/, ''))}</span>` +
    `<span>${(PE_STATUS[x.status] || ['', ''])[0] ? pill(x.label || PE_STATUS[x.status][0], PE_STATUS[x.status][1]) : ''}</span><span class="pe-day-time">${x.minutes ? esc(peHours(x.minutes)) : ''}</span></li>`).join('');
  return (summary ? `<p>${esc(summary)}</p>` : '') + (rows ? `<ol class="pe-day-list">${rows}</ol>` : '<p class="muted">No days yet this month.</p>');
}

function peFixForm(d) {
  if (!d || !(d.self || d.can_decide)) return '';
  const statuses = Object.entries(d.fix_statuses || {});
  const draft = peFields('fix', d.person.id);
  return `<details class="pe-fix"${Object.keys(draft).length ? ' open' : ''}><summary class="btn btn-secondary">Fix a day</summary><p class="muted">For a working day the time log gets wrong, like a site day with no time logged. A manager or the owner approves it.</p>` +
    gkForm('fix', gkInput('Day', 'date', 'required', 'date', draft.date || '') +
      gkSelect('It was', 'status', statuses, draft.status || statuses[0]?.[0] || '') +
      gkInput('What happened', 'note', 'required maxlength="300"', 'text', draft.note || ''), 'Ask for a fix', `data-id="${Number(d.person.id)}"`) + '</details>';
}

async function peSendFix(form) {
  const v = gkValues(form);
  state.gk.ui[peDraftKey('fix', form.dataset.id)] = v;
  await gkDraft('/api/people/attendance/fix', {user_id: Number(form.dataset.id), date: v.date, status: v.status, note: v.note || ''}, 'Attendance fix asked for');
  delete state.gk.ui[peDraftKey('fix', form.dataset.id)];
  gkForget('pe:');
}

function peRequestWhat(r) {
  if (r.kind === 'attendance') return `Attendance: ${r.fix}`;
  return (r.leave_type || '') + (r.half_day ? `, ${PE_HALVES[r.half_day] || 'half day'}` : '');
}

function peLeavePanels(id, isOwner) {
  const month = peMonthNow();
  const year = peMonthYear(month);
  const d = peLeaveAtMonth(id, month);
  if (!d || d.gkError) return gkWait(d);
  const adjust = isOwner ? `<h3 class="panel-sub">Change a balance</h3>` + gkForm('adjust',
    gkSelect('Leave type', 'leave_type', d.leave_types.filter(t => t !== 'Loss of pay').map(t => [t, t]), '') +
    gkInput('Days to add (a minus sign takes away)', 'days', 'required inputmode="decimal"') +
    gkInput('Why', 'note', 'required maxlength="300"'), `Draft balance change for ${year}`, `data-id="${Number(id)}" data-year="${year}"`) : '';
  return gkPanel(`Leave in ${year}`, 'Worked out from the leave policy, leave carried in, comp-off earned and approved leave.', peBalances(d.balances) + adjust) +
    gkPanel('Attendance', 'Each day of the month from the work calendar, approved leave, logged time and approved fixes.',
      peMonthBar(month) + peFixForm(d) + peAttendance(d.attendance));
}

/* A leave request still waiting for a decision can be changed by the person who asked: the same fields as Ask for leave. */
function peLeaveChangeForm(reqs, mine) {
  const id = Number(state.gk.ui.peChangeLeave || 0);
  const r = id && (reqs.mine || []).find(x => x.kind === 'leave' && x.status === 'waiting' && Number(x.item_id) === id);
  if (!r) return '';
  const draft = {...r, ...peFields('changeLeave', id)};
  return gkPanel('Change this leave request', 'It stays waiting for a decision, with your changes.', gkForm('changeLeave',
    peLeaveFields(draft, mine, peMonthYear(peMonthNow()), state.user.id), 'Save the change',
    `data-id="${id}" data-user="${Number(r.user_id)}"`) + gkButton('closeChangeLeave', 'Keep it as it was'));
}

function peLeaveView() {
  const title = 'Leave';
  const me = state.user?.id;
  if (!me) return head(title, '') + gkWait(null);
  const month = peMonthNow();
  const reqs = gkGet('pe:requests', () => api('/api/people/requests'));
  const team = peCanBrowse() && gkGet(`pe:team:${month}`, () => api(`/api/people/leave?month=${month}`));
  const mine = peLeaveAtMonth(me, month);
  const today = localTodayIso();
  const askError = state.gk.ui[peDraftKey('askError')];
  const askBusy = state.gk.ui[peDraftKey('askBusy')];
  const askForm = mine && !mine.gkError ? gkForm('ask',
    peLeaveFields(peFields('ask'), mine, peMonthYear(month), me) +
      (askError ? `<p class="field-error" role="alert">${esc(askError)}</p>` : ''),
    askBusy ? 'Sending…' : 'Ask for leave', askBusy ? 'aria-busy="true"' : '') : gkWait(mine);
  const myRequests = reqs && !reqs.gkError ? gkStackTable(['Request', 'From', 'To', 'Status', ''], (reqs.mine || []).map(r => [
    esc(peRequestWhat(r)), esc(dayText(r.kind === 'attendance' ? r.date : r.from_date)), esc(r.kind === 'attendance' ? '' : dayText(r.to_date)),
    pill(r.status === 'waiting' ? 'Waiting for a decision' : r.status === 'returned' ? 'Sent back to you for a fix' : r.status === 'approved' ? 'Approved' : r.status === 'cancelled' ? 'Cancelled' : r.status,
      r.status === 'approved' ? 'good' : ['waiting', 'returned'].includes(r.status) ? 'warn' : '') + (r.note ? `<div class="muted">${esc(r.note)}</div>` : ''),
    r.status === 'approved' && r.leave_id && r.to_date >= today ? gkButton('cancelLeave', 'Cancel', `data-id="${Number(r.leave_id)}" data-start="${esc(r.from_date)}" data-end="${esc(r.to_date)}" data-half="${esc(r.half_day||'')}"`)
      : r.status === 'returned' ? gkButton('review', 'Open and fix', `data-id="${Number(r.ticket_id)}"`) + ' ' + peTakeBack(r)
      : r.status === 'waiting' && r.item_id ? (r.kind === 'leave' ? gkButton('changeLeave', 'Change', `data-id="${Number(r.item_id)}"`) + ' ' : '') + peTakeBack(r) : '']),
    'You have not asked for leave yet.') + peLeaveChangeForm(reqs, mine) : gkWait(reqs);
  const claims = reqs && !reqs.gkError ? reqs.claims || {} : {};
  const claimRows = [...(claims.approved || []).map(c => [c, 'Approved, awaiting payout']), ...(claims.pending || []).map(c => [c, 'Waiting for approval']), ...(claims.rejected || []).map(c => [c, 'Sent back']),
    ...(claims.paid || []).map(c => [c, 'Paid'])];
  const claimList = gkStackTable(['Date', 'Amount', 'Note', 'Status'], claimRows.map(([c, s]) => [esc(dayText(c.date)), esc(gkRs(c.amount_paise)), esc(c.note), esc(s)]),
    'No staff expense claims.') + `<p><button type="button" class="cx-link" data-view="myclaims">Open My claims</button></p>`;
  const toDecide = reqs && !reqs.gkError && reqs.can_decide ? gkStackTable(['Name', 'Request', 'From', 'To', 'Reason', ''], (reqs.to_decide || []).map(r => [
    peOpen(r.user_id, r.name), esc(peRequestWhat(r)), esc(dayText(r.kind === 'attendance' ? r.date : r.from_date)), esc(r.kind === 'attendance' ? '' : dayText(r.to_date)),
    esc(r.reason), gkButton('review', 'Review', `data-id="${Number(r.ticket_id)}"`)]),
    'Nothing waiting for you.') : '';
  const teamList = team && !team.gkError ? gkStackTable(['Name', 'Leave', 'From', 'To', ''], (team.leave || []).map(r => [
    peOpen(r.user_id, r.name), esc(peRequestWhat(r)), esc(dayText(r.from_date)), esc(dayText(r.to_date)), r.state === 'waiting' ? pill('Waiting', 'warn') : '']),
    'Nobody is on leave this month.') : gkWait(team);
  return head(title, 'Ask for leave, see what you have left, and who is away.') + gkSections('peLeaveSection', [
    ['mine', 'My leave', () => (mine && !mine.gkError ? gkPanel(`My leave in ${mine.balances.year}`, '', peBalances(mine.balances)) : gkWait(mine)) +
      gkPanel('Ask for leave', 'Your request goes to a manager or the owner; nothing is booked until it is approved. Weekly offs and holidays are not counted.', askForm)],
    toDecide && ['decide', 'To decide', () => gkPanel('Requests waiting for your decision', 'Leave and attendance fixes. Open each one to approve or send it back.', toDecide)],
    peCanBrowse() && ['team', 'Team calendar', () => gkPanel('Who is away', '', peMonthBar(month) + teamList)],
    ['requests', 'My requests', () => gkPanel('My leave and attendance requests', '', myRequests) + gkPanel('My expense claims', '', claimList)],
    ['attendance', 'Attendance', () => mine && !mine.gkError ? gkPanel('My attendance', 'Each day of the month from the work calendar, approved leave, logged time and approved fixes.',
      peMonthBar(month) + peAttendance(mine.attendance) + peFixForm(mine)) : gkWait(mine)],
  ]);
}

const peTakeBack = r => gkButton('takeBack', 'Take back', `data-id="${Number(r.ticket_id)}"`);

gkScreen('leave', {
  title: 'Leave', roles: ['admin', 'manager', 'architect', 'site_engineer', 'accounts'], view: peLeaveView,
  click: {
    openPerson: el => peOpenPerson(el.dataset.id),
    month: el => { state.gk.ui.peMonth = el.dataset.month; },
    review: el => senseOfferImmediateReview(Number(el.dataset.id), 'Request'),
    takeBack: async el => { if (await requestTakeBack(el.dataset.id)) gkForget('pe:'); },
    retryLeavePolicy: el => gkForget(`pe:policy:${Number(state.user?.id)}:${Number(el.dataset.year)}`),
    changeLeave: el => { state.gk.ui.peChangeLeave = Number(el.dataset.id); },
    closeChangeLeave: () => {
      delete state.gk.ui[peDraftKey('changeLeave', state.gk.ui.peChangeLeave)];
      state.gk.ui.peChangeLeave = 0;
    },
    cancelLeave: async el => {
      if (await askConfirm(leaveCancellationPrompt(el.dataset), 'Send cancellation for approval')) {
        await gkDraft(`/api/people/leave/${Number(el.dataset.id)}/cancel`, {});
        gkForget('pe:');
      }
    },
  },
  change: {leaveDate: el => peRemember(el.form)},
  submit: {
    ask: async form => {
      const ui = state.gk.ui, session = state.session;
      const draftKey = peDraftKey('ask'), errorKey = peDraftKey('askError'), busyKey = peDraftKey('askBusy');
      if (ui[busyKey]) return;
      const v = gkValues(form);
      ui[draftKey] = v;
      delete ui[errorKey];
      ui[busyKey] = true;
      form.setAttribute('aria-busy', 'true');
      const submit = form.querySelector('button[type="submit"]');
      if (submit) submit.disabled = true;
      const body = {leave_type: v.leave_type, from_date: v.from_date, to_date: v.to_date, reason: v.reason || ''};
      if (v.half_day) body.half_day = v.half_day;
      try {
        await gkDraft('/api/people/leave/ask', body, 'Leave asked for');
        if (session !== state.session) return;
        delete ui[draftKey];
        gkForget('pe:');
      } catch (err) {
        if (session !== state.session) return;
        // Validation is recoverable in this form. Keep it beside the fields,
        // not in a persistent message over the phone's submit button.
        if ([400, 409, 422].includes(err.status)) ui[errorKey] = err.message;
        else throw err;
      } finally {
        delete ui[busyKey];
      }
    },
    changeLeave: async form => {
      const v = gkValues(form);
      state.gk.ui[peDraftKey('changeLeave', form.dataset.id)] = v;
      const after = {user_id: Number(form.dataset.user), leave_type: v.leave_type, from_date: v.from_date, to_date: v.to_date, reason: v.reason || ''};
      if (v.half_day) after.half_day = v.half_day;
      await api(`/api/tickets/items/${Number(form.dataset.id)}`, {method: 'PATCH', body: JSON.stringify({after, note: 'Changed by the person who asked'})});
      delete state.gk.ui[peDraftKey('changeLeave', form.dataset.id)];
      state.gk.ui.peChangeLeave = 0;
      gkForget('pe:');
      notify('Leave request changed. It is still waiting for a decision.');
    },
    fix: peSendFix,
  },
});
