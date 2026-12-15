'use strict';
/* StudioOS Home, by role (App Flows map): the widgets this person's role gets, each a figure or a short list that opens its screen.
   Read-only. Money widgets exist only for roles that may see money. No inline styles (strict CSP). Loaded after app.js. */

Object.assign(state, {home: {data: null}});

const HOME_TONE = {good: 'good', warn: 'warn', critical: 'critical'};
const homeRs = paiseText;

function homeDate(iso) {   // 2026-11-25 -> Wednesday, 25 November 2026
  const d = new Date(String(iso || '') + 'T00:00:00');
  return Number.isNaN(d.getTime()) ? String(iso || '') : d.toLocaleDateString('en-IN', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
}

async function homeLoad() {
  state.home.data = await api('/api/home');
  if (state.user && ['architect', 'site_engineer', 'accounts'].includes(state.user.role)) {
    try { state.myworkBrief = await api('/api/my-work/brief'); } catch (_) {}
  }
}

function homeWidget(w) {
  const open = w.screen ? ` <button type="button" class="cx-link" data-home="open" data-screen="${esc(w.screen)}">Open</button>` : '';
  if (w.kind === 'metric') {
    const value = w.key === 'cash_bank' ? homeRs(w.value) : esc(w.value);
    return `<section class="panel"><div class="panel-head"><div class="panel-title">${esc(w.title)}</div></div><div class="panel-body"><div class="v-tile"><div class="v-tile-value">${value}</div>` +
      `<div class="v-tile-label">${w.tone ? pill(w.tone === 'good' ? 'All clear' : w.tone === 'critical' ? 'Needs attention' : 'Waiting', HOME_TONE[w.tone] || '') : ''}</div></div>` +
      `${w.detail ? `<p class="muted">${esc(w.detail)}</p>` : ''}${open}</div></section>`;
  }
  // Client portal rows (they carry a tab) keep their "Open client portal" button; other project rows link to the project.
  const rows = w.rows.map(r => `<li>${r.status ? pill(r.status, r.tone) + ' ' : r.tone ? pill(r.tone === 'critical' ? 'Needs attention' : r.tone === 'warn' ? 'Waiting' : 'On track', HOME_TONE[r.tone] || '') + ' ' : ''}${r.project_id && !r.tab ? `<button type="button" class="cx-link" data-home-project="${Number(r.project_id)}">${esc(r.label)}</button>` : esc(r.label)}${r.amount_paise !== undefined ? ` <strong class="num">${esc(homeRs(r.amount_paise))}</strong>` : ''}${r.project_id && r.tab ? ` <button type="button" class="cx-link" data-home="portal" data-id="${Number(r.project_id)}" data-tab="${esc(r.tab)}">Open client portal</button>` : ''}</li>`).join('');
  return `<section class="panel"><div class="panel-head"><div class="panel-title">${esc(w.title)}</div></div><div class="panel-body">${rows ? `<ul>${rows}</ul>` : `<p class="muted">${esc(w.empty)}</p>`}` +
    `${w.more ? `<p class="muted">and ${Number(w.more)} more</p>` : ''}${open}</div></section>`;
}

function siteQuickActions() {
  if (state.user?.role !== 'site_engineer') return '';
  if (!(state.projects || []).length) return '<p class="notice">Ask your manager to assign you to a project before logging site work.</p>';
  return `<section class="site-quick-actions" aria-label="Site actions">
    <button type="button" class="btn btn-primary" data-action="site">Log site report</button>
    <button type="button" class="btn btn-secondary" data-action="siteexpense">Record expense</button>
    <button type="button" class="btn btn-secondary" data-home="photo">Take photo</button>
    <input type="file" id="homeCamera" accept="image/*" capture="environment" aria-label="Take photo" hidden>
  </section>`;
}

function senseHomeQuickStrip() {
  const role = state.user?.role;
  if (!roleIn('MONEY_READ_ROLES', role)) return '';
  const actions = [];
  if (roleIn('BOOKS_ROLES', role)) {
    actions.push('<button type="button" class="btn btn-accent btn-sm" data-sense-new="bill">+ Supplier bill</button>');
    actions.push('<button type="button" class="btn btn-secondary btn-sm" data-sense-new="vendor">+ New supplier</button>');
    actions.push('<button type="button" class="btn btn-secondary btn-sm" data-sense-new="due">Pay bills due</button>');
  }
  actions.push('<button type="button" class="btn btn-secondary btn-sm" data-home="open" data-screen="tickets">Review inbox</button>');
  if (roleIn('BOOKS_ROLES', role)) {
    actions.push('<button type="button" class="btn btn-secondary btn-sm" data-home="open" data-screen="books">Open Books</button>');
  }
  return `<section class="sense-home-strip" aria-label="Quick studio actions">` +
    `<div><div class="eyebrow">SENSE STUDIOS · STUDIO OS</div><strong>Quick actions</strong></div>` +
    `<div class="sense-home-actions">${actions.join('')}</div></section>`;
}

function homeView() {
  if (!state.home.data) {
    homeLoad().then(render).catch(err => { state.home.data = {widgets: [], role: '', date: ''}; notify(err.message, true); render(); });
    return head('Home', 'What needs you today.') + siteQuickActions() + senseHomeQuickStrip() + '<div class="loading">Loading…</div>';
  }
  const d = state.home.data;
  const widgets = d.widgets.filter(w => w.key !== 'site_report_today' || (state.projects || []).length > 0);
  const sub = d.role === 'viewer' ? `${esc(homeDate(d.date))} · Your project workspace.` : `${esc(homeDate(d.date))} · What needs you today.`;
  const homeBrief = ['architect', 'site_engineer', 'accounts'].includes(d.role) && state.myworkBrief
    ? mwBriefCard(state.myworkBrief, {compact: true}) : '';
  return head('Home', sub) +
    homeBrief +
    siteQuickActions() +
    senseHomeQuickStrip() +
    (d.owed_to_you_paise ? `<p class="muted">Owed to you <strong>${esc(homeRs(d.owed_to_you_paise))}</strong></p>` : '') +
    (widgets.length ? `<div class="home-grid">${widgets.map(homeWidget).join('')}</div>` : empty('⌂', "You're all caught up", 'Nothing is waiting for you.'));
}

const _homeRender = render;
render = function () {
  if (state.view !== 'home') { _homeRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  $('mainContent').innerHTML = homeView().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / HOME');
  $('breadcrumb').textContent = 'Home';
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === 'home'));
};

