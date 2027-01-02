'use strict';
/* Time: add, edit and submit entries and record leave (Home -> My time); approve, send back or reject
   (Inbox -> Timesheets); working days, holidays and cost rates (Settings -> Working time). Everything drafts a
   change request through POST /api/time/propose. Loaded after newwork.js and gapkit.js. */

const TW_STATUS = {draft: ['Not submitted', 'warn'], sent_back: ['Sent back', 'warn'], submitted: ['Waiting for a manager', 'warn'], approved: ['Approved', 'good'], rejected: ['Rejected', 'critical']};
const TW_LEAVE = [['leave', 'Leave'], ['sick', 'Sick'], ['holiday', 'Holiday'], ['other', 'Other']];
// Every limit is asked for in hours. The server keeps the first three in minutes (key ends in _minutes) and converts nothing itself.
const TW_SETTINGS = [['work_daily_capacity_minutes', 'Working hours in a day'], ['time_daily_limit_minutes', 'Most hours anyone may log in a day'], ['time_weekly_limit_minutes', 'Most hours anyone may log in a week'], ['work_monthly_hours', 'Hours worked in a month (salary ÷ this = hourly cost)']];
const twInMinutes = key => key.endsWith('_minutes');
const TW_DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const twMins = m => { m = Number(m) || 0; return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`; };
// The server names each entry's person (with the sign-in name where two people share one); the account list is the fallback.
const twPerson = (id, name) => name || ((state.users || []).find(u => u.id === id) || {}).display_name || (id === state.user?.id ? 'You' : `Person #${Number(id)}`);
const twStatus = s => pill(...(TW_STATUS[s] || [s, '']));
const twTasks = () => (state.tasks || []).filter(t => !(typeof taskIsClosed === 'function' ? taskIsClosed(t) : (t.is_closed ?? ['done', 'closed', 'cancelled'].includes(t.status))));   // a finished task takes no new time (the server's one list)
const twIsMine = t => typeof tpIsMine !== 'function' || tpIsMine(t);
const twTasksMineFirst = () => { const all = twTasks(); return [...all.filter(twIsMine), ...all.filter(t => !twIsMine(t))]; };
const twTaskChoice = t => [t.id, t.title + (twIsMine(t) ? '' : ` (${t.assignee || 'nobody'})`)];      // whose it is, when it is not yours
const twTaskName = id => ((state.tasks || []).find(t => t.id === Number(id)) || {}).title || `Task ${Number(id)}`;
const twOn = e => e.task_id ? esc(twTaskName(e.task_id)) : esc(e.activity);
const twLeaveWord = k => (Object.fromEntries(TW_LEAVE)[k] || String(k || '').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()));
const twHours = m => String(Number(((Number(m) || 0) / 60).toFixed(3)));   // 90 -> '1.5', for a form that asks in hours

const twSubmitting = new Set();
let twSavingEntry = false;

async function twPropose(kind, data, requestKey = null) {
  // Time typed in is only kept: it reaches a manager once it is submitted, so the message says so and leads there.
  const kept = kind === 'time_log' ? ['Saved, but not submitted yet. A manager sees it after you submit it.', {label: 'Submit it', run: twOpenSubmit}] : [];
  await gkDraft('/api/time/propose', {kind, data, ...(requestKey ? {request_key: requestKey} : {})}, 'Drafted', ...kept);
  gkForget('tw:');
  if (state.nw) state.nw.time = null;
}

function twOpenSubmit() {
  state.gk.ui.twSection = 'submit';
  if (state.view === 'mytime') render(); else switchView('mytime');
}

/* ------------------------------------------------------------ added to My time ------------------------ */
function twTimeDraft() {
  const draft = state.gk.ui.timeDraft;
  return draft?.owner === state.user?.id ? draft : {};
}

document.addEventListener('input', event => {
  const form = event.target.closest('[data-gk-submit="add"][data-time-entry]');
  if (form && !twSavingEntry) state.gk.ui.timeDraft = {...twTimeDraft(), owner: state.user.id, values: gkValues(form)};
});

