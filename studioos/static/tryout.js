'use strict';
/* Settings -> Try before proposing (Admin): check a saved view's history, try a view, report, workflow or record
   type change without saving anything, and see or suggest record layouts. Only "Draft for approval" creates a change
   request. The definitions are the same ones the chat builds; this is for checking them. Loaded after gapkit.js. */

const TO_KEY = /^[A-Za-z0-9_.-]{1,80}$/;

function toJson(text, what) {
  let value;
  try { value = JSON.parse(text); } catch (_) { throw new Error(`The ${what} is not valid JSON. Check brackets and quotes.`); }
  if (value === null || typeof value !== 'object') throw new Error(`The ${what} should be a JSON object or list.`);
  return value;
}

const toArea = (label, name, rows = 6) => `<label class="g-field"><span>${esc(label)}</span><textarea class="form-input" name="${name}" rows="${rows}" required></textarea></label>`;
/* What came back, in words first. The full answer is one press away for whoever writes the definitions. */
function toSummary(r) {
  if (!r || typeof r !== 'object') return '';
  const problems = [...(r.errors || []), ...(r.blockers || [])].map(x => typeof x === 'string' ? x : x.message || JSON.stringify(x));
  if (problems.length) return `<p class="notice warn">${esc(problems.length === 1 ? 'One thing to fix: ' : `${problems.length} things to fix: `)}${esc(problems.join('; '))}</p>`;
  const rows = Array.isArray(r.rows) ? r.rows : Array.isArray(r.shown?.rows) ? r.shown.rows : null;
  const notes = (r.warnings || []).map(x => `<p class="muted">${esc(String(x))}</p>`).join('');
  return `<p class="notice good">${esc(rows ? `It works. It shows ${rows.length} ${rows.length === 1 ? 'row' : 'rows'}.` : r.summary || 'No problems found.')}</p>${notes}`;
}
const toShow = key => state.gk.ui[key] === undefined ? '' : toSummary(state.gk.ui[key]) + `<details class="tech-details"><summary>The full answer</summary><pre class="gk-result">${esc(JSON.stringify(state.gk.ui[key], null, 2))}</pre></details>`;
const toCode = (words, html) => `<details class="section-gap"><summary>${esc(words)}</summary>${html}</details>`;

function toViews() {
  const ui = state.gk.ui;
  const views = gkGet('to:views', () => api('/api/viewspecs'));
  const primitives = gkGet('to:primitives', () => api('/api/viewspecs/primitives'));
  let history = gkWait(views);
  if (Array.isArray(views)) {
    if (!views.some(v => v.key === ui.toView)) ui.toView = views[0]?.key || null;
    history = views.length ? `<div class="g-form">${gkSelect('Saved view', 'view', views.map(v => [v.key, v.name || v.key]), ui.toView, 'data-gk-change="view"')}</div>` : '<p class="muted">No saved view yet.</p>';
    if (ui.toView) {
      const detail = gkGet(`to:view:${ui.toView}`, () => api(`/api/viewspecs/${encodeURIComponent(ui.toView)}`));
      history += detail && detail.versions
        ? gkTable(['Version', 'By', 'When', ''], detail.versions.map(v => [Number(v.version), esc(v.created_by), esc(v.created_at),
          gkButton('version', 'Open', `data-version="${Number(v.version)}"`)]), 'No version.') + toShow('toVersion')
        : gkWait(detail);
    }
  }
  const allowed = primitives && primitives.primitives
    ? `<p class="muted">You can build: ${esc(primitives.primitives.join(', '))}. Field kinds: ${esc(primitives.field_kinds.join(', '))}. Colours: ${esc(primitives.colour_tokens.join(', '))}.</p>`
    : gkWait(primitives);
  const check = gkForm('validate', toArea('View definition', 'spec'), 'Check this view') + toShow('toValid') +
    (ui.toValid && ui.toValid.valid ? gkButton('proposeView', 'Draft this new view for approval', '', true) : '');
  const roles = [['', 'Me'], ['manager', 'Manager'], ['architect', 'Architect'], ['site_engineer', 'Site engineer'], ['accounts', 'Accounts'], ['viewer', 'Viewer']];
  const tryIt = Array.isArray(views) && views.length ? gkForm('tryView', gkSelect('Saved view', 'key', views.map(v => [v.key, v.name || v.key]), ui.toView) +
    gkSelect('See it as', 'as_role', roles, ui.toRole || ''), 'Try it') + toShow('toTried') : '<p class="muted">No saved view yet. Make one under Projects, Records and workflows, Views & Dashboards.</p>';
  return gkPanel('Try a view', 'See whether a view works, and what another role would see in it. Nothing is saved.', tryIt) +
    gkPanel('View history', 'Older versions of saved views.', history) + gkPanel('For someone who writes definitions', 'Nothing is saved while checking.', toCode('Paste a view definition', allowed + check));
}

