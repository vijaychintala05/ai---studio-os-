'use strict';
/* Settings -> All settings (Admin).
   All settings lists every setting StudioOS has (studioos/settings_catalog.py), grouped, with its value now and where
   that value comes from: saved here, the server's settings file, or the default. The Admin changes or resets a setting
   here (PUT or DELETE /api/settings/all/{key}, each with an audit entry), drafts a change request for the few that are
   business rules, or follows a link to the screen that owns the rest. Passwords and keys are never shown.
   Each person's own quiet hours, email notices and calendar link stay in the Notices panel (notify.js).
   Loaded after gapkit.js. No inline styles or handlers (strict CSP). */

const AS_URL = '/api/settings/all';
const AS_SOURCE = {saved: 'Saved here', server: 'Server file', default: 'Default'};   // where the value in use comes from

/* Plain text that a setting matches when someone searches. */
function asMatches(setting, query) {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return true;
  const text = [setting.label, setting.help, setting.note, setting.shown, setting.words, setting.key.replace(/_/g, ' ')].join(' ').toLowerCase();
  return q.split(/\s+/).every(word => text.includes(word));      // every typed word, in any order
}

/* What the person typed, ready to send. Money is typed in rupees and saved in paise. Returns {value} or {error}. */
function asTyped(setting, raw) {
  const text = String(raw ?? '').trim();
  if (setting.kind === 'money') {
    const paise = gkPaise(text);
    return paise === null ? {error: `${setting.label}: type an amount in rupees, like 2000 or 2000.50.`} : {value: paise};
  }
  if (setting.kind === 'bool') return {value: text === 'true'};
  return {value: text};
}

function asInput(s) {
  const name = 'value';
  if (s.kind === 'guidance') {
    return `<textarea class="form-input" name="${name}" aria-label="${esc(s.label)}" maxlength="200" rows="3">${esc(s.value || '')}</textarea>`;
  }
  if (s.kind === 'list') {
    return `<textarea class="form-input" name="${name}" aria-label="${esc(s.label)}" rows="6" placeholder="One on each line">${esc(s.value || '')}</textarea>`;
  }
  if (s.kind === 'bool') {
    return `<select class="form-input" name="${name}" aria-label="${esc(s.label)}">${gkOptions([['true', 'On'], ['false', 'Off']], String(Boolean(s.value)))}</select>`;
  }
  if (s.choices) {
    return `<select class="form-input" name="${name}" aria-label="${esc(s.label)}">${gkOptions(s.choices.map(c => [c.value, c.label]), String(s.value ?? ''))}</select>`;
  }
  const shown = s.kind === 'money' ? (Number(s.value || 0) / 100).toFixed(2) : (s.value ?? '');
  const mode = ['int', 'decimal', 'money'].includes(s.kind) ? ' inputmode="decimal"' : '';
  const hint = s.kind === 'url' ? ' placeholder="https://app.example.com"' : '';
  return `<input class="form-input" type="text" name="${name}" value="${esc(shown)}" aria-label="${esc(s.label)}" maxlength="200"${mode}${hint}>`;
}

/* What is in use now. The marker beside it (saved here, server file, default) is the one thing this screen asks the eye to
   find first, so it is the only coloured element in a row. */
function asNow(s) {
  if (s.edit === 'screen') return '<span class="muted">Set on its own screen</span>';
  const tone = {saved: 'good', server: '', default: 'gray'}[s.source] ?? '';
  const parts = [`<span class="as-value">${esc(s.shown)}</span>`];
  if (s.source) parts.push(pill(AS_SOURCE[s.source] || s.source, tone));
  const notes = [];
  if (s.edit === 'panel' && s.source === 'saved' && s.server_shown) notes.push(`Server file says ${s.server_shown}.`);
  if (s.edit === 'panel' && s.source === 'server' && s.default_shown) notes.push(`Default is ${s.default_shown}.`);
  if (s.ceiling) notes.push(s.server_shown ? `The server limit is ${s.server_shown}. You can only lower it here.` : 'Set a limit in the server file first.');
  return `<div class="as-now-line">${parts.join(' ')}</div>` + notes.map(n => `<div class="muted">${esc(n)}</div>`).join('');
}