function twMyPanels() {
  if (state.user?.role === 'viewer') return '';
  const mine = state.nw?.time?.entries ?? gkGet('tw:mine', async () =>
    (await api('/api/time/entries')).filter(e => e.user_id === state.user.id));
  const cal = gkGet('tw:cal', () => api('/api/time/calendar'));
  const tasks = twTasks();
  const draft = twTimeDraft();
  const values = draft.values || {};
  const error = draft.error ? `<p class="notice fail" role="alert">${esc(draft.error)}</p>` : '';
  const recovery = draft.keyConflict ? gkButton('newTimeEntry', 'Start new entry with these details') : '';
  const add = gkForm('add', error + recovery + twTargetFields(values) + gkInput('Date', 'work_date', 'required', 'date', values.work_date ?? localTodayIso()) +
    gkInput('Hours', 'hours', 'required inputmode="decimal" placeholder="1.5"', 'text', values.hours) +
    gkInput('Note (optional)', 'note', 'maxlength="1000"', 'text', values.note), twSavingEntry ? 'Saving…' : 'Save time entry', 'data-time-entry' + (twSavingEntry ? ' inert aria-busy="true"' : ''));
  let list = gkWait(mine);
  if (Array.isArray(mine)) {
    // A rejected entry is listed too: changing its time makes it a draft again, ready to submit.
    list = gkStackTable(['Date', 'On', 'Time', 'State', ''], mine.filter(e => e.status === 'draft' || e.status === 'rejected').map(e => [esc(dayText(e.work_date)),
      twOn(e), esc(twMins(e.minutes)), twStatus(typeof nwEntryState === 'function' ? nwEntryState(e) : e.status) + (e.decision_reason ? `<br><small class="muted">${e.status === 'rejected' ? 'Rejected' : 'Sent back'}: ${esc(e.decision_reason)}</small>` : ''),
      `${e.status === 'draft' ? gkButton('submit', 'Submit', `data-id="${Number(e.id)}"${twSubmitting.has(Number(e.id)) ? ' disabled' : ''}`) + ' ' : ''}${gkButton('edit', 'Change', `data-id="${Number(e.id)}"`)}`]),
    'Nothing is waiting to be submitted.');
    const editing = mine.find(e => e.id === Number(state.gk.ui.twEditId));
    if (editing) list = twEditForm(editing) + list;
  }
  // Leave is asked for under People, Leave, so the balances, the monthly limit and a manager's approval apply to it.
  const leaveForm = `<p class="muted">To take leave, ask for it under People, Leave. It goes to a manager or the owner, and your balance is checked.</p>` +
    gkButton('askLeave', 'Ask for leave');
  let leave = gkWait(cal);
  if (cal && cal.leave) {
    // Leave still to come (or under way) first, soonest first; past leave after it, latest first.
    const today = localTodayIso();
    const ownLeave = cal.leave.filter(l => l.user_id === state.user.id);
    const ahead = ownLeave.filter(l => String(l.end_date) >= today).sort((a, b) => String(a.start_date).localeCompare(String(b.start_date)));
    const past = ownLeave.filter(l => String(l.end_date) < today).sort((a, b) => String(b.start_date).localeCompare(String(a.start_date)));
    leave = gkStackTable(['From', 'To', 'Kind', ''], [...ahead, ...past].map(l => [esc(dayText(l.start_date)), esc(dayText(l.end_date)), esc(twLeaveWord(l.kind)+(PE_HALVES[l.half_day]?' · '+PE_HALVES[l.half_day]:'')),
      gkButton('cancelLeave', 'Cancel leave', `data-id="${Number(l.id)}" data-source="${esc(l.source || '')}" data-start="${esc(l.start_date)}" data-end="${esc(l.end_date)}" data-half="${esc(l.half_day||'')}"`)]), state.nw?.time?.asked?.length ? 'No approved leave yet.' : 'No leave recorded.') + (state.nw?.time?.asked?.length ? nwAskedLeave(state.nw.time.asked) : '');
  }
  const estimate = roleIn('TASK_CREATE_ROLES') && tasks.length
    ? gkPanel('Estimate a task', 'Used by the workload warning.', gkForm('estimate', gkSelect('Task', 'task_id', tasks.map(t => [t.id, t.title]), tasks[0].id) +
      gkInput('Estimate in hours', 'hours', 'required inputmode="decimal"'), 'Draft estimate')) : '';
  const toSubmit = Array.isArray(mine) ? mine.filter(e => e.status === 'draft').length : 0;
  return gkSections('twSection', [
    state.nw?.time?.settings?.can_log_time !== false && ['add', 'Add time', () => gkPanel('Add time', 'For work the timer did not catch. Saving keeps it; a manager sees it after you submit it.', add)],
    ['submit', toSubmit ? `Submit (${toSubmit})` : 'Submit', () => gkPanel('Submit your time', 'Submitted time goes to a manager.', list)],
    ['leave', 'My leave', () => gkPanel('My leave', '', leave + leaveForm)],
    estimate && ['estimate', 'Estimate a task', () => estimate],
  ]);
}

