'use strict';
/* Settings -> Approval rules (Admin only): who may approve each kind of change. Saved at once by the server
   (PUT /api/tickets/policy), after a confirmation. Kinds the server keeps for the Admin are shown as fixed.
   Loaded after gapkit.js. */

const AR_ROLES = [['manager', 'Manager'], ['accounts', 'Accounts'], ['architect', 'Architect'], ['site_engineer', 'Site engineer']];

/* The plain name, the group and the Admin-only rule for each kind of change all come from the server
   (GET /api/tickets/policy/kinds), the same rule it uses to refuse a save. Nothing is retyped here. */

/* The policy as it would be saved: what the server has, with the ticked boxes applied. */
function arDraft(policy) {
  const edits = state.gk.ui.arEdits || {};
  const out = {};
  for (const [type, roles] of Object.entries(policy)) {
    const set = new Set(roles);
    for (const [role, on] of Object.entries(edits[type] || {})) { if (on) set.add(role); else set.delete(role); }
    set.add('admin');
    out[type] = [...set].sort();
  }
  return out;
}

const arMatches = (kind, words) => !words || words.split(/\s+/).every(w => kind.label.toLowerCase().includes(w));

function arRow(kind, draft, policy, words) {
  const ticked = draft[kind.type] || ['admin'];
  const changed = ticked.join() !== [...(policy[kind.type] || [])].sort().join();
  const boxes = AR_ROLES.map(([role, label]) =>
    `<label class="ar-role"><input type="checkbox" data-gk-change="role" data-type="${esc(kind.type)}" data-role="${role}"${ticked.includes(role) ? ' checked' : ''}>` +
    `<span>${esc(label)}</span></label>`).join('');
  return `<li class="ar-row${changed ? ' is-changed' : ''}" data-ar-name="${esc(kind.label.toLowerCase())}"${arMatches(kind, words) ? '' : ' hidden'}>` +
    `<span class="ar-name" id="ar-${esc(kind.type)}">${esc(kind.label)}${changed ? ' <span class="ar-unsaved">Not saved</span>' : ''}</span>` +
    `<span class="ar-roles" role="group" aria-labelledby="ar-${esc(kind.type)}">${boxes}</span></li>`;
}

function arView() {
  const title = 'Approval rules';
  const sub = 'Who may approve each kind of change. The Admin may always approve.';
  const policy = gkGet('ar:policy', () => api('/api/tickets/policy'));
  const kinds = gkGet('ar:kinds', () => api('/api/tickets/policy/kinds'));
  if (!policy || policy.gkError) return head(title, sub) + gkWait(policy);
  if (!kinds || kinds.gkError) return head(title, sub) + gkWait(kinds);
  const draft = arDraft(policy);
  const words = (state.gk.ui.arFilter || '').trim().toLowerCase();
  const known = kinds.filter(k => policy[k.type]);
  const open = known.filter(k => !k.admin_only);
  const locked = known.filter(k => k.admin_only);
  const unsaved = open.filter(k => draft[k.type].join() !== [...policy[k.type]].sort().join()).length;
  const groups = [...new Set(open.map(k => k.group))];
  const shared = list => list.filter(k => draft[k.type].length > 1).length;
  const body = groups.map(g => {
    const list = open.filter(k => k.group === g).sort((a, b) => a.label.localeCompare(b.label));
    const hidden = list.every(k => !arMatches(k, words));
    return `<section class="ar-group" data-ar-group${hidden ? ' hidden' : ''}><h3 class="ar-group-title">${esc(g)}` +
      ` <span class="ar-group-count">${shared(list)} of ${list.length} handed to other roles</span></h3>` +
      `<ul class="ar-list">${list.map(k => arRow(k, draft, policy, words)).join('')}</ul></section>`;
  }).join('');
  return head(title, sub) +
    gkPanel('Changes other roles can approve', 'Tick a role to let it approve that kind of change.',
      `<div class="ar-tools"><input type="search" id="arFilter" class="form-input ar-filter" placeholder="Find a kind of change, for example leave" aria-label="Find a kind of change" value="${esc(state.gk.ui.arFilter || '')}">` +
      `<span class="ar-summary">${shared(open)} of ${open.length} kinds are handed to other roles</span></div>` +
      `<p class="muted ar-none" data-ar-none${open.some(k => arMatches(k, words)) ? ' hidden' : ''}>Nothing matches. Try a shorter word.</p>` +
      body +
      `<div class="ar-save-bar${unsaved ? ' has-changes' : ''}"><span class="ar-save-count" role="status">${unsaved ? `${unsaved} unsaved ${unsaved === 1 ? 'change' : 'changes'}` : 'No unsaved changes'}</span>` +
      `${unsaved ? gkButton('discard', 'Discard') : ''}${gkButton('save', 'Save approval rules', unsaved ? '' : 'disabled', true)}</div>`) +
    gkPanel('Only the Admin', `${locked.length} kinds of change to the books and record structure cannot be handed to anyone else.`,
      `<details><summary>Show them</summary><ul class="ar-locked">${locked.map(k => `<li>${esc(k.label)}</li>`).join('')}</ul></details>`);
}

/* Typing in the filter hides rows in place, so the box keeps focus (no repaint on each key). */
document.addEventListener('input', e => {
  if (e.target.id !== 'arFilter' || state.view !== 'approvalrules') return;
  const words = e.target.value.trim().toLowerCase();
  state.gk.ui.arFilter = e.target.value;
  const match = name => !words || words.split(/\s+/).every(w => name.includes(w));
  document.querySelectorAll('.ar-row').forEach(r => { r.hidden = !match(r.dataset.arName); });
  document.querySelectorAll('[data-ar-group]').forEach(g => { g.hidden = !g.querySelector('.ar-row:not([hidden])'); });
  const none = document.querySelector('[data-ar-none]');
  if (none) none.hidden = !!document.querySelector('.ar-row:not([hidden])');
});

async function arSave() {
  const policy = state.gk.data['ar:policy']?.value;
  if (!policy) return;
  if (!await askConfirm('Save these approval rules? They apply at once and the change is kept in the audit history.', 'Save rules')) return;
  await api('/api/tickets/policy', {method: 'PUT', body: JSON.stringify({approvers: arDraft(policy)})});
  state.gk.ui.arEdits = {};
  gkForget('ar:');
  notify('Approval rules saved.');
}

gkScreen('approvalrules', {
  title: 'Approval rules', roles: ['admin'], view: arView,
  change: {role: el => { const edits = state.gk.ui.arEdits ||= {}; (edits[el.dataset.type] ||= {})[el.dataset.role] = el.checked; }},
  click: {save: arSave, discard: () => { state.gk.ui.arEdits = {}; }},
});