function asChange(s) {
  const name = esc(s.label);
  if (s.edit === 'screen') return `<button type="button" class="btn btn-secondary btn-sm" data-gk-click="as-open" data-key="${esc(s.key)}" aria-label="Open the screen for ${name}">Open screen</button>`;
  if (s.edit === 'server') {
    const where = s.env ? ` as <code>${esc(s.env)}</code>` : '';
    return `<span class="muted">${s.secret ? 'Kept on the server' : 'Set in the server file'}${where}</span>`;
  }
  const attrs = `data-key="${esc(s.key)}"`;
  if (s.edit === 'request') {
    return `<form class="as-form" data-gk-submit="as-request" ${attrs}>${asInput(s)}<button type="submit" class="btn btn-secondary btn-sm" aria-label="Ask to change ${name}">Ask to change</button></form>`;
  }
  const reason = s.kind === 'guidance'
    ? '<input class="form-input" name="reason" maxlength="100" aria-label="Reason for change" placeholder="Reason for change (optional)">'
    : '';
  const reset = s.source === 'saved' ? gkButton('as-reset', s.server_shown ? 'Use server value' : 'Use default', `${attrs} aria-label="${s.server_shown ? 'Use the server value' : 'Use the default'} for ${name}"`) : '';
  return `<form class="as-form" data-gk-submit="as-save" ${attrs}>${asInput(s)}${reason}<button type="submit" class="btn btn-primary btn-sm" aria-label="Save ${name}">Save</button>${reset}</form>`;
}

function asRow(s) {
  // One line of help stays in view; the longer note (limits, side effects) folds under "More" so a group reads as a list.
  const about = (s.help ? `<p class="muted">${esc(s.help)}</p>` : '') +
    (s.note ? `<details class="as-more"><summary>More</summary><p class="muted">${esc(s.note)}</p></details>` : '');
  return `<li class="as-row"><div class="as-what"><strong>${esc(s.label)}</strong>${about}</div>` +
    `<div class="as-now">${asNow(s)}</div><div class="as-change">${asChange(s)}</div></li>`;
}

function asGroupHtml(group, query) {
  const list = group.settings.filter(s => asMatches(s, query));
  if (!list.length) return '';
  return gkPanel(group.title, group.about, `<ul class="as-list">${list.map(asRow).join('')}</ul>`);
}

function asHistoryHtml() {
  const rows = gkGet('as:history', () => api(AS_URL + '/history'));
  if (!rows || rows.gkError) return gkPanel('Changes', '', gkWait(rows));
  const summary = row => {
    const revision = row.guidance_revision;
    if (!revision) return esc(row.what);
    const id = Number(row.id);
    return `<details><summary>${esc(row.what)}</summary>
      <p>${esc(revision.value || 'No guidance')}</p>
      ${revision.reason ? `<p class="muted">${esc(revision.reason)}</p>` : ''}
      ${gkButton('as-restore-guidance', 'Restore as a new version', `data-key="${esc(revision.key)}" data-id="${id}"`)}
    </details>`;
  };
  return gkPanel('Changes', 'Newest first. Restoring guidance writes a new entry.',
    gkStackTable(['When', 'Who', 'What'], rows.map(r => [esc(r.when ? time(r.when) : ''), esc(r.who), summary(r)]), 'No setting has been changed yet.'));
}