/* The task and general activity boxes of Add time; a change fills them with the entry's own (its task is offered even
   when it has since finished, so the form opens as it was saved). */
function twTargetFields(e = {}) {
  const tasks = twTasksMineFirst();
  const own = e.task_id && !tasks.some(t => t.id === Number(e.task_id)) ? [[Number(e.task_id), twTaskName(e.task_id)]] : [];
  return gkSelect('Task', 'task_id', [['', 'A general activity instead'], ...own, ...tasks.map(twTaskChoice)], e.task_id ? String(e.task_id) : '') +
    gkInput('General activity (if no task)', 'activity', 'maxlength="80"', 'text', e.activity || '');
}

/* Changing an entry: every box of Add time, filled in, with the same labels and limits. Only what changed is sent. */
function twEditForm(e) {
  return gkPanel('Change this entry', `On ${twOn(e)}. Only what you change is sent, and the entry waits to be submitted again.`,
    gkForm('editTime', twTargetFields(e) + gkInput('Date', 'work_date', 'required', 'date', e.work_date || '') +
      gkInput('Hours', 'hours', 'required inputmode="decimal" placeholder="1.5"', 'text', twHours(e.minutes)) +
      gkInput('Note (optional)', 'note', 'maxlength="1000"', 'text', e.note || ''), 'Save change', `data-id="${Number(e.id)}"`) +
    gkButton('cancelEdit', 'Cancel'));
}

/* Hours typed by a person ("1.5") to whole minutes. */
function twMinutes(raw, most = 24) {
  const hours = Number(String(raw ?? '').trim());
  const minutes = Math.round(hours * 60);
  if (!String(raw ?? '').trim() || !Number.isFinite(hours) || minutes < 1) throw new Error('Give the time in hours, for example 1.5.');
  if (hours > most) throw new Error(`One entry can be at most ${most} hours.`);
  return minutes;
}

