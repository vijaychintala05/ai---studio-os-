'use strict';
/* StudioOS project page (App Flows map): one project's home with a title block, health and the sections its role may see: Tasks, Snags,
   Site, Money, Files, People. Opened from a project card. A thin strip at the top says which project you are looking at, with one tap to
   go back to all projects. Read-only; every change is still a ticket. No inline styles (strict CSP). Loaded after app.js and newwork.js. */

Object.assign(state, {pp: {id: null, data: null, chat: null, accounting: null, tab: 'overview'}});

const PP_HEALTH = {on_track: ['On track', 'good'], at_risk: ['At risk', 'warn'], delayed: ['Delayed', 'critical'], off_track: ['Off track', 'critical']};
// How much of a purchase order the supplier has billed so far, in words.
function ppPoBilling(po) {
  const billed = Number(po.billed_paise) || 0, total = Number(po.amount_paise) || 0;
  if (!billed) return 'Not billed yet';
  return billed >= total ? 'Fully billed' : 'Partly billed';
}
const PP_TITLES = {tasks: 'Tasks', snags: 'Snags', site: 'Site', money: 'Money & Accounting', files: 'Files', people: 'People'};
const ppRs = paiseText;
const ppContactRole = role => ({vendor:'Supplier', consultant:'Consultant', contractor:'Contractor', 'co-client':'Co-client', client:'Client'})[role] || role;

function ppSelect(id) {
  Object.assign(state.pp, {id, data: null, accounting: null, chat: null, load: null, asRole: null});
}

async function ppLoad(id, opening = false) {
  if (state.view !== 'project' || state.pp.id !== id) return false;
  const session = state.session;
  const load = {id, session};
  state.pp.load = load;
  const current = () => state.pp.load === load && state.pp.id === id &&
    state.view === 'project' && state.session === session;
  try {
    // The three parts are asked for together, so the page waits for the slowest one and not for all three in turn.
    const role = state.pp.asRole || state.user?.role;
    const page = state.pp.asRole ? api(`/api/projects/${Number(id)}/page?as_role=${encodeURIComponent(state.pp.asRole)}`)
      : api(`/api/projects/${Number(id)}/page`);
    const optional = (allowed, path) => allowed ? api(path).catch(() => null) : Promise.resolve(null);
    const accounting = optional(roleIn('MONEY_READ_ROLES', role), `/api/books/projects/${Number(id)}/accounting`);
    const chat = optional(roleIn('WORK_ROLES', role), `/api/projects/${Number(id)}/chat`);   // not every role has the chat
    const data = await page;
    if (!current()) return false;
    state.pp.data = data;
    state.pp.accounting = null;
    const books = await accounting;
    if (!current()) return false;
    state.pp.accounting = books;
    const talk = await chat;
    if (!current()) return false;
    state.pp.chat = talk;
    if (opening) render();
    return true;
  } catch (err) {
    if (!current()) return false;
    if (!opening) throw err;
    notify(err.message, true);
    ppSelect(null);
    state.view = 'projects';
    render();
    return false;
  } finally {
    if (state.pp.load === load) state.pp.load = null;
  }
}

// a snag's severity as people say it: "High", not "high"
function ppSeverity(value) {
  const v = String(value || '').trim();
  return v ? v.charAt(0).toUpperCase() + v.slice(1).toLowerCase() : '—';
}

function ppSeverityTone(value) {
  const v = String(value || '').trim().toLowerCase();
  return 'tp-tone-' + (['critical', 'high', 'medium', 'low'].includes(v) ? v : 'medium');
}

// A site diary date: the day large, the month and year beside it.
function ppDiaryDate(iso) {
  const [day, ...rest] = dayText(iso).split(' ');
  return `<time datetime="${esc(String(iso).slice(0, 10))}"><b>${esc(day)}</b><span>${esc(rest.join(' '))}</span></time>`;
}

// Spent, then ordered, against the approved budget. Drawn as an SVG so no inline style is needed (strict CSP).
function ppBudgetBar(money) {
  const budget = Number(money.approved_budget_paise ?? money.budget_paise) || 0;
  const spent = Math.max(0, Number(money.cost_to_date_paise) || 0), ordered = Math.max(0, Number(money.committed_paise) || 0);
  if (money.budget_undecided || !budget) return '';
  const full = Math.max(budget, spent + ordered), left = budget - spent - ordered, x = n => (100 * n / full).toFixed(2);
  const words = left >= 0 ? `${ppRs(left)} left to spend` : `${ppRs(-left)} over the budget`;
  return `<div class="pp-budget"><p class="pp-budget-left${left < 0 ? ' over' : ''}">${esc(words)}</p>` +
    `<svg class="pp-budget-bar" viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label="Spent ${esc(ppRs(spent))}, ordered ${esc(ppRs(ordered))}, budget ${esc(ppRs(budget))}">` +
    `<rect class="b-spent" x="0" width="${x(spent)}" height="10"/><rect class="b-ordered" x="${x(spent)}" width="${x(ordered)}" height="10"/>${left < 0 ? `<rect class="b-limit" x="${x(budget)}" width="0.6" height="10"/>` : ''}</svg>` +
    `<p class="pp-key"><span class="k-spent">Spent</span><span class="k-ordered">Ordered</span><span class="k-left">Left</span></p></div>`;
}