function toOthers() {
  const ui = state.gk.ui;
  const types = gkGet('to:types', () => api('/api/universal/types'));
  const list = Array.isArray(types) ? types : (types && types.types) || [];
  let layout = gkWait(types);
  if (types && !types.gkError) {
    if (!list.some(t => t.key === ui.toType)) ui.toType = list[0]?.key || null;
    if (!ui.toType) layout = '<p class="muted">No record type yet.</p>';
    else {
      const current = gkGet(`to:layout:${ui.toType}`, () => api(`/api/views/layout/${encodeURIComponent(ui.toType)}`));
      layout = `<div class="g-form">${gkSelect('Record type', 'type', list.map(t => [t.key, t.label || t.name || t.key]), ui.toType, 'data-gk-change="type"')}</div>` +
        (current && !current.gkError ? `<div class="w-sub">Current layout</div><pre class="gk-result">${esc(JSON.stringify(current.layout, null, 2))}</pre>` : gkWait(current)) +
        gkButton('suggest', 'Suggest a layout') + toShow('toSuggested');
    }
  }
  return layout;
}

function toLayouts() { return gkPanel('Record layouts', 'A suggestion changes nothing until it is proposed and approved.', toOthers()); }
function toReportPick() {
  const list = gkGet('to:reports', () => api('/api/graph/reports')), rows = Array.isArray(list) ? list : list?.reports;
  if (!Array.isArray(rows)) return gkWait(list);
  return rows.length ? gkForm('tryReport', gkSelect('Saved report', 'key', rows.map(r => [r.key, r.title || r.name || r.key]), rows[0].key), 'Run it') + toShow('toRan') : '<p class="muted">No saved report yet.</p>';
}
const toReportPanel = () => gkPanel('Try a report', 'Runs on the records you may see. Nothing is saved.', toReportPick() + toCode('Paste a report definition', gkForm('report', toArea('Report definition', 'definition'), 'Preview report') + toShow('toReport')));
const toChangePanel = () => gkPanel('Try a record type change', 'See what would change before proposing it.', '<p>Choose the change from lists in Edit a record type. It shows everything it touches before you ask for it.</p><button type="button" class="btn btn-primary" data-view="restructure">Edit a record type</button>' + toCode('Paste a change definition', gkForm('restructure', toArea('Change', 'change'), 'Preview change') + toShow('toRestructure')));
const toWorkflowPanel = () => {
  const flows = gkGet('to:flows', () => api('/api/work/workflows'));
  let pick = gkWait(flows);
  if (Array.isArray(flows)) {
    const flow = flows.find(f => f.key === state.gk.ui.toFlow) || flows[0];
    const steps = flow ? (flow.definition?.steps || flow.definition?.statuses || []).map(s => typeof s === 'string' ? [s, s.replaceAll('_', ' ')] : [s.key || s.name, s.title || s.label || s.name || s.key]) : [];
    const which = flow ? gkSelect('Workflow', 'key', flows.map(f => [f.key, f.name || f.key]), flow.key, 'data-gk-change="flow"') : '';
    pick = !flow ? '<p class="muted">No workflow is in use yet.</p>' : gkForm('available', which + (steps.length ? gkSelect('A task is now at', 'status', steps, steps[0][0]) : gkInput('A task is now at', 'status', 'required maxlength="60"')), 'Show what can happen next') + toNextWords() +
      gkForm('history', which + gkInput('Task number', 'target', 'required inputmode="numeric"'), 'Show its history') + toShow('toHistory');
  }
  return gkPanel('Try a workflow', 'See which step can follow which. Nothing is saved.', pick) +
    gkPanel('For someone who writes definitions', '', toCode('Walk sample steps through a definition', gkForm('dryrun', toArea('Workflow definition', 'definition') + toArea('Sample steps', 'path', 3), 'Walk the steps') + toShow('toDry')));
};
function toNextWords() {
  const next = state.gk.ui.toNext;
  if (!next) return '';
  const steps = (next.transitions || []).map(t => t.title || t.label || t.name || t.key || t.to);
  return `<p>${steps.length ? 'You could move it on with: <strong>' + steps.map(s => esc(String(s).replaceAll('_', ' '))).join(', ') + '</strong>.' : 'Nothing can follow this step for your role.'}</p>`;
}