const twAny = {   // handlers for the panels added to My time (not a screen of its own)
  submit: {
    add: async form => {
      if (twSavingEntry) return;
      const v = gkValues(form);
      twSavingEntry = true;
      const save = form.querySelector?.('button[type=submit]');
      if (save) save.disabled = true;
      form.inert = true;
      const draft = {...twTimeDraft(), owner: state.user.id, values: v};
      delete draft.error;
      delete draft.keyConflict;
      state.gk.ui.timeDraft = draft;
      try {
        if (!v.task_id === !v.activity) throw new Error('Choose one: a task, or a general activity.');
        const data = {...(v.task_id ? {task_id: Number(v.task_id)} : {activity: v.activity}), work_date: v.work_date,
          minutes: twMinutes(v.hours), note: v.note || '', source: 'manual'};
        draft.requestKey ||= formRequestKey();
        await twPropose('time_log', data, draft.requestKey);
        if (state.gk.ui.timeDraft === draft) delete state.gk.ui.timeDraft;
      } catch (err) {
        if (err.status === 409 && err.data?.detail === 'This request was already sent with different details. Review the original ticket.') {
          draft.keyConflict = true;
          draft.error = 'Your earlier time entry was already sent with different details. Review it under Submit before starting another entry.';
        } else if (draft.requestKey && (err instanceof TypeError || err.status === 408 || err.status >= 500)) {
          draft.error = 'The entry may already be saved. Retry Save time entry with the same details to safely check the original save.';
        } else draft.error = err.message;
      } finally {
        twSavingEntry = false;
        if (form.isConnected) { form.inert = false; if (save) save.disabled = false; }
      }
    },
    estimate: async form => { const v = gkValues(form); await twPropose('task_estimate', {task_id: Number(v.task_id), minutes: twMinutes(v.hours, 1666)}); },
    editTime: async form => {
      const id = Number(form.dataset.id);
      const mine = state.nw?.time?.entries ?? state.gk.data['tw:mine']?.value;
      const e = (Array.isArray(mine) ? mine : []).find(x => x.id === id) || {};
      const v = gkValues(form);
      const data = {entry_id: id};
      if (v.task_id !== undefined || v.activity !== undefined) {
        // The same rule as Add time: a task or a general activity, never both, so a typed activity is not dropped.
        const taskId = v.task_id ? Number(v.task_id) : null, activity = String(v.activity || '').trim();
        if (!taskId === !activity) throw new Error('Choose one: a task, or a general activity.');
        if (taskId !== (e.task_id ? Number(e.task_id) : null) || activity !== (e.task_id ? '' : (e.activity || ''))) {
          if (taskId) data.task_id = taskId; else data.activity = activity;
        }
      }
      if (v.work_date !== undefined && v.work_date !== (e.work_date || '')) data.work_date = v.work_date;
      if (v.hours !== undefined) { const minutes = twMinutes(v.hours); if (minutes !== Number(e.minutes)) data.minutes = minutes; }
      if (v.note !== undefined && v.note !== (e.note || '')) data.note = v.note;
      if (Object.keys(data).length === 1) throw new Error('Nothing is changed yet. Change the task, date, hours or note first.');
      await twPropose('time_edit', data);
      state.gk.ui.twEditId = null;
    },
  },
  click: {
    newTimeEntry: async () => {
      const draft = twTimeDraft();
      if (twSavingEntry || !draft.keyConflict) return;
      // The earlier submission is separate. Only this deliberate action starts a new save.
      state.gk.ui.timeDraft = {owner: state.user.id, values: draft.values, requestKey: formRequestKey()};
    },
    submit: async el => {
      const entryId = Number(el.dataset.id);
      if (twSubmitting.has(entryId)) return;
      twSubmitting.add(entryId);
      el.disabled = true;
      try {
        await twPropose('time_submit', {entry_id: entryId});
      } finally {
        twSubmitting.delete(entryId);
        el.disabled = false;
      }
    },
    edit: async el => { state.gk.ui.twEditId = Number(el.dataset.id); },
    cancelEdit: async () => { state.gk.ui.twEditId = null; },
    askLeave: async () => switchView('leave'),
    cancelLeave: async el => { if (await askConfirm(leaveCancellationPrompt(el.dataset), 'Send cancellation for approval')) await twPropose('leave_cancel', {leave_id: Number(el.dataset.id), source: el.dataset.source || ''}); },
  },
};
Object.assign(GK_SCREENS._any.click, twAny.click);
Object.assign(GK_SCREENS._any.submit, twAny.submit);

if (typeof NW_VIEWS !== 'undefined') {
  const twBase = NW_VIEWS.mytime[1];
  NW_VIEWS.mytime = ['My time', () => twBase(twMyPanels)];
  const twRender = render;
  render = function () {
    twRender();
    if (state.view === 'mytime') gkHubBar();
  };
}