function ppSection(key, d) {
  if (key === 'tasks') {
    const canDelete = roleIn('PROJECT_MANAGE_ROLES');
    const canAct = roleIn('WORK_ROLES');
    const list = d.all_items || d.items || [];
    const summary = `<p class="muted pp-task-sum">${Number(d.open)} open, ${Number(d.overdue)} overdue, ${Number(d.done)} done</p>`;
    if (typeof tpRenderTaskViews === 'function') {
      return summary + tpRenderTaskViews(list, {context: 'project', projectId: state.pp.id, canAct, canDelete});
    }
    const rows = d.items.map(t => `<tr><td>${esc(t.title)}</td><td data-person="${esc(t.assignee || '')}">${esc(t.assignee || '—')}</td><td>${esc(t.due ? dayText(t.due) : '—')}</td><td>${t.overdue ? pill('Overdue', 'critical') : pill(statusWords(t.status), 'gray')}</td></tr>`).join('');
    return summary +
      (rows ? `<div class="w-table-wrap"><table class="w-table"><thead><tr><th>Task</th><th>Who</th><th>Due</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>` : empty('☑', 'No tasks yet', 'Tasks added to this project appear here.'));
  }
  if (key === 'snags') {
    const canPhoto = roleIn('WORK_ROLES');
    const rows = d.items.map(x => `<li class="pp-snag" tabindex="-1" data-record-type="snag" data-record-id="${Number(x.id)}"><div class="pp-snag-main"><strong>${esc(x.title)}</strong>` +
      `<div class="pp-chips">${x.severity ? `<span class="tk ${ppSeverityTone(x.severity)}">${esc(ppSeverity(x.severity))}</span>` : ''}${x.due && String(x.due) < localTodayIso() ? pill(dayText(x.due), 'critical') + ' <span class="pl-late">Overdue</span>' : `<span class="muted">${x.due ? 'Due ' + esc(dayText(x.due)) : 'No due date'}</span>`}</div></div>` +
      `<div class="pp-photos">${(x.photos || []).map(ph => `<a href="${esc(ph.url)}" target="_blank" rel="noopener"><img class="pp-photo" src="${esc(ph.url)}" alt="${esc(ph.slot || 'Photo')} photo of ${esc(x.title)}" width="64" height="64" loading="lazy"></a>`).join('')}</div>` +
      `${canPhoto ? `<div class="pp-photo-add"><button type="button" class="btn btn-secondary btn-sm" data-pp="photo" data-id="${Number(x.id)}" data-slot="before">Photo before</button> <button type="button" class="btn btn-secondary btn-sm" data-pp="photo" data-id="${Number(x.id)}" data-slot="after">Photo after</button></div>` : ''}</li>`).join('');
    const shownNote = Number(d.shown || d.items.length) < Number(d.open) ? `, showing the ${Number(d.shown || d.items.length)} due soonest` : '';
    return (rows ? `<p class="muted">${Number(d.open)} open${shownNote}</p><ul class="pp-snags">${rows}</ul><input type="file" id="ppPhotoInput" class="newtype-file-input" accept="image/jpeg,image/png" capture="environment" aria-label="Choose a photo" hidden>` : empty('◇', 'No open snags', 'Defects raised on this project appear here until they are closed.')) + (canPhoto && !state.pp.asRole ? '<div class="row-actions section-gap"><button type="button" class="btn btn-secondary" data-pp="add-snag">Report a snag</button></div>' : '');
  }
  if (key === 'site') {
    const more = Number(d.total) > d.items.length ? `<p class="muted">Showing the latest ${d.items.length} of ${Number(d.total)} reports.</p>` : '';
    return d.items.length ? `<ol class="pp-diary">${d.items.map(r => `<li>${ppDiaryDate(r.date)}<p>${esc(r.note)}</p></li>`).join('')}</ol>${more}` : empty('▧', 'No site reports yet', 'Site reports for this project appear here.');
  }
  if (key === 'money') {
    const canDerive = roleIn('PROJECT_MANAGE_ROLES');
    const undecided = Boolean(d.budget_undecided);
    const contractLabel = d.contract_value_paise != null ? ppRs(d.contract_value_paise) : 'Not decided';
    const budgetLabel = !undecided ? ppRs(d.approved_budget_paise ?? d.budget_paise) : 'Not decided';
    const overBudget = d.utilisation_pct != null && Number(d.utilisation_pct) > 100;
    const utilLabel = d.utilisation_pct != null ? `${Number(d.utilisation_pct)}%` : 'No budget yet';
    const profitLabel = d.expected_profit_paise != null ? ppRs(d.expected_profit_paise) : 'Not available';
    const reminder = undecided
      ? `<div class="pp-reminder-banner"><strong>No spending budget yet.</strong> Expenses and purchase orders are still recorded. They count against the budget once you set it from an approved client invoice.</div>`
      : '';
    const deriveBtn = canDerive
      ? `<div class="row-actions section-gap"><button type="button" class="btn btn-primary btn-sm" data-pp-derive-budget="${Number(state.pp.id)}">${undecided ? 'Set the budget' : 'Change the budget'}</button></div>`
      : '';
    const revs = (d.budget_revisions || []).length
      ? `<div class="section-gap"><div class="w-sub">Approved spending budget revision history</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>Invoice</th><th>Previous</th><th>Approved spending budget</th><th>Reason</th><th>Approved by</th></tr></thead><tbody>${d.budget_revisions.map(r => `<tr><td><strong>${esc(r.invoice_number)}</strong></td><td>${r.previous_budget_paise != null ? esc(ppRs(r.previous_budget_paise)) : 'Not decided'}</td><td><strong>${esc(ppRs(r.new_budget_paise))}</strong></td><td>${esc(r.reason || '—')}</td><td>${esc(r.approved_by || '—')}</td></tr>`).join('')}</tbody></table></div></div>`
      : '';
    const companyNotice = d.company_ready === false ? (d.books_ready === false ? `<div class="pp-reminder-banner"><strong>Books has no company yet.</strong> Site expenses can’t be sent until the company is set up in Books.${state.user?.role === 'admin' ? ' <div class="row-actions section-gap"><button type="button" class="btn btn-primary btn-sm" data-pp-books-setup="1">Set up the company in Books</button></div>' : ' Ask the owner to set it up.'}</div>` : `<div class="pp-reminder-banner"><strong>No company is chosen for this project.</strong> Choose one on the project before recording money.</div>`) : '';
    const base = companyNotice + reminder + `<section class="pp-ledger"><h3>Budget</h3>${ppBudgetBar(d)}<div class="pp-fin-grid">` +
      `<div class="pp-fin-tile"><small>Client contract value${({estimated: ' (estimate)', finalised: ' (final)'})[d.contract_status] || ''}</small><strong>${esc(contractLabel)}</strong></div>` +
      `<div class="pp-fin-tile"><small>Approved spending budget</small><strong>${esc(budgetLabel)}</strong></div>` +
      `<div class="pp-fin-tile"><small>Actual costs incurred</small><strong>${esc(ppRs(d.cost_to_date_paise))}</strong><small>Books ${esc(ppRs(d.posted_cost_paise || 0))} · staff time ${esc(ppRs(d.staff_time_cost_paise || 0))}</small></div>` +
      `<div class="pp-fin-tile"><small>Committed costs (POs)</small><strong>${esc(ppRs(d.committed_paise || 0))}</strong></div>` +
      `<div class="pp-fin-tile"><small>Budget used</small><strong${overBudget ? ' class="sense-neg"' : ''}>${esc(utilLabel)}</strong>${overBudget ? '<small>Over the approved budget.</small>' : ''}</div>` +
      `<div class="pp-fin-tile"><small>Contract less known costs</small><strong>${esc(profitLabel)}</strong><small>Recorded and committed costs only. Not a profit forecast.</small></div>` +
      `</div>` + deriveBtn + `</section>`;
    const acc = state.pp.accounting;
    if (!acc) return `<div class="pp-ledgers">${base}</div>` + revs;
    const netTone = (acc.pnl.net_profit_paise || 0) >= 0 ? 'sense-pos' : 'sense-neg';
    const kpis = `<section class="pp-ledger"><h3>Orders, bills and invoices</h3><div class="sense-kpi-grid">` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Ordered from suppliers (POs)</div><div class="sense-kpi-val">${esc(ppRs(acc.po_committed_paise))}</div><div class="sense-kpi-sub">Not yet billed ${esc(ppRs(acc.po_remaining_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Supplier bills</div><div class="sense-kpi-val">${esc(ppRs(acc.bills_total_paise))}</div><div class="sense-kpi-sub">Owed ${esc(ppRs(acc.bills_owed_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Invoiced to the client</div><div class="sense-kpi-val">${esc(ppRs(acc.invoiced_paise))}</div><div class="sense-kpi-sub">Collected ${esc(ppRs(acc.collected_paise))}${acc.tds_withheld_paise ? ` (received ${esc(ppRs(acc.received_paise))} + TDS ${esc(ppRs(acc.tds_withheld_paise))})` : ''}${acc.reduced_paise ? ` · credit notes and write-offs ${esc(ppRs(acc.reduced_paise))}` : ''}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Net profit in Books (invoiced less costs)</div><div class="sense-kpi-val ${netTone}">${esc(ppRs(acc.pnl.net_profit_paise))}</div><div class="sense-kpi-sub">Gross ${esc(ppRs(acc.pnl.gross_profit_paise))} · staff time ${esc(ppRs(acc.staff_time_paise || 0))}</div></div>` +
      `</div></section>`;
    // Projects and Cash (BOOKS_PROJECTS_GAPS): what came in, what went out, and what is still loose on this project.
    const c = acc.cash;
    const cashTone = c && c.cash_position_paise >= 0 ? 'sense-pos' : 'sense-neg';
    const cashTiles = c ? `<section class="pp-ledger"><h3>Cash on this project</h3><div class="sense-kpi-grid">` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Cash position (received less paid out)</div><div class="sense-kpi-val ${cashTone}">${esc(ppRs(c.cash_position_paise))}</div><div class="sense-kpi-sub">In ${esc(ppRs(c.cash_in_paise))} · out ${esc(ppRs(c.paid_out_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Owed by the client</div><div class="sense-kpi-val">${esc(ppRs(acc.receivable_paise))}</div><div class="sense-kpi-sub">Advance not yet used ${esc(ppRs(c.client_advances_unused_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Owed to suppliers</div><div class="sense-kpi-val">${esc(ppRs(c.owed_to_suppliers_paise))}</div><div class="sense-kpi-sub">Advanced, not yet billed ${esc(ppRs(c.supplier_advances_open_paise))}</div></div>` +
      `<div class="sense-kpi"><div class="sense-kpi-label">Petty cash spent</div><div class="sense-kpi-val">${esc(ppRs(c.petty_cash_spent_paise))}</div><div class="sense-kpi-sub">Staff claims unpaid: ${Number(c.staff_claims_unpaid)} (${esc(ppRs(c.staff_claims_unpaid_paise))})</div></div>` +
      `</div></section>` : '';
    const poRows = (acc.purchase_orders || []).map(po =>
      `<tr><td><span class="code-mono">${esc(po.po_number)}</span>${po.attachments?.length ? approvalFiles(po) : ''}</td><td>${esc(ppPoBilling(po))}</td><td class="num">${esc(ppRs(po.amount_paise))}</td><td class="num">${esc(ppRs(po.remaining_paise))}</td><td><a class="btn btn-secondary btn-sm" href="/api/books/purchase-orders/${Number(po.id)}/pdf" target="_blank" rel="noopener">PO PDF</a></td></tr>`
    ).join('');
    return `<div class="pp-ledgers">${base}<div>${kpis}${cashTiles}</div></div>` + revs +
      (poRows ? `<div class="w-sub">Purchase orders</div><div class="w-table-wrap"><table class="w-table"><thead><tr><th>PO</th><th>Billing</th><th>Ordered</th><th>Not yet billed</th><th></th></tr></thead><tbody>${poRows}</tbody></table></div>` : '');
  }
  if (key === 'files') {
    const total = Number(d.total ?? d.items.length);
    const allBtn = `<div class="row-actions section-gap">${total > d.items.length ? `<span class="muted">Showing the newest ${d.items.length} of ${total} files.</span> ` : ''}${state.user?.role === 'viewer' || d.as_role ? '' : `<button type="button" class="btn btn-primary btn-sm" data-project-file="${Number(state.pp?.id || 0)}">Add a photo or file</button> `}<button type="button" class="btn btn-secondary btn-sm" data-pp="all-files">See all in Documents</button></div>`;
    const names = new Set(d.items.map(f => f.name)), sent = (state.pp.sentFiles || []).filter(f => f.project === Number(state.pp.id) && !names.has(f.name));
    const waits = sent.length ? `<ul class="pp-files">${sent.map(f => `<li>${pill('Waits for approval', 'warn')} <span>${esc(f.name)}</span></li>`).join('')}</ul>` : '';
    return waits + (d.items.length ? `<ul class="pp-files">${d.items.map(f => `<li><span class="pp-file-type">${esc(String(f.type || 'file').toUpperCase().slice(0, 4))}</span><a class="cx-link" href="/api/documents/${Number(f.id)}/file" target="_blank" rel="noopener">${esc(f.name)}</a></li>`).join('')}</ul>${allBtn}` : empty('▥', 'No files yet', 'Add a photo, drawing or PDF here. Files put in this project’s own folder also appear, after the owner scans the folder in Documents.') + allBtn);
  }
  if (key === 'people') {
    const roleText = r => typeof tpRoleLabel === 'function' ? tpRoleLabel(r) : String(r || '').replaceAll('_', ' ');
    const load = new Map(d.open_tasks_by_person.map(x => [x.name, Number(x.open)]));
    const tasksText = n => `${n} open task${n === 1 ? '' : 's'}`;
    const person = (name, detail, extra) => `<li><span class="pp-face" aria-hidden="true">${esc(ppInitials(name))}</span><span class="pp-who"><strong>${esc(name)}</strong><span class="muted">${esc(detail)}</span></span>${extra}</li>`;
    const m = d.members.map(x => person(x.name, roleText(x.role) + (x.active === false ? ', no longer active' : ''), `<span class="muted">${load.get(x.name) ? tasksText(load.get(x.name)) : 'No open tasks'}</span>`)).join('');
    const known = new Set(d.members.map(x => x.name));
    const o = d.open_tasks_by_person.filter(x => !known.has(x.name)).map(x => person(x.name, 'Has tasks, not on the project team', `<span class="muted">${tasksText(Number(x.open))}</span>`)).join('');
    const lead = String(state.pp.data?.project?.manager || '').trim(), leadKnown = !lead || [...known, ...d.open_tasks_by_person.map(x => x.name)].some(n => n.toLowerCase() === lead.toLowerCase());
    const l = leadKnown ? '' : person(lead, 'Project manager, not added to the team yet', '<span class="muted">No open tasks</span>');
    const team = m || o || l ? `<h3>Team</h3><ul class="pp-people">${l}${m}${o}</ul>` : '';
    return (team || '<p class="muted">Nobody is on this project yet.</p>') + (isAdmin() ? `<div class="row-actions section-gap"><button type="button" class="btn btn-secondary" data-action="project-members" data-id="${Number(state.pp.id)}">Add or remove people</button></div>` : '<p class="muted">The owner adds people to a project.</p>') + ppContacts(d);
  }
  return '';
}

function ppInitials(name) {
  return String(name || '').trim().split(/\s+/).slice(0, 2).map(w => w.charAt(0).toUpperCase()).join('');
}

function ppContacts(data) {
  const options = data.contact_options;
  const edit = state.pp.contactEdit;
  const contacts = data.contacts || [];
  const mayOpen = roleIn('PORTAL_STAFF_ROLES', state.pp.data?.as_role || state.user?.role);
  const rows = contacts.map(contact => {
    const name = mayOpen
      ? `<button type="button" class="cx-link" data-bk="party" data-id="${Number(contact.party_id)}">${esc(contact.name)}</button>`
      : esc(contact.name);
    const remove = options ? ` <button type="button" class="btn btn-secondary btn-sm" data-pp="contact-remove" data-link="${Number(contact.id)}" aria-label="Remove ${esc(contact.name)}">Remove</button>` : '';
    return `<li>${name} ${pill(ppContactRole(contact.role), 'gray')}${remove}</li>`;
  }).join('');
  const removing = contacts.find(contact => contact.id === edit?.linkId);
  let form = '';
  if (options && edit) {
    const fields = removing
      ? `<p>Remove ${esc(removing.name)} as ${esc(ppContactRole(removing.role))}.</p><label class="g-field"><span>Reason</span><input class="form-input" name="reason" minlength="3" maxlength="400" required></label>`
      : `<div class="form-grid"><label class="g-field"><span>Contact</span><select name="party_id" class="form-input" required><option value="">Choose a contact</option>${options.map(p => `<option value="${Number(p.id)}">${esc(p.name)}</option>`).join('')}</select></label><label class="g-field"><span>Role</span><select name="role" class="form-input" required><option value="">Choose a contact first</option></select></label></div>`;
    form = `<form id="ppContactForm" class="section-gap">${fields}<div class="row-actions"><button type="submit" class="btn btn-primary">Send for approval</button><button type="button" class="btn btn-secondary" data-pp="contact-cancel">Cancel</button></div></form>`;
  }
  const add = options?.length ? '<button type="button" class="btn btn-secondary btn-sm" data-pp="contact-add" aria-label="Add project contact">Add</button>' : '';
  const link = p => mayOpen ? `<button type="button" class="cx-link" data-bk="party" data-id="${Number(p.id)}">${esc(p.name)}</button>` : esc(p.name);
  const client = data.client ? `<h3>Client</h3><ul class="pp-contacts"><li>${link(data.client)}</li></ul>` : '';
  const books = (data.books_suppliers || []).map(p => `<li>${link(p)} ${pill('In Books', 'gray')}</li>`).join('');
  return client + `<div class="pp-sub-head"><h3>Suppliers &amp; consultants</h3>${add}</div>` +
    (rows || books ? `<ul class="pp-contacts">${rows}${books}</ul>` : `<p class="muted">${data.books_hidden ? 'None are listed here for your role. Managers, architects and accounts see the suppliers from Books.' : 'No suppliers or consultants on this project yet.'}</p>`) + form;
}

// What is waiting on this project, worst first: late tasks, then tasks due soon, open snags and unfinished set-up.
function ppAttention(d) {
  const today = d.today, rows = [];
  const chip = item => typeof tpDueChip === 'function' ? tpDueChip(item) : `<span>${esc(plDue(item.due, today))}</span>`;
  const row = (title, item, meta, action) => `<li><div class="pp-attn-main"><strong>${esc(title)}</strong><div class="pp-chips">${chip(item)}<span>${esc(meta)}</span></div></div>${action}</li>`;
  const button = (label, attrs) => `<button type="button" class="btn btn-secondary btn-sm" ${attrs}>${esc(label)}</button>`;
  (d.data?.tasks?.items || []).filter(t => t.overdue || (plDays(t.due, today) ?? 99) <= 7).forEach(t =>
    rows.push(row(t.title, t, t.assignee || 'Unassigned', button('Open task', `data-action="open-task-detail" data-id="${Number(t.id)}"`))));
  (d.data?.snags?.items || []).forEach(x =>
    rows.push(row(x.title, {due: x.due}, x.severity ? `Snag, ${ppSeverity(x.severity).toLowerCase()} severity` : 'Snag', button('See snag', 'data-pp="tab" data-tab="site"'))));
  return rows.length ? `<ul class="pp-attn">${rows.join('')}</ul>` : '<p class="muted">Nothing is late or due this week.</p>';
}

// What is still missing from the project record. Kept apart from late work, so it never buries it.
function ppSetup(d) {
  const rows = [], canManage = roleIn('PROJECT_MANAGE_ROLES');
  const button = (label, attrs) => `<button type="button" class="btn btn-secondary btn-sm" ${attrs}>${esc(label)}</button>`;
  const row = (title, meta, action) => `<li><span class="pp-todo" aria-hidden="true"></span><strong>${esc(title)}</strong><span class="sr-only">${esc(meta)}</span>${action}</li>`;
  (d.project?.pending_setup || []).forEach(item => rows.push(row(item.label, 'Pending project setup', canManage
    ? (item.action === 'derive-budget' ? button('Set budget', `data-pp-derive-budget="${Number(d.project.id)}"`) : button('Update', 'data-pp="edit-details"')) : '')));
  return rows.length ? `<ul class="pp-setup">${rows.join('')}</ul>` : '';
}

// The programme: every stage of the job in order, named, with the one it is in marked and the days left to the target date.
function ppProgramme(p, stages, today) {
  const list = stages || [], at = list.indexOf(p.stage);
  if (at < 0) return '';
  const days = p.end_date ? Math.round((Date.parse(p.end_date) - Date.parse(today)) / 86400000) : null;
  const left = !Number.isFinite(days) || days === null ? '' : days < 0 ? `${-days} day${days === -1 ? '' : 's'} past the target date` : days === 0 ? 'Target date is today' : `${days} day${days === 1 ? '' : 's'} to the target date`;
  return `<div class="pp-programme"><ol aria-label="Project stages">${list.map((s, i) =>
    `<li class="${i < at ? 'done' : i === at ? 'here' : 'next'}"${i === at ? ' aria-current="step"' : ''}><span>${esc(s)}</span></li>`).join('')}</ol>` +
    `<p><span class="pp-stage-count">Stage ${at + 1} of ${list.length}</span>${left ? `<span class="${days < 0 ? 'pl-late' : ''}">${esc(left)}</span>` : ''}</p></div>`;
}

function ppOverviewPanel(d, blocker) {
  const money = d.data?.money, acc = state.pp.accounting, report = [...(d.data?.site?.items || [])].sort((a, b) => String(b.date).localeCompare(String(a.date)))[0];
  const panel = (title, body, extra = '', gap = false) => `<section class="panel${gap ? ' section-gap' : ''}"><div class="panel-head"><div class="panel-title">${title}</div>${extra}</div><div class="panel-body">${body}</div></section>`;
  const more = (label, tab) => `<button type="button" class="btn btn-secondary btn-sm" data-pp="tab" data-tab="${tab}">${label}</button>`;
  const line = (k, v) => `<dt>${k}</dt><dd>${v}</dd>`;
  const moneyPanel = money ? panel('Money', ppBudgetBar(money) + '<dl class="pp-money">' +
    line('Approved spending budget', money.budget_undecided ? 'Not decided' : esc(ppRs(money.approved_budget_paise ?? money.budget_paise))) +
    line('Spent so far', esc(ppRs(money.cost_to_date_paise))) +
    line('Ordered, not yet billed', esc(ppRs(money.committed_paise || 0))) +
    (acc ? line('Invoiced to client', esc(ppRs(acc.invoiced_paise))) + line('Collected', esc(ppRs(acc.collected_paise))) + (acc.reduced_paise ? line('Credit notes and write-offs', esc(ppRs(acc.reduced_paise))) : '') + (acc.tds_withheld_paise ? line('Received in bank', esc(ppRs(acc.received_paise))) + line('TDS withheld by clients', esc(ppRs(acc.tds_withheld_paise))) : '') : '') +
    '</dl>', more('Accounting', 'money')) : '';
  const sitePanel = d.data?.site ? panel('Latest from site', report
    ? `<ol class="pp-diary"><li>${ppDiaryDate(report.date)}<p>${esc(report.note)}</p></li></ol>` : '<p class="muted">No site report yet.</p>', more('Site and snags', 'site')) : '';
  const people = d.data?.people ? panel('People', ppSection('people', d.data.people)) : '';
  const written = d.as_role ? '' : puPanels(d.project.id, panel);   // weekly update and waiting on client (projectupdates.js)
  const setup = d.data?.tasks || d.data?.snags ? ppSetup(d) : '', setupPanel = setup ? panel('Finish setting up', setup) : '';
  const left = d.data?.tasks || d.data?.snags ? panel('Needs attention', blocker + ppAttention(d), d.data?.tasks ? more('All tasks', 'tasks') : '') : '';
  const right = moneyPanel + people;
  if (!left) return `<div class="pp-stack">${written}${right}${sitePanel}</div>`;
  return written + (right ? `<div class="pp-columns"><div class="pp-stack">${left}${sitePanel}${setupPanel}</div><div class="pp-stack">${right}</div></div>` : `<div class="pp-stack">${left}${sitePanel}${setupPanel}</div>`);
}

function ppView() {
  if (!state.pp.id) return head('Project', 'Choose a project from Projects.') + empty('▤', 'No project chosen', 'Open one from the Projects screen.', {label: 'Open projects', view: 'projects'});
  if (!state.pp.data || state.pp.data.project.id !== state.pp.id) {
    const load = state.pp.load;
    if (!load || load.id !== state.pp.id || load.session !== state.session) ppLoad(state.pp.id, true);
    return head('Project', 'Loading…') + '<div class="loading">Loading…</div>';
  }
  const d = state.pp.data, p = d.project, [hl, tone] = PP_HEALTH[d.health.status] || [d.health.status, 'gray'];
  // The mark beside the name is about dates. Money over the budget gets its own mark, for people who may see money.
  const overBudget = Number(d.data?.money?.utilisation_pct) > 100;
  const blocker = d.health.blocking && d.health.status === 'at_risk' ? `<p class="muted">Blocking: ${esc(d.health.blocking.title)} (${esc(d.health.blocking.reason)})</p>` : '';
  const portalPanel = typeof paProjectPanel === 'function' ? paProjectPanel(p.id) : '';       // "Client portal" (staff roles only; portal_admin.js)
  const chat = state.pp.chat ? `<section class="panel" id="pp-chat"><div class="panel-head"><div><div class="panel-title">Team chat</div><div class="panel-sub">Everyone on this project reads this. Messages are not edited or deleted.</div></div><button type="button" class="btn btn-secondary btn-sm" data-pp="chat-refresh">Refresh</button></div><div class="panel-body">` +
    (state.pp.chat.messages.length ? `<div class="pp-chat-list">${state.pp.chat.messages.map(m => {
      const mine = state.user && Number(m.user_id) === Number(state.user.id);
      return `<div class="pp-chat-msg${mine ? ' pp-chat-me' : ''}"><div class="pp-chat-bubble"><div class="pp-chat-meta"><strong>${esc(mine ? 'You' : m.author)}</strong> <span>${esc(time(m.created_at))}</span></div><div class="pp-chat-body">${esc(m.body)}</div></div></div>`;
    }).join('')}</div>${state.pp.chat.older ? `<p class="muted">Showing the latest ${state.pp.chat.messages.length} messages.</p>` : ''}` : '<p class="muted">No messages yet.</p>') +
    `<form id="ppChatForm" class="v-ask"><input class="form-input" name="body" maxlength="2000" placeholder="Write to the team" aria-label="Message to the project team" required><button class="btn btn-primary" type="submit">Send</button></form></div></section>` : '';

  // 5-Tab Project Workspace (Overview · Tasks · Site & Snags · Money & Accounting · Files & Portal · Chat)
  const tabs = [{key: 'overview', label: 'Overview'}];
  if (d.sections.includes('tasks')) tabs.push({key: 'tasks', label: 'Tasks'});
  if (d.sections.includes('site') || d.sections.includes('snags')) tabs.push({key: 'site', label: 'Site & Snags'});
  if (d.sections.includes('money')) tabs.push({key: 'money', label: 'Accounting'});
  if (d.sections.includes('files') || portalPanel) tabs.push({key: 'files', label: 'Files & Portal'});
  if (state.pp.chat) tabs.push({key: 'chat', label: 'Team chat'});

  if (d.data.tasks && !d.as_role && typeof scPanel === 'function') tabs.splice(2, 0, {key: 'schedule', label: 'Schedule'});
  if (typeof projectWorkspace === 'function') {
    if (d.data.tasks) {
      if (d.data.tasks.conditions && !d.as_role) tabs.push({key:'rules',label:'Project rules'});
      tabs.push({key: 'progress', label: 'Rooms & trades'});
      for (const [key, label] of Object.entries(operationNames)) tabs.push({key, label});
    }
    if (d.data.people) tabs.push({key: 'team', label: 'Project team'});
  }
  const lookingAs = d.as_role ? `<div class="notice warn" role="status"><span>You are looking at this project as <strong>${esc(tpRoleLabel(d.as_role))}</strong>. Nothing here is changed.</span> <button type="button" class="btn btn-secondary btn-sm" data-pp="stop-as-role">Stop</button></div>` : '';
  const activeTab = tabs.some(t => t.key === state.pp.tab) ? state.pp.tab : 'overview';
  const counts = {tasks: d.data?.tasks?.open, site: d.data?.snags?.open};
  const tabBar = `<div class="sense-tabs" role="tablist" aria-label="Project workspace">` +
    tabs.map(t => `<button type="button" class="sense-tab" role="tab" aria-selected="${t.key === activeTab}" data-pp="tab" data-tab="${t.key}">${esc(t.label)}${counts[t.key] ? `<span class="pp-tab-count">${Number(counts[t.key])}</span>` : ''}</button>`).join('') + `</div>`;

  let bodyPanel = '';
  if (activeTab === 'overview') {
    bodyPanel = ppOverviewPanel(d, blocker);
  } else if (activeTab === 'rules') {
    bodyPanel = projectRulePanel(d);
  } else if (activeTab === 'tasks') {
    bodyPanel = `<section class="panel" id="pp-tasks"><div class="panel-head"><div class="panel-title">Tasks</div></div><div class="panel-body">${ppSection('tasks', d.data.tasks)}</div></section>`;
  } else if (activeTab === 'schedule') {
    bodyPanel = scPanel(d);
  } else if (activeTab === 'site') {
    bodyPanel = (d.sections.includes('snags') ? `<section class="panel" id="pp-snags"><div class="panel-head"><div class="panel-title">Snags</div></div><div class="panel-body">${ppSection('snags', d.data.snags)}</div></section>` : '') +
      (d.sections.includes('site') ? `<section class="panel" id="pp-site"><div class="panel-head"><div class="panel-title">Site reports</div></div><div class="panel-body">${ppSection('site', d.data.site)}</div></section>` : '');
  } else if (activeTab === 'money') {
    bodyPanel = `<section class="panel" id="pp-money"><div class="panel-head"><div class="panel-title">Money &amp; Accounting</div></div><div class="panel-body">${ppSection('money', d.data.money)}</div></section>`;
  } else if (activeTab === 'files') {
    bodyPanel = (d.sections.includes('files') ? `<section class="panel" id="pp-files"><div class="panel-head"><div class="panel-title">Files</div></div><div class="panel-body">${ppSection('files', d.data.files)}</div></section>` : '') + portalPanel;
  } else if (activeTab === 'chat') {
    bodyPanel = chat;
  }

  const client = p.client_name ? (p.client_id && roleIn('CONTACT_ROLES', d.as_role || state.user?.role)
    ? '<button type="button" class="cx-link" data-bk="party" data-id="'+Number(p.client_id)+'">'+esc(p.client_name)+'</button>'
    : esc(p.client_name)) : '';
  const canEditDetails = !d.as_role && roleIn('PROJECT_MANAGE_ROLES');
  const may = roles => !d.as_role && roles.includes(state.user?.role);
  const actions = (d.sections.includes('tasks') && may(['admin', 'manager', 'architect', 'site_engineer']) ? '<button type="button" class="btn btn-primary" data-pp="add-task">Add task</button>' : '') +
    (d.sections.includes('site') && may(['admin', 'manager', 'site_engineer']) ? '<button type="button" class="btn btn-secondary" data-pp="add-report">Add site report</button>' +
      '<button type="button" class="btn btn-secondary" data-pp="add-expense">Add site expense (up to ₹5,000)</button>' : '');
  const fact = (label, value) => value ? `<div class="pp-fact">${label}<b>${value}</b></div>` : '';
  const switcher = (state.projects || []).length > 1 ? `<select class="form-input pp-switch" aria-label="Switch project" data-ops-switch>${state.projects.map(x =>
    `<option value="${Number(x.id)}"${Number(x.id) === Number(p.id) ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select>` : '';
  const facts = activeTab !== 'overview' ? '' : `<div class="pp-facts">${fact('Client', client)}${fact(fieldLabel('project', 'location'), esc(p.location || ''))}${fact(fieldLabel('project', 'manager'), esc(p.manager || ''))}` +
    `${fact(fieldLabel('project', 'end_date'), p.end_date ? esc(plDate(p.end_date)) : '')}${fact(fieldLabel('project', 'project_code'), esc(p.project_code || ''))}${fact('Company', esc(p.company_name || ''))}</div>`;
  const top = `<header class="pp-top"><div class="pp-trail"><button type="button" class="pp-back" data-pp="all">All projects</button>${switcher}` +
    `<span class="pp-trail-end">${!d.as_role && typeof automationShortcut === 'function' ? automationShortcut('runs') : ''}${canEditDetails ? '<button type="button" class="pp-back" data-pp="edit-details">Edit project details</button>' : ''}</span></div>` +
    `<div class="pp-title-row"><div class="pp-title"><h1>${esc(p.name)}</h1>${d.data?.tasks && !(d.data.tasks.open + d.data.tasks.done) ? '' : pill(overBudget && hl === 'On track' ? 'Dates on track' : hl, overBudget && tone === 'good' ? 'gray' : tone)}${overBudget ? ' ' + pill('Over budget', 'critical') : ''}</div><div class="pp-actions">${actions}</div></div>` +
    `${ppProgramme(p, d.stages, d.today)}${facts}</header>`;
  const page = inner => `${lookingAs}<div class="pp-page" data-tab-open="${activeTab}">${inner}</div>`;
  if (typeof projectWorkspace !== 'function') return page(top + tabBar + bodyPanel);
  if (activeTab === 'overview') bodyPanel = projectWidgets(d) + bodyPanel;
  if (activeTab === 'team') bodyPanel = '<section class="panel panel-body">' + ppSection('people', d.data.people) + '</section>';
  if (activeTab === 'progress' || operationNames[activeTab]) bodyPanel = projectRegister(d, activeTab);
  return page(top + projectWorkspace(d, tabs, activeTab, bodyPanel));
}

// A redraw of the same project page (a background refresh, for example) keeps the sections a person has open,
// and what they typed in the widget order form. Opening another page or project starts fresh.
let ppDrawn = {};
function ppKeepOpen(draw) {
  const {id, tab, data} = state.pp;
  const same = ppDrawn.id === id && ppDrawn.tab === tab;
  const name = el => el.querySelector(':scope > summary')?.textContent;
  const sections = () => [...document.querySelectorAll('#mainContent .pp-page details')];
  const before = same ? sections().map(el => ({name: name(el), open: el.open})) : [];
  const form = same && ppDrawn.data === data ? document.querySelector('#mainContent details[open] > [data-widget-order]') : null;
  const focused = form?.contains(document.activeElement) ? document.activeElement : null;
  draw();
  ppDrawn = {id, tab, data};
  for (const el of sections()) {
    const at = before.findIndex(old => old.name === name(el));
    if (at >= 0) el.open = before.splice(at, 1)[0].open;
  }
  if (form) document.querySelector('#mainContent [data-widget-order]')?.replaceWith(form);
  focused?.focus({preventScroll: true});
}

const _ppRender = render;
render = function () {
  if (state.view !== 'project') { _ppRender(); return; }
  document.body.classList.remove('chat-mode');
  updateIdentity();
  ppKeepOpen(() => { $('mainContent').innerHTML = ppView().replace(/STUDIOOS \/ [A-Z]+/, 'STUDIOOS / PROJECT'); });
  $('breadcrumb').textContent = state.pp.data ? state.pp.data.project.name : 'Project';
  document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === 'projects'));
  const chatList = document.querySelector('.pp-chat-list');
  if (chatList) chatList.scrollTop = chatList.scrollHeight;
};

function openProject(id, tab = 'overview') {
  ppSelect(Number(id));
  state.pp.tab = tab;
  state.pp.contactEdit = null;
  switchView('project');
}

document.addEventListener('click', e => {
  const card = e.target.closest('.project-card');
  const opening = e.target.closest('[data-project-open]');
  if (opening || (card && !e.target.closest('button, a'))) {
    const target = opening || card.querySelector('[data-project-open]');
    if (target) { openProject(target.dataset.projectOpen); return; }
  }
  const b = e.target.closest('[data-pp]');
  if (!b) return;
  if (b.dataset.pp === 'all') { if (typeof ovSetScope === 'function') ovSetScope(null); ppSelect(null); switchView('projects'); }
  if (b.dataset.pp === 'edit-details' && state.pp.data?.project && typeof openProjectPanel === 'function') {
    // The New project panel, filled with what is saved: Edit shows every field New project asks for.
    openProjectPanel({edit: state.pp.data.project});
  }
  if (b.dataset.pp === 'contact-add' || b.dataset.pp === 'contact-remove' || b.dataset.pp === 'contact-cancel') {
    const linkId = Number(b.dataset.link || 0);
    state.pp.contactEdit = b.dataset.pp === 'contact-cancel' ? null : {linkId};
    render();
    const focus = state.pp.contactEdit ? '#ppContactForm select, #ppContactForm input' : '[data-pp="contact-add"]';
    document.querySelector(focus)?.focus();
  }
  if (b.dataset.pp === 'tab') { state.pp.tab = b.dataset.tab || 'overview';
    if (typeof flowSave === 'function') {
      flowSave();
      if (history.state?.pid === state.pp.id) history.replaceState({...history.state, projectTab: state.pp.tab}, '');
    }
    render();
    const menu = document.querySelector('.ops-menu');
    if (menu && window.matchMedia('(max-width:960px)').matches) {
      menu.open = false;
      menu.querySelector('summary').focus();
    } else document.querySelector('.ops-nav [aria-selected=true]')?.focus();
    return; }
  if (b.dataset.pp === 'stop-as-role') { state.pp.asRole = null; ppLoad(state.pp.id).then(done => { if (done) render(); }); return; }
  if (b.dataset.pp === 'add-task') { openTaskPanel({projectId: state.pp.id}); return; }
  if (b.dataset.pp === 'all-files') { state.docPick = String(state.pp.id); switchView('documents'); return; }
  if (b.dataset.pp === 'add-snag') { swSnagNew(state.pp.id); return; }
  if (b.dataset.pp === 'add-report') { modal('site', {projectId: state.pp.id}); return; }
  if (b.dataset.pp === 'add-expense') { modal('siteexpense', {projectId: state.pp.id}); return; }
  if (b.dataset.pp === 'jump') { e.preventDefault(); document.getElementById('pp-' + b.dataset.key)?.scrollIntoView({block: 'start'}); }
  if (b.dataset.pp === 'chat-refresh' && state.pp.id) {
    const msgs = state.pp.chat?.messages || [];
    const after = msgs.length ? Number(msgs[msgs.length - 1].id || 0) : 0;
    const url = `/api/projects/${Number(state.pp.id)}/chat` + (after ? `?after=${after}` : '');
    const project = state.pp.data;
    api(url).then(res => {
      if (project !== state.pp.data) return;
      if (!state.pp.chat) state.pp.chat = res;
      else if (after && res.messages?.length) state.pp.chat.messages = [...state.pp.chat.messages, ...res.messages];
      else if (!after) state.pp.chat = res;
      if (after && !res.messages?.length) notify('Team chat is up to date.');
      render();
    }).catch(err => notify(err.message, true));
  }
});

document.addEventListener('change', e => {
  if (e.target.form?.id !== 'ppContactForm' || e.target.name !== 'party_id') return;
  const person = state.pp.data?.data.people.contact_options?.find(row => row.id === Number(e.target.value));
  e.target.form.elements.role.innerHTML = '<option value="">Choose a role</option>' +
    (person?.roles || []).map(role => `<option value="${esc(role)}">${esc(ppContactRole(role))}</option>`).join('');
});

document.addEventListener('submit', async e => {
  if (e.target.id === 'ppContactForm' && state.pp.contactEdit) {
    e.preventDefault();
    const button = e.submitter;
    if (button?.disabled) return;
    if (button) button.disabled = true;
    const projectId = state.pp.id;
    const linkId = state.pp.contactEdit.linkId;
    const values = new FormData(e.target);
    const data = linkId ? {project_id: projectId, link_id: linkId, reason: String(values.get('reason') || '').trim()}
      : {project_id: projectId, party_id: Number(values.get('party_id')), role: values.get('role')};
    try {
      const ticket = await api('/api/tickets/proposals', {method:'POST', body:JSON.stringify({
        kind: linkId ? 'remove_project_party' : 'add_project_party', data,
        evidence: 'Project contact change requested on the project page',
      })});
      if (state.pp.id === projectId) { state.pp.contactEdit = null; render(); }
      notify(`Change request #${ticket.ticket_id} for the project contacts sent for approval. Track it in Inbox under Change requests.`);
      if (typeof senseOfferImmediateReview === 'function') senseOfferImmediateReview(ticket.ticket_id, 'Project people ready to check');
    } catch (error) { notify(error.message, true); }
    finally { if (button) button.disabled = false; }
    return;
  }
  if (e.target.id !== 'ppChatForm' || !state.pp.id) return;
  e.preventDefault();
  const form = e.target;
  const body = String(new FormData(form).get('body') || '').trim();
  if (!body) return;
  const btn = form.querySelector('button[type="submit"]');
  if (btn && btn.disabled) return;
  const prevText = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Sending…'; }
  try {
    const project = state.pp.data;
    const url = `/api/projects/${Number(state.pp.id)}/chat`;
    await api(url, {method: 'POST', body: JSON.stringify({body})});
    if (project !== state.pp.data) return;
    const chat = await api(url);
    if (project !== state.pp.data) return;
    state.pp.chat = chat;
    render();
  } catch (err) {
    notify(err.message, true);
  } finally {
    if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.textContent = prevText; }
  }
});

// a photo is shrunk on the phone (about 1600 px, JPEG) before it is sent, so it uploads fast on site
function ppShrink(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader(), img = new Image();
    img.onload = () => {
      const scale = Math.min(1, 1600 / Math.max(img.width, img.height)), c = document.createElement('canvas');
      c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      c.toBlob(b => b ? resolve(b) : reject(new Error('The photo could not be read')), 'image/jpeg', 0.8);
    };
    const failed = () => reject(new Error('The photo could not be read'));
    img.onerror = reader.onerror = failed;
    reader.onload = () => { img.src = String(reader.result); };
    reader.readAsDataURL(file);
  });
}
function ppBase64(blob) {
  return new Promise((resolve, reject) => { const r = new FileReader(); r.onload = () => resolve(String(r.result).split(',')[1]); r.onerror = () => reject(new Error('The photo could not be read')); r.readAsDataURL(blob); });
}
let ppPhotoFor = null;
document.addEventListener('click', e => {
  const b = e.target.closest('[data-pp="photo"]');
  if (!b) return;
  ppPhotoFor = {pid:state.pp.id, owner:state.user.id, session:state.session, id: Number(b.dataset.id), slot: b.dataset.slot};
  document.getElementById('ppPhotoInput')?.click();
});
document.addEventListener('change', async e => {
  if (e.target.id !== 'ppPhotoInput' || !ppPhotoFor || !e.target.files.length) return;
  const file = e.target.files[0], target = ppPhotoFor;
  e.target.value = '';
  const btn = document.querySelector(`[data-pp="photo"][data-id="${target.id}"][data-slot="${target.slot}"]`);
  const prevText = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.setAttribute('aria-busy', 'true'); btn.textContent = 'Uploading…'; }
  try {
    const blob = await ppShrink(file);
    const path=`/api/snags/${target.id}/photos`;
    const body=JSON.stringify({filename:'snag-photo.jpg',base64:await ppBase64(blob),slot:target.slot,expected_project_id:target.pid});
    const ended=()=>target.session!==state.session || target.owner!==state.user?.id;
    if(ended()){await queueSnagPhoto(target,path,body);return;}
    try { await api(path,{method:'POST',body}); }
    catch(error) {   // no signal, a busy server or a session that ended: the photo is kept and sent later. The server takes a repeat only once.
      if(!(error instanceof TypeError) && !ended() && ![429,502,503,504].includes(error?.status))throw error;
      await queueSnagPhoto(target,path,body);
      return;
    }
    if(target.session!==state.session)return;
    const loaded = await ppLoad(state.pp.id);
    notify('Photo added.');
    if (loaded) render();
  } catch (err) {
    notify(err.message, true);
  } finally {
    if (btn && btn.isConnected) { btn.disabled = false; btn.removeAttribute('aria-busy'); btn.textContent = prevText; }
  }
});