const toView_ = () => head('Try before proposing', 'Check definitions without changing anything.') + gkSections('toSection', [
  ['views', 'Views', toViews], ['layouts', 'Layouts', toLayouts], ['reports', 'Reports', toReportPanel],
  ['changes', 'Type changes', toChangePanel], ['workflows', 'Workflows', toWorkflowPanel]]);
const toPost = (url, body) => api(url, {method: 'POST', body: JSON.stringify(body)});

gkScreen('tryout', {
  title: 'Try before proposing', roles: ['admin'], view: toView_,
  change: {
    view: el => { state.gk.ui.toView = el.value; state.gk.ui.toVersion = undefined; },
    flow: el => { state.gk.ui.toFlow = el.value; state.gk.ui.toNext = undefined; },
    type: el => { state.gk.ui.toType = el.value; state.gk.ui.toSuggested = undefined; },
  },
  click: {
    version: async el => { state.gk.ui.toVersion = await api(`/api/viewspecs/${encodeURIComponent(state.gk.ui.toView)}/versions/${Number(el.dataset.version)}`); },
    suggest: async () => { state.gk.ui.toSuggested = await toPost(`/api/views/layout/${encodeURIComponent(state.gk.ui.toType)}/suggest`, {}); },
    proposeView: async () => { await gkDraft('/api/viewspecs/propose', {kind: 'view_create', data: {spec: state.gk.ui.toSpec, scope: 'user'}}, 'View drafted'); },
  },
  submit: {
    tryView: async form => {
      const v = gkValues(form), saved = await api(`/api/viewspecs/${encodeURIComponent(v.key)}`);
      Object.assign(state.gk.ui, {toView: v.key, toRole: v.as_role});
      state.gk.ui.toTried = await toPost('/api/viewspecs/preview', {spec: saved.spec, as_role: v.as_role || null});
    },
    tryReport: async form => { state.gk.ui.toRan = await api(`/api/graph/reports/${encodeURIComponent(gkValues(form).key)}/run`); },
    validate: async form => { state.gk.ui.toSpec = toJson(gkValues(form).spec, 'view definition'); state.gk.ui.toValid = await toPost('/api/viewspecs/validate', {spec: state.gk.ui.toSpec}); },
    report: async form => { state.gk.ui.toReport = await toPost('/api/graph/reports/preview', {definition: toJson(gkValues(form).definition, 'report definition')}); },
    restructure: async form => { state.gk.ui.toRestructure = await toPost('/api/restructure/preview', {change: toJson(gkValues(form).change, 'change')}); },
    dryrun: async form => { const v = gkValues(form); state.gk.ui.toDry = await toPost('/api/work/workflows/dry-run', {definition: toJson(v.definition, 'workflow definition'), path: toJson(v.path, 'sample steps')}); },
    available: async form => {
      const v = gkValues(form);
      if (!TO_KEY.test(v.key)) throw new Error('That workflow key has characters it cannot have.');
      state.gk.ui.toNext = await api(`/api/work/workflows/${encodeURIComponent(v.key)}/available?status=${encodeURIComponent(v.status)}`);
    },
    history: async form => {
      const v = gkValues(form);
      state.gk.ui.toHistory = await api(`/api/work/transitions?workflow_key=${encodeURIComponent(v.key)}&target_id=${Number(v.target)}`);
    },
  },
});