/* ------------------------------------------------------------ Timesheets (managers) ------------------- */
function twSheetsView() {
  const title = 'Timesheets';
  const rows = gkGet('tw:submitted', () => api('/api/time/entries?status=submitted'));
  let list = gkWait(rows);
  if (Array.isArray(rows)) {
    // The owner may decide on their own time (owner decision); everyone else needs a second person.
    const ownBlocked = e => e.user_id === state.user.id && state.user.role !== 'admin';
    const totals = {}, names = {};
    rows.forEach(e => { totals[e.user_id] = (totals[e.user_id] || 0) + (Number(e.minutes) || 0); names[e.user_id] = e.person_name; });
    const summary = Object.keys(totals).length > 1
      ? `<p class="muted">${Object.entries(totals).map(([uid, m]) => `${esc(twPerson(Number(uid), names[uid]))}: ${esc(twMins(m))}`).join(' · ')}</p>` : '';
    list = summary + gkDecisionCards('tw:sheets', rows.map(e => ({
      id: e.id, title: esc(twPerson(e.user_id, e.person_name)) + ' on ' + twOn(e),
      facts: [['Date', esc(dayText(e.work_date))], ['Time', esc(twMins(e.minutes))], ['Note', esc(e.note || 'No note')]],
      note: ownBlocked(e) ? 'Your own time. Someone else decides on it.' : '',
      actions: ownBlocked(e) ? '' : `${gkButton('approve', 'Approve', `data-id="${Number(e.id)}"`, true)} ${gkButton('back', 'Send back', `data-id="${Number(e.id)}"`)} ${gkButton('reject', 'Reject', `data-id="${Number(e.id)}"`)}`,
    })), 'No time is waiting for you.');
  }
  return head(title, state.user?.role === 'admin' ? 'Submitted time waiting for a decision.' : 'Submitted time waiting for a decision. Someone else decides on your own time.') + gkPanel('Waiting', '', list);
}

async function twDecide(kind, id, question) {
  const data = {entry_id: Number(id)};
  if (question) {
    const reason = await askText(question, '', 'Save');
    if (!reason || !String(reason).trim()) return;
    data.reason = String(reason).trim();
  }
  await twPropose(kind, data);
  gkDecided('tw:sheets', id);
}

gkScreen('timesheets', {
  title: 'Timesheets', roles: ['admin', 'manager'], view: twSheetsView,
  click: {
    approve: el => twDecide('time_approve', el.dataset.id),
    back: el => twDecide('time_send_back', el.dataset.id, 'What should they correct?'),
    reject: el => twDecide('time_reject', el.dataset.id, 'Why is this time rejected?'),
  },
});