document.addEventListener('click', e => {
  if (e.target.closest('[data-view="home"]')) { state.home.data = null; return; }
  if (e.target.closest('[data-home="photo"]')) { $('homeCamera').click(); return; }
  const portal = e.target.closest('[data-home="portal"]');
  if (portal) { paFocus(Number(portal.dataset.id), portal.dataset.tab); return; }      // opens that project's page, at its Client portal
  const project = e.target.closest('[data-home-project]');
  if (project) { openProject(Number(project.dataset.homeProject)); return; }
  const b = e.target.closest('[data-home="open"]');
  if (b) switchView(b.dataset.screen);
});

document.addEventListener('change', async event => {
  const input = event.target;
  if (input.id !== 'homeCamera' || !input.files.length) return;
  const photo = input.files[0];
  const session = state.session;
  const btn = document.querySelector('[data-home="photo"]');
  const prevText = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Uploading photo…'; }
  try {
    const compressed = await ppShrink(photo);
    const filename = photo.name.replace(/\.[^.]+$/, '') + '.jpg';
    const base64 = await ppBase64(compressed);
    if (session !== state.session) return;
    const saved = await api('/api/intake/upload', {method: 'POST', body: JSON.stringify({filename, base64})});
    if (session !== state.session) return;
    state.ib.open = saved;
    state.ib.items = null;
    state.ib.table = null;
    switchView('inbox');
    notify('Photo added to your inbox.');
  } catch (error) { if (session === state.session) notify(error.message, true); }
  finally {
    input.value = '';
    if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.textContent = prevText; }
  }
});