function asView() {
  const title = 'All settings';
  const sub = 'Browse or search every setting. Settings history shows who changed what.';
  const data = gkGet('as:all', () => api(AS_URL));
  if (!data || data.gkError) return head(title, sub) + gkWait(data);
  const query = state.gk.ui.asQuery || '';
  const c = data.counts || {};
  const find = `<form class="as-find" data-gk-submit="as-find" role="search"><input class="form-input" type="search" name="q" value="${esc(query)}" placeholder="Find a setting" aria-label="Find a setting" maxlength="60">` +
    `<button type="submit" class="btn btn-secondary btn-sm">Find</button>${query ? gkButton('as-clear', 'Show all') : ''}</form>`;
  const counts = `<p class="muted as-counts">${Number(c.panel || 0)} can be changed here; the rest are on their own screens or in the server file.</p>`;
  let body;
  if (query) {
    body = data.groups.map(g => asGroupHtml(g, query)).join('') || '<p class="muted section-gap">No setting matches that. Try another word.</p>';
  } else {
    body = gkSections('asGroup', data.groups.map(g => [g.id, g.title, () => asGroupHtml(g, '')]).concat([['history', 'Changes', asHistoryHtml]]));
  }
  return head(title, sub) + `<section class="settings-search">${find}${counts}</section>` + body;
}

// Opens the screen that owns a setting at the right tab, with a way back here.
function asOpenScreen(el) {
  const s = asSpec(el.dataset.key);
  if (!s) return;
  const [where, at] = s.place || [];
  if (where === '#') state.gk.ui.asScrollTo = at;
  else if (where) state.gk.ui[where] = at;
  flowReturnTo('Settings', s.view, () => switchView('allsettings'));
  switchView(s.view);
}
if (typeof onAfterRender === 'function') onAfterRender(() => {
  const id = state.gk?.ui.asScrollTo, spot = id && document.getElementById(id);
  if (!spot) return;
  delete state.gk.ui.asScrollTo;
  spot.setAttribute('tabindex', '-1');
  spot.focus({preventScroll: true});
  spot.scrollIntoView({block: 'start'});
});

function asSpec(key) {
  const data = state.gk.data['as:all']?.value;
  for (const g of (data?.groups || [])) for (const s of g.settings) if (s.key === key) return s;
  return null;
}

async function asSave(form) {
  const s = asSpec(form.dataset.key);
  if (!s) return;
  const typed = asTyped(s, form.elements.value.value);
  if (typed.error) { notify(typed.error, true); return; }
  const body = {value: typed.value};
  if (s.kind === 'guidance') body.reason = form.elements.reason?.value || '';
  const r = await api(`${AS_URL}/${encodeURIComponent(s.key)}`, {method: 'PUT', body: JSON.stringify(body)});
  gkForget('as:');
  notify(r.message || 'Saved.');
}

async function asRestoreGuidance(el) {
  const key = el.dataset.key;
  const id = Number(el.dataset.id);
  const row = state.gk.data['as:history']?.value?.find?.(entry => entry.id === id);
  if (!row?.guidance_revision || row.guidance_revision.key !== key) return;
  const session = state.session;
  if (!await askConfirm('Restore this guidance as a new version?', 'Restore version') || state.session !== session) return;
  const response = await api(`${AS_URL}/${encodeURIComponent(key)}`, {method: 'PUT',
    body: JSON.stringify({restore_revision: id, reason: 'Restored from settings history'})});
  gkForget('as:');
  notify(response.message || 'Guidance restored.');
}

async function asReset(el) {
  const s = asSpec(el.dataset.key);
  if (!s) return;
  const r = await api(`${AS_URL}/${encodeURIComponent(s.key)}`, {method: 'DELETE'});
  gkForget('as:');
  notify(r.message || 'Reset.');
}

async function asRequest(form) {
  const s = asSpec(form.dataset.key);
  if (!s || !s.request) return;
  const value = form.elements.value.value;
  if (value === s.value) { notify(`${s.label} is already ${s.shown}.`); return; }
  await gkDraft(s.request.url, {kind: s.request.kind, data: {key: s.request.key, value}}, `Drafted a change to "${s.label}"`);
  gkForget('as:');
}

gkScreen('allsettings', {
  title: 'All settings', roles: ['admin'], view: asView,
  click: {'as-open': asOpenScreen, 'as-reset': asReset, 'as-restore-guidance': asRestoreGuidance, 'as-clear': () => { state.gk.ui.asQuery = ''; }},
  change: {},
  submit: {'as-save': asSave, 'as-request': asRequest, 'as-find': form => { state.gk.ui.asQuery = String(form.elements.q.value || '').trim(); }},
});