/* ------------------------------------------------------------ Working time settings ------------------- */
function twSettingsView() {
  const title = 'Working time';
  const settings = gkGet('tw:settings', () => api('/api/time/settings'));
  const cal = gkGet('tw:cal', () => api('/api/time/calendar'));
  let limits = gkWait(settings);
  if (settings && !settings.gkError) {
    const off = settings.work_week_off || [];
    limits = gkForm('limits',
      `<div class="tw-limits">` + TW_SETTINGS.map(([key, label]) =>
        gkInput(label, key, 'required inputmode="decimal"', 'text', twInMinutes(key) ? twHours(settings[key]) : settings[key])).join('') + `</div>` +
      `<fieldset class="tw-days"><legend>Weekly days off <span class="muted">(up to three)</span></legend>` +
      TW_DAYS.map((d, i) => `<label class="tw-day"><input type="checkbox" name="day${i}" value="${i}"${off.includes(i) ? ' checked' : ''}><span>${d}</span></label>`).join('') +
      `</fieldset><p class="muted">Only what you change is sent, as one change request for the Admin to approve.</p>`,
      'Send changes for approval');
  }
  let holidays = gkWait(cal);
  if (cal && cal.holidays) {
    holidays = gkStackTable(['Date', 'Holiday', ''], cal.holidays.map(h => [esc(dayText(h.date)), esc(h.name), isAdmin() ? gkButton('unholiday', 'Remove', `data-id="${Number(h.id)}"`) : '']), 'No holidays recorded.') +
      (isAdmin() ? gkForm('holiday', gkInput('Date', 'date', 'required', 'date') + gkInput('Name', 'name', 'required maxlength="120"'), 'Draft holiday') : '');
  }
  const rates = gkGet('tw:rates', () => api('/api/time/rates'));
  const people = (state.users || []).filter(u => u.active !== false);
  let rateList = gkWait(rates);
  if (Array.isArray(rates)) {
    rateList = gkStackTable(['Person', 'Per hour', 'From'], rates.map(r => [esc(twPerson(r.user_id)), esc(gkRs(r.rate_paise_per_hour)), esc(dayText(r.effective_from))]), 'No cost rate recorded.') +
      (people.length ? gkForm('rate', gkSelect('Person', 'user_id', people.map(u => [u.id, u.display_name]), people[0].id) +
        gkInput('Cost per hour (₹)', 'rupees', 'required inputmode="decimal"') + gkInput('Applies from', 'effective_from', 'required', 'date'), 'Draft rate') : '');
  }
  // Project and task rules are studio rules too; they used to sit at the bottom of AI settings.
  return head(title, 'Limits, days off, holidays, what an hour costs, and project and task rules.') + gkSections('wtSection', [
    isAdmin() && ['limits', 'Limits and days off', () => gkPanel('Limits and days off', '', limits)],
    ['holidays', 'Holidays', () => gkPanel('Holidays', '', holidays)],
    ['rates', 'Cost rates', () => gkPanel('Cost rates', 'Seen only by roles that see money.', rateList)],
    isAdmin() && typeof projectControlsPanelHtml === 'function' && ['projects', 'Project rules', () => projectControlsPanelHtml()],
    isAdmin() && typeof taskControlsPanelHtml === 'function' && ['tasks', 'Task rules', () => taskControlsPanelHtml()],
  ]);
}

gkScreen('worktime', {
  title: 'Working time', roles: ['admin'], view: twSettingsView,
  click: {unholiday: async el => { if (await askConfirm('Draft removing this holiday?', 'Draft removal')) await twPropose('holiday_remove', {holiday_id: Number(el.dataset.id)}); }},
  submit: {
    limits: async form => {
      const now = state.gk.data['tw:settings']?.value;
      if (!now || now.gkError) throw new Error('The current settings are still loading. Try again in a moment.');
      const v = gkValues(form), changes = [];
      for (const [key, label] of TW_SETTINGS) {
        const typed = Number(String(v[key] ?? '').trim());
        if (!Number.isFinite(typed) || typed <= 0) throw new Error(`${label}: give a number of hours, for example 8 or 7.5.`);
        const value = twInMinutes(key) ? Math.round(typed * 60) : Math.round(typed);
        if (value !== Number(now[key])) changes.push({key, value});
      }
      const days = TW_DAYS.map((_, i) => i).filter(i => v[`day${i}`] !== undefined);
      if (days.join() !== [...(now.work_week_off || [])].sort().join()) changes.push({key: 'work_week_off', value: days});
      if (!changes.length) { notify('Nothing has changed.'); return; }
      await gkDraft('/api/time/propose-settings', {changes}, changes.length === 1 ? 'One setting sent' : `${changes.length} settings sent`);
      gkForget('tw:');
    },
    holiday: async form => { const v = gkValues(form); await twPropose('holiday_add', {date: v.date, name: v.name}); },
    rate: async form => {
      const v = gkValues(form), paise = gkPaise(v.rupees);
      if (!paise) throw new Error('Give the cost per hour in rupees, for example 450.');
      await twPropose('rate_set', {user_id: Number(v.user_id), rate_paise_per_hour: paise, effective_from: v.effective_from});
    },
  },
});
