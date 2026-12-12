'use strict';
/* Settings -> All settings (Admin).
   All settings lists every setting StudioOS has (studioos/settings_catalog.py), grouped, with its value now and where
   that value comes from: saved here, the server's settings file, or the default. The Admin changes or resets a setting
   here (PUT or DELETE /api/settings/all/{key}, each with an audit entry), drafts a change request for the few that are
   business rules, or follows a link to the screen that owns the rest. Passwords and keys are never shown.
   Each person's own quiet hours, email notices and calendar link stay in the Notices panel (notify.js).
   Loaded after gapkit.js. No inline styles or handlers (strict CSP). */

const AS_URL = '/api/settings/all';
const AS_SOURCE = {saved: 'Saved here', server: 'Server file', default: 'Default'};

/* Plain text that a setting matches when someone searches. Exposed for the node test. */
function asMatches(setting, query) {
  const q = String(query || '').trim().toLowerCase();
  if (!q) return true;
  return [setting.label, setting.help, setting.note, setting.shown, setting.key.replace(/_/g, ' ')]
    .some(t => String(t || '').toLowerCase().includes(q));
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
  if (s.kind === 'bool') {
    return `<select class="form-input" name="${name}" aria-label="${esc(s.label)}">${gkOptions([['true', 'On'], ['false', 'Off']], String(Boolean(s.value)))}</select>`;
  }
  if (s.choices) {
    return `<select class="form-input" name="${name}" aria-label="${esc(s.label)}">${gkOptions(s.choices.map(c => [c.value, c.label]), s.value)}</select>`;
  }
  const shown = s.kind === 'money' ? (Number(s.value || 0) / 100).toFixed(2) : (s.value ?? '');
  const mode = ['int', 'decimal', 'money'].includes(s.kind) ? ' inputmode="decimal"' : '';
  const hint = s.kind === 'url' ? ' placeholder="https://app.example.com"' : '';
  return `<input class="form-input" type="text" name="${name}" value="${esc(shown)}" aria-label="${esc(s.label)}" maxlength="200"${mode}${hint}>`;
}

function asWhere(s) {
  if (s.edit === 'screen') return '<span class="muted">On its own screen</span>';
  const parts = [`<strong>${esc(s.shown)}</strong>`];
  if (s.source) parts.push(pill(AS_SOURCE[s.source] || s.source, s.source === 'saved' ? 'good' : ''));
  if (s.edit === 'panel' && s.source === 'saved' && s.server_shown) parts.push(`<span class="muted">Server file: ${esc(s.server_shown)}</span>`);
  if (s.edit === 'panel' && s.source !== 'saved' && s.default_shown && s.source !== 'default') parts.push(`<span class="muted">Default: ${esc(s.default_shown)}</span>`);
  if (s.ceiling) parts.push(`<span class="muted">${s.server_shown ? 'The server limit is ' + esc(s.server_shown) + '; you can only lower it here.' : 'Set a limit on the server first.'}</span>`);
  return parts.join(' ');
}

function asChange(s) {
  if (s.edit === 'screen') return `<button type="button" class="btn btn-secondary btn-sm" data-view="${esc(s.view)}">Open</button>`;
  if (s.edit === 'server') return `<span class="muted">${s.secret ? 'Kept on the server' : 'Set in the server\'s settings file'}</span>`;
  const attrs = `data-key="${esc(s.key)}"`;
  if (s.edit === 'request') {
    return `<form class="row-actions" data-gk-submit="as-request" ${attrs}>${asInput(s)}<button type="submit" class="btn btn-secondary btn-sm">Ask to change</button></form>`;
  }
  const reset = s.source === 'saved' ? gkButton('as-reset', s.server_shown ? 'Use server value' : 'Use default', attrs) : '';
  return `<form class="row-actions" data-gk-submit="as-save" ${attrs}>${asInput(s)}<button type="submit" class="btn btn-primary btn-sm">Save</button>${reset}</form>`;
}

function asRow(s) {
  const about = [s.help, s.note].filter(Boolean).map(t => `<div class="muted">${esc(t)}</div>`).join('');
  return [`<strong>${esc(s.label)}</strong>${about}`, asWhere(s), asChange(s)];
}

function asGroupHtml(group, query) {
  const list = group.settings.filter(s => asMatches(s, query));
  if (!list.length) return '';
  return gkPanel(group.title, group.about, gkStackTable(['Setting', 'Now', 'Change'], list.map(asRow), 'Nothing here.'));
}

function asHistoryHtml() {
  const rows = gkGet('as:history', () => api(AS_URL + '/history'));
  if (!rows || rows.gkError) return gkPanel('Changes', '', gkWait(rows));
  return gkPanel('Changes', 'The latest setting changes, newest first. This list cannot be edited.',
    gkStackTable(['When', 'Who', 'What'], rows.map(r => [esc(r.when ? new Date(r.when).toLocaleString() : ''), esc(r.who), esc(r.what)]), 'No setting has been changed yet.'));
}

function asView() {
  const title = 'All settings';
  const sub = 'Every setting StudioOS has, in one place. Each change is saved with your name in the history below.';
  const data = gkGet('as:all', () => api(AS_URL));
  if (!data || data.gkError) return head(title, sub) + gkWait(data);
  const query = state.gk.ui.asQuery || '';
  const c = data.counts || {};
  const find = `<form class="row-actions" data-gk-submit="as-find" role="search"><input class="form-input" type="search" name="q" value="${esc(query)}" placeholder="Find a setting, like spending, email or prefix" aria-label="Find a setting" maxlength="60">` +
    `<button type="submit" class="btn btn-secondary btn-sm">Find</button>${query ? gkButton('as-clear', 'Show all') : ''}</form>`;
  const counts = `<p class="muted">${Number(c.panel || 0)} you can change here, ${Number(c.request || 0)} by change request, ${Number(c.screen || 0)} on their own screens, ${Number(c.server || 0)} only on the server.</p>`;
  let body;
  if (query) {
    body = data.groups.map(g => asGroupHtml(g, query)).join('') || '<p class="muted section-gap">No setting matches that. Try another word.</p>';
  } else {
    body = gkSections('asGroup', data.groups.map(g => [g.id, g.title, () => asGroupHtml(g, '')]).concat([['history', 'Changes', asHistoryHtml]]));
  }
  return head(title, sub) + find + counts + body;
}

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
  const r = await api(`${AS_URL}/${encodeURIComponent(s.key)}`, {method: 'PUT', body: JSON.stringify({value: typed.value})});
  gkForget('as:');
  notify(r.message || 'Saved.');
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
  click: {'as-reset': asReset, 'as-clear': () => { state.gk.ui.asQuery = ''; }},
  change: {},
  submit: {'as-save': asSave, 'as-request': asRequest, 'as-find': form => { state.gk.ui.asQuery = String(form.elements.q.value || '').trim(); }},
});

if (typeof module !== 'undefined') module.exports = {asMatches, asTyped};
