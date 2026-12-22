'use strict';
/* Money -> Attachments: see and attach documents on posted money entries (bills, payments, transfers, journals,
   expenses). The server lists the entries (newest first, with who and when), so nobody types a record number. Attaching drafts a change
   request. Loaded after gapkit.js. */

async function atCompanies() { return (await api('/api/books/home')).companies; }

function atView() {
  const title = 'Attachments';
  const sub = 'Keep the bill, receipt or proof with each money entry.';
  const companies = gkGet('at:companies', atCompanies);
  if (!Array.isArray(companies)) return head(title, sub) + gkWait(companies);
  if (!companies.length) return head(title, sub) + '<section class="panel section-gap"><div class="panel-body">' + empty('₹', 'Set up your company first', 'Then this screen fills in.', {label: 'Open Accounting & setup', view: 'ledger'}) + '</div></section>';
  const ui = state.gk.ui;
  if (!companies.some(c => c.entity_id === ui.atEntity)) ui.atEntity = companies[0].entity_id;
  const found = gkGet(`at:entries:${ui.atEntity}`, () => api(`/api/books/attachments/entries?entity_id=${Number(ui.atEntity)}`));
  const picker = `<div class="g-form">${gkSelect('Company', 'entity', companies.map(c => [c.entity_id, c.name]), ui.atEntity, 'data-gk-change="company"')}` +
    `<label class="g-field"><span>Find an entry</span><input type="search" class="form-input" name="at_search" value="${esc(ui.atSearch || '')}" placeholder="Name, reference, amount or #" autocomplete="off" data-at-search></label></div>` +
    `<div class="row-actions section-gap"><button type="button" class="sense-filter-pill${ui.atMissingOnly ? ' active' : ''}" data-gk-click="toggle-missing" aria-pressed="${Boolean(ui.atMissingOnly)}">Missing proof only</button></div>`;
  return head(title, sub) + atDetail() + gkPanel('Money entries', 'Newest first.', picker + `<div data-at-list>${atListHtml(found)}</div>`);
}

function atListHtml(found) {
  if (!found || found.gkError) return gkWait(found);
  const ui = state.gk.ui, pick = ui.atPick;
  const q = String(ui.atSearch || '').trim().toLowerCase(), digits = q.replace(/[₹,\s]/g, '');
  const rows = found.entries.filter(e => (!ui.atMissingOnly || !e.files) && (!q ||
    `${e.label} #${e.id} journal ${e.journal} ${e.who} ${e.reference}`.toLowerCase().includes(q) ||
    (/^\d+(\.\d{0,2})?$/.test(digits) && (e.amount_paise / 100).toFixed(2).startsWith(digits))));
  return `<p class="ml-summary" aria-live="polite">${rows.length} ${rows.length === 1 ? 'entry' : 'entries'}</p>` + gkStackTable(['Date', 'Entry', 'Paid to or from', 'Proof', 'Amount', 'Action'], rows.map(e => {
    const selected = Boolean(pick && pick.kind === e.kind && pick.id === e.id);
    return [esc(e.date ? dayText(e.date) : '—'), `<div>${esc(e.label)} #${Number(e.id)}${e.reference ? `<div class="muted">${esc(e.reference)}</div>` : ''}</div>`, esc(e.who || '—'),
      e.files ? pill(`${Number(e.files)} file${e.files === 1 ? '' : 's'}`, 'good') : pill('Missing', 'warn'), `<span class="num">${esc(gkRs(e.amount_paise))}</span>`,
      gkButton('open', selected ? 'Viewing' : e.files ? 'View or add' : 'Add proof', `data-kind="${esc(e.kind)}" data-id="${Number(e.id)}" aria-pressed="${selected}"`, selected)];
  }), !found.entries.length ? 'No money entries have been posted for this company yet.' : ui.atMissingOnly && !q ? 'All listed money entries have proof attached.' : 'No entries match your search.') +
    (found.truncated ? `<p class="muted">The newest ${found.entries.length} entries are shown.</p>` : '');
}

function atDetail() {
  const pick = state.gk.ui.atPick;
  if (!pick) return '';
  const found = gkGet(`at:list:${pick.kind}:${pick.id}`, () => api(`/api/books/attachments?target_kind=${encodeURIComponent(pick.kind)}&target_id=${Number(pick.id)}`));
  const docs = gkGet('at:docs', () => api('/api/documents'));
  let body = gkWait(found);
  if (found && found.attachments) {
    body = gkTable(['Document', 'Note', 'Same file elsewhere'], found.attachments.map(a => [
      `<a class="cx-link" href="/api/documents/${Number(a.document_id)}/file" target="_blank" rel="noopener">${esc(a.document_name || 'Document #' + a.document_id)}</a>`,
      esc(a.note), a.duplicate_elsewhere ? pill('Yes, check it', 'warn') : 'No']), 'Nothing attached yet.');
  }
  let form = gkWait(docs);
  if (Array.isArray(docs)) {
    form = docs.length
      ? gkForm('attach', gkSelect('Document', 'document_id', docs.map(d => [d.id, d.name]), docs[0].id) +
        gkInput('Note (optional)', 'note', 'maxlength="250"'), 'Attach for approval')
      : '<p class="muted">No documents yet. Add a file in Documents or Files to sort first.</p>';
  }
  return `<section class="panel money-inline-panel section-gap" data-at-detail><div class="panel-head"><div class="panel-title">Attachments for ${esc(pick.kind.replaceAll('_', ' '))} #${Number(pick.id)}</div>${gkButton('close', 'Close')}</div><div class="panel-body">${body}<div class="money-form-divider">${form}</div></div></section>`;
}

async function atAttach(form) {
  const v = gkValues(form);
  const pick = state.gk.ui.atPick;
  const r = await gkDraft('/api/books/attachments', {entity_id: state.gk.ui.atEntity, target_kind: pick.kind, target_id: pick.id,
    document_id: Number(v.document_id), note: v.note || '', request_key: gkKey()}, 'Attachment drafted');
  if (r.duplicate_warning) {
    const where = (r.existing_targets || []).map(t => `${String(t.target_kind).replaceAll('_', ' ')} #${t.target_id}`).join(', ');
    notify(`This file is already attached to ${where || 'another entry'}. Check it is not a duplicate before approving.`, true);
  }
}

gkScreen('moneyfiles', {
  title: 'Attachments', roles: ['admin', 'accounts'], view: atView,
  change: {company: el => { state.gk.ui.atEntity = Number(el.value); state.gk.ui.atPick = null; }},
  click: {open: el => { state.gk.ui.atPick = {kind: el.dataset.kind, id: Number(el.dataset.id)}; setTimeout(() => document.querySelector('[data-at-detail]')?.scrollIntoView({block: 'start'}), 0); }, close: () => { state.gk.ui.atPick = null; }, 'toggle-missing': () => { state.gk.ui.atMissingOnly = !state.gk.ui.atMissingOnly; }},
  submit: {attach: atAttach},
});

// Only the list is drawn again while typing, so the search box keeps its focus.
document.addEventListener('input', e => {
  if (!e.target.matches?.('[data-at-search]')) return;
  state.gk.ui.atSearch = e.target.value;
  const box = document.querySelector('[data-at-list]');
  if (box) box.innerHTML = atListHtml(gkGet(`at:entries:${state.gk.ui.atEntity}`, () => api(`/api/books/attachments/entries?entity_id=${Number(state.gk.ui.atEntity)}`)));
});
