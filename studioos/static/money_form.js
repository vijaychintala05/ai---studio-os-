'use strict';
// Structured input for approved money drafts.
Object.assign(state, {moneyEntry: null});
function moneyOptions(options,value) {return options.map(o=>`<option value="${Number(o.id)}" ${String(o.id)===String(value)?'selected':''}>${esc(o.name)}</option>`).join('');}
/* The expense page, laid out the way Zoho Books lays out its New Expense page: a full page, labels on the left (the
   mandatory ones in red), one narrow column of fields, a receipt box on the right and a bar of buttons at the bottom.
   Zoho's help describes the fields and the Billable / mark-up behaviour; the exact look here follows its familiar layout. */
function ZX_NO_RATES() { return gstRatesBps(); }
// The company's saved GST state, '' until it is set in Tax and recurring (StudioOS no longer assumes Karnataka).
function zxCompanyState() { return String(state.moneyEntry?.options?.company_state || ''); }   // the server's one GST list (app.js), read when the form is drawn
function zxSplit(amount, bps, mode) {            // [cost before GST, GST] for one typed amount, as the server works it out
  if (mode === 'none' || !bps) return [amount, 0];
  const a = BigInt(amount), b = BigInt(bps);
  if (mode === 'exclusive') return [amount, Number((a * b + 5000n) / 10000n)];
  const net = (a * 10000n + (10000n + b) / 2n) / (10000n + b);
  return [Number(net), Number(a - net)];
}
function zxRows(v) {                              // the lines being typed: from the itemised table, or the one account and amount
  const m = state.moneyEntry;
  if (v.itemize === '1') return (m.items || []).map(i => ({account: i.account, desc: i.desc || '', amount: i.amount || '', bps: Number(i.tax || 0)}));
  return [{account: v.expense_account_id, desc: '', amount: v.amount || '', bps: Number(v.tax_bps || 0)}];
}
function zxPaise(raw) {
  if (typeof rupeesToPaise === 'function') return rupeesToPaise(raw);
  const s = String(raw ?? '').replace(/[₹,\s]/g, '');
  if (!/^\d+(?:\.\d{1,2})?$/.test(s)) return NaN;
  return Math.round(Number(s) * 100);
}
function zxFigures(v, gst) {                      // totals for the screen; null while the amounts are not valid yet
  const rows = zxRows(v).filter(r => String(r.amount || '').trim());
  const anyTax = rows.some(r => r.bps > 0);
  const mode = anyTax ? (v.tax_mode === 'inclusive' ? 'inclusive' : 'exclusive') : 'none';
  let net = 0, tax = 0;
  for (const r of rows) {
    const paise = zxPaise(r.amount);
    if (!Number.isSafeInteger(paise) || paise <= 0) return null;
    const [n, t] = zxSplit(paise, r.bps, mode);
    net += n; tax += t;
  }
  const place = v.place_of_supply || gst.company_state;
  const intra = place === gst.company_state;
  return {net, tax, total: net + tax, mode, place, intra, cgst: intra ? Math.floor(tax / 2) : 0, sgst: intra ? tax - Math.floor(tax / 2) : 0, igst: intra ? 0 : tax, any: anyTax, count: rows.length};
}
function zxTotalsHtml(f) {
  if (!f || !f.count) return '';
  const money = p => esc(inr(p / 100));
  return `<div class="zx-total-row"><span>Sub Total</span><span>${money(f.net)}</span></div>` +
    (f.tax ? (f.intra ? `<div class="zx-total-row"><span>CGST</span><span>${money(f.cgst)}</span></div><div class="zx-total-row"><span>SGST</span><span>${money(f.sgst)}</span></div>`
      : `<div class="zx-total-row"><span>IGST</span><span>${money(f.igst)}</span></div>`) : '') +
    `<div class="zx-total-row zx-grand"><span>Total (₹)</span><span>${money(f.total)}</span></div>`;
}
function zxLinesPayload(values) {                 // null for a plain expense; otherwise the lines the server expects
  const rows = zxRows(values).filter(r => r.account || String(r.amount || '').trim() || r.desc);
  const itemised = values.itemize === '1';
  if (!itemised && !(rows[0] && rows[0].bps > 0)) return null;
  if (!rows.length) throw new Error('Add at least one line.');
  const f = zxFigures(values, (state.moneyEntry.options.recipes.find(x => x.key === 'expense') || {}).gst || {company_state: zxCompanyState()});
  if (!f) throw new Error('Enter an amount greater than zero on each line.');
  const lines = rows.map((r, n) => {
    const paise = rupeesToPaise(r.amount);
    if (!r.account || !Number.isSafeInteger(paise) || paise <= 0) throw new Error(`Line ${n + 1}: choose the expense account and enter an amount.`);
    return {expense_account_id: Number(r.account), description: String(r.desc || '').trim(), amount_paise: paise, tax_bps: f.any ? r.bps : 0};
  });
  return {lines, mode: f.mode, total: f.total, place: f.any ? f.place : ''};
}

function zohoExpenseView(m, v, r) {
  const opts = (rows, value, blank) => (blank ? `<option value="">${esc(blank)}</option>` : '') +
    rows.map(([id, title]) => `<option value="${esc(id)}"${String(id) === String(value) ? ' selected' : ''}>${esc(title)}</option>`).join('');
  const select = (name, rows, value, required, blank) =>
    `<select class="form-input" id="zx-${name}" name="${name}"${required ? ' required' : ''}>${opts(rows, value, blank)}</select>`;
  const groupedAccountOpts = (value, blank) => {
    const hasGroups = r.items.some(x => x.account_type_label || x.group);
    if (!hasGroups) return opts(accountRows, value, blank);
    const groups = new Map();
    for (const x of r.items) {
      const g = x.account_type_label || x.group || 'Other';
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push([x.id, (x.code ? x.code + ' · ' : '') + x.name]);
    }
    return (blank ? `<option value="">${esc(blank)}</option>` : '') +
      [...groups.entries()].map(([g, list]) => `<optgroup label="${esc(g)}">${opts(list, value, '')}</optgroup>`).join('');
  };
  const billable = Boolean(v.billable) && Boolean(v.customer_id);
  const gst = r.gst || {rates_bps: ZX_NO_RATES(), company_state: zxCompanyState(), intra_ready: true, inter_ready: true};
  const itemised = v.itemize === '1';
  const accountRows = r.items.map(x => [x.id, (x.code ? x.code + ' · ' : '') + x.name]);
  const rateRows = (gst.rates_bps || ZX_NO_RATES()).map(b => [String(b), b === 0 ? 'Non-taxable' : `GST ${b / 100}%`]);
  const items = itemised ? (m.items || (m.items = [{account: '', desc: '', amount: '', tax: '0'}])) : [];
  const figures = zxFigures(v, gst);
  const anyTax = Boolean(figures && figures.any) || (!itemised && Number(v.tax_bps || 0) > 0);
  const states = typeof SALES_STATES !== 'undefined' ? Object.entries(SALES_STATES).sort((a, b) => a[1].localeCompare(b[1])) : [[gst.company_state, 'Your state']];
  const itemTable = `<div class="zx-items" role="group" aria-label="Itemised expense"><div class="zx-items-head" aria-hidden="true"><span>Expense Account</span><span>Description</span><span>Amount</span><span>Tax</span><span></span></div>` +
    items.map((it, i) => `<div class="zx-itemrow" data-i="${i}">` +
      `<label class="zx-item-cell"><span class="zx-m-label">Expense Account</span><select class="form-input zx-item-field" data-k="account" required aria-label="Expense account, line ${i + 1}">${groupedAccountOpts(it.account, 'Select an account')}</select></label>` +
      `<label class="zx-item-cell"><span class="zx-m-label">Description</span><input class="form-input zx-item-field" data-k="desc" maxlength="250" placeholder="Description" aria-label="Description, line ${i + 1}" value="${esc(it.desc || '')}"></label>` +
      `<label class="zx-item-cell"><span class="zx-m-label">Amount (₹)</span><input class="form-input zx-item-field" data-k="amount" inputmode="decimal" autocomplete="off" placeholder="0.00" required aria-label="Amount, line ${i + 1}" value="${esc(it.amount || '')}"></label>` +
      `<label class="zx-item-cell"><span class="zx-m-label">Tax</span><select class="form-input zx-item-field" data-k="tax" aria-label="Tax, line ${i + 1}">${opts(rateRows, it.tax || '0')}</select></label>` +
      `<button type="button" class="icon-btn zx-item-remove" data-zx="remove-item" data-i="${i}" aria-label="Remove line ${i + 1}"${items.length < 2 ? ' disabled' : ''}>✕</button></div>`).join('') +
    `</div><div class="zx-itemactions"><button type="button" class="zx-link" data-zx="add-item"${items.length >= 10 ? ' disabled' : ''}>+ Add another line</button>` +
    `<button type="button" class="zx-link" data-zx="single">Back to a single account</button></div>`;
  const chip = (name, label, icon, control, o = {}) => fieldChip({id: 'zx-' + name, label: esc(label), icon, control, kind: o.kind || 'select', prefix: true});      // every box keeps its name beside what was chosen
  const text = (name, label, value, attrs) => `<input class="form-input" id="zx-${name}" name="${name}" value="${esc(value || '')}" placeholder="${esc(label)}" ${attrs}>`;
  const note = html => `<p class="fc-note">${html}</p>`;
  const lead = itemised ? '' : `<label class="sr-only" for="zx-amount">Amount (₹)</label><div class="fc-name fc-amount"><span class="fc-rupee" aria-hidden="true">₹</span>` +
    `<input class="form-input fc-title" id="zx-amount" name="amount" inputmode="decimal" autocomplete="off" placeholder="0.00" required aria-describedby="money-entry-amount-echo" value="${esc(v.amount || '')}"><span class="req-star" aria-hidden="true">*</span></div>` +
    `<small class="muted amount-echo" id="money-entry-amount-echo" data-amount-for="amount" aria-live="polite">${esc(amountEcho(v.amount || ''))}</small>`;
  const chips = [
    chip('date', 'Date', 'calendar', `<input class="form-input" type="date" id="zx-date" name="date" required value="${esc(v.date || '')}">`, {kind: 'date'}),
    itemised ? '' : chip('expense_account_id', 'Expense Account', 'books',
      `<select class="form-input" id="zx-expense_account_id" name="expense_account_id" required>${groupedAccountOpts(v.expense_account_id, 'Select an account')}</select>`),
    !itemised && r.categories?.length ? chip('category_id', 'Category', 'books', select('category_id', r.categories.map(c => [c.id, c.name]), v.category_id, false, 'Choose an account manually')) : '',
    chip('vendor_id', 'Supplier', 'me', select('vendor_id', [['none', 'No supplier (bus, tea, a shop without a bill)'], ...r.parties.map(x => [x.id, x.name])], v.vendor_id, true, 'Select a supplier')),
    v.vendor_id === 'none' ? chip('no_vendor_name', 'Who was paid?', 'me', text('no_vendor_name', 'Who was paid?', v.no_vendor_name, 'maxlength="120" required'), {kind: 'text'}) : '',
    chip('paid_through_id', 'Paid Through', 'payment',
      select('paid_through_id', [...r.paid_through.map(x => [x.id, x.name]), ['personal', 'I paid for this myself']], v.paid_through_id, true, 'Select an account'), {prefix: true}),
    chip('project_id', 'Project', 'projects', select('project_id', (state.projects || []).filter(p => !m.bankContext || Number(p.company_id) === Number(m.options.entity_id)).map(p => [p.id, p.name]), v.project_id, false, 'Office / common costs')),
    chip('reference', 'Invoice#', 'scope', text('reference', 'Invoice#', v.reference, 'maxlength="80"'), {kind: 'text'}),
    itemised ? '' : chip('tax_bps', 'Tax', 'payment', select('tax_bps', rateRows, v.tax_bps || '0', false, ''), {prefix: true}),
    anyTax ? chip('place_of_supply', 'Place of supply', 'projects', select('place_of_supply', states.map(([code, name]) => [code, `${name} (${code})`]), v.place_of_supply || gst.company_state, false, ''), {prefix: true}) : '',
    chip('customer_id', 'Customer Name', 'me', select('customer_id', (r.customers || []).map(x => [x.id, x.name]), v.customer_id, false, 'Select or add a customer'), {prefix: true}),
    billable ? chip('markup', 'Markup %', 'payment', `<input class="form-input" id="zx-markup" name="markup" type="number" min="0" max="100" step="0.01" inputmode="decimal" placeholder="Markup %" value="${esc(v.markup || '')}">`, {kind: 'text'}) : '',
    itemised ? '' : chip('km', 'Kilometres', 'scope', text('km', 'Or kilometres', v.km, 'inputmode="decimal" autocomplete="off" aria-label="Kilometres travelled"'), {kind: 'text'}),
    itemised ? '' : chip('km_rate', '₹ per km', 'scope', text('km_rate', '× ₹ per km', v.km_rate, 'inputmode="decimal" autocomplete="off" aria-label="Rate per kilometre in rupees"'), {kind: 'text'}),
  ].join('');
  const posHint = !gst.company_state ? ZX_STATE_MISSING
    : figures && !figures.intra ? (gst.inter_ready ? 'Another state: IGST is claimed.' : 'Ask Accounts to set up the Input IGST account first.')
    : (gst.intra_ready ? 'Your own state: CGST and SGST are claimed.' : 'Ask Accounts to set up the Input CGST and Input SGST accounts first.');
  const options = `<div class="zx-options">` +
    (itemised ? '' : '<button type="button" class="zx-link" data-zx="itemize">Itemize</button>') +
    `<label class="zx-inline"><input type="checkbox" name="billable" value="1"${billable ? ' checked' : ''}${v.customer_id ? '' : ' disabled'}> <span>Billable to the customer</span></label></div>`;
  const taxRows = anyTax ? `<div class="zx-radios" role="radiogroup" aria-label="Amount is"><label class="zx-inline"><input type="radio" name="tax_mode" value="exclusive"${v.tax_mode === 'inclusive' ? '' : ' checked'}> <span>Tax Exclusive</span></label>` +
    `<label class="zx-inline"><input type="radio" name="tax_mode" value="inclusive"${v.tax_mode === 'inclusive' ? ' checked' : ''}> <span>Tax Inclusive</span></label></div>` +
    note('Exclusive: GST is added on top of what you type. Inclusive: what you type already contains GST.') + note(`<span data-zx-pos-hint>${posHint}</span>`) : '';
  const filed = r.receipts.filter(x => String(x.project_id || '') === String(v.project_id || ''));
  const receipts = `<div class="zx-drop" data-drop-files><span class="zx-drop-title">Attach receipt</span>` +
    `<label class="btn btn-secondary btn-sm" for="moneyFiles">Browse files</label>` +
    `<input type="file" class="zx-file-input" id="moneyFiles" data-upload-files accept="image/jpeg,image/png,application/pdf" multiple>` +
    `<small class="muted">Or drop them here · up to 5 · JPG, PNG or PDF · 8 MB each</small></div>` +
    `<div class="file-previews" aria-live="polite">${typeof moneyFilePreviewsHtml === 'function' ? moneyFilePreviewsHtml() : ''}</div>` +
    (filed.length ? `<div class="fc-chips">${chip('receipt_id', 'Or a receipt already filed', 'books', select('receipt_id', filed.map(x => [x.id, x.name]), v.receipt_id, false, 'None'), {prefix: true})}</div>` : '');
  return head('New expense', (m.bankContext ? 'Company: ' + m.options.company_name + '. ' : '') + 'Opens a change request. Books change only after a person reviews and approves it.') +
    (m.back ? '<p class="notice" role="status">What you had typed is back. Choose any files again. <button type="button" class="link-btn" data-money="start-over">Start a new one</button></p>' : '') +
    `<form id="moneyEntryForm" class="zx-page fc-page"><div class="zx-card"><div class="zx-cardhead"><span class="zx-tab" aria-current="page">Record Expense</span>` +
    `<label class="zx-type"><span class="muted">Entry type</span><select class="form-input" name="recipe" aria-label="Entry type">${opts(m.options.recipes.map(x => [x.key, x.title]), r.key)}</select></label></div>` +
    `<div class="zx-body fc">${lead}${itemised ? itemTable + '<input type="hidden" name="itemize" value="1">' : ''}<div class="fc-chips">${chips}</div>${options}${taxRows}` +
    ((itemised || anyTax) ? `<div class="zx-totals" data-zx-totals aria-live="polite">${zxTotalsHtml(figures)}</div>` : '') +
    `<label class="sr-only" for="zx-note">Notes</label><textarea class="form-input fc-brief" id="zx-note" name="note" rows="1" maxlength="400" placeholder="Notes">${esc(v.note || '')}</textarea>` +
    `${receipts}</div></div>` +
    `<div class="zx-footer"><button class="btn btn-primary" type="submit">Send for approval</button>` +
    `<button class="btn btn-secondary" type="submit" data-next="1">Send and add another</button>` +
    `<button class="btn btn-secondary" type="button" data-money="cancel">Cancel</button></div></form>`;
}

const SPLIT_RECIPES=['vendor_payment','client_receipt'];

function moneyEntryView() {
  const m=state.moneyEntry,v=m.values,r=m.options.recipes.find(x=>x.key===v.recipe);
  if(r.key==='expense')return zohoExpenseView(m,v,r);
  const sel=(name,label,options,value,required=false)=>`<div class="field"><label>${label}<select class="form-input" name="${name}" ${required?'required':''}>${options.map(([id,title])=>`<option value="${esc(id)}" ${String(id)===String(value)?'selected':''}>${esc(title)}</option>`).join('')}</select></label></div>`;
  const input=(name,label,type='text',required=false)=>`<div class="field"><label>${label}<input class="form-input" name="${name}" type="${type}" value="${esc(v[name]||'')}" ${required?'required':''}></label></div>`;
  const tax=['purchase','client_invoice'].includes(r.key);
  const settlements=r.key==='client_invoice'?[['credit','On credit']]:[['bank','Bank / UPI'],['cash','Cash']].concat(r.key==='purchase'?[['credit','On credit']]:[]).concat(SPLIT_RECIPES.includes(r.key)?[['split','Part bank, part cash']]:[]);
  const how=settlements.some(([id])=>id===v.settlement)?v.settlement:settlements[0][0];
  const cashBox=`<label class="field"><span>Cash account</span><input class="form-input" value="${esc(m.options.cash_account||'Cash')}" readonly></label>`;
  return head('New money entry','Opens a change request. Books change only after a person reviews and approves it.')+`<section class="panel"><form class="panel-body" id="moneyEntryForm"><div class="form-grid">
    ${sel('recipe','What happened',m.options.recipes.map(x=>[x.key,x.title]),r.key)}
    ${sel('project_id','Project',[['','Office / common costs'],...(state.projects||[]).filter(p=>p.company_id).map(p=>[p.id,p.name])],v.project_id)}
    <label class="field"><span>Company${v.project_id?' · From the project':''}</span><input class="form-input" value="${esc(m.options.company_name)}" readonly></label>
    ${moneyAmountField('money-entry', 'Amount (₹)', v.amount)}${input('date','Date','date',true)}
    ${input('reference','Bill / receipt reference')+`
    ${r.items.length?`<div class="field"><label>Material, service or income category<select class="form-input" name="item_id" required><option value="">Choose…</option>${moneyOptions(r.items,v.item_id)}</select></label></div>${input('description','Description (optional)')}`:''}
    ${r.parties.length?`<div class="field"><label>${r.key==='purchase'||r.key==='vendor_payment'?'Supplier / contractor':'Client'}<select class="form-input" name="party_id" required><option value="">Choose…</option>${moneyOptions(r.parties,v.party_id)}</select></label></div>`:input('party','Payee (optional)')}
    ${sel('settlement','Payment',settlements,v.settlement)}
    ${how==='bank'||how==='split'?`<div class="field"><label>Bank account<select class="form-input" name="bank_id">${moneyOptions(r.banks,v.bank_id)}</select></label></div>`:''}
    ${how==='split'?input('bank_part','From bank (₹)','text',true):''}
    ${how==='cash'||how==='split'?cashBox:''}
    ${how==='split'?input('cash_part','From cash (₹)','text',true):''}
    ${tax?sel('gst_rate','GST rate',ZX_NO_RATES().map(b=>[String(b/100),b===0?'No GST':`${b/100}%`]),v.gst_rate)+sel('gst_mode','GST included or added',[['none','No GST'],['extra','Add GST to amount'],['included','Amount includes GST']],v.gst_mode)+sel('gst_type','GST location',[['intra','Within state (CGST + SGST)'],['inter','Other state (IGST)']],v.gst_type):''}`}
    </div><div class="g-actions"><button class="btn btn-primary" type="submit">Propose entry</button><button class="btn btn-secondary" type="button" data-money="cancel">Cancel</button></div></form></section>`;
}
/* What was typed on New expense is kept in this browser tab, so another screen or a refresh does not lose it. Files are not kept. */
const moneyKeptKey=()=>`studioos-expense-form:${state.user?.username}`;
function moneyKept(){try{return JSON.parse(sessionStorage.getItem(moneyKeptKey())||'null');}catch(e){return null;}}
function moneyForgetKept(){try{sessionStorage.removeItem(moneyKeptKey());}catch(e){}}
function moneyKeep(form){
  const m=state.moneyEntry;if(!m||m.bankContext||!form)return;
  const {receipt_id,...values}=Object.fromEntries([...new FormData(form)].filter(([,v])=>typeof v==='string'));
  try{sessionStorage.setItem(moneyKeptKey(),JSON.stringify({company:m.options.entity_id,values,items:m.items||null,open:true}));}catch(e){}
}
const _moneyKeepSwitch=switchView;
switchView=function(view){
  const kept=view!=='chart'&&state.moneyEntry&&!state.moneyEntry.bankContext&&moneyKept();
  if(kept)try{sessionStorage.setItem(moneyKeptKey(),JSON.stringify({...kept,open:false}));}catch(e){}
  return _moneyKeepSwitch(view);
};
let moneyReopened=null;                       // once for each sign-in: a refresh on the form opens the form again, not the chart behind it
const _moneyRender=render;
render=function(){if(state.view==='chart'&&!state.moneyEntry&&state.user&&moneyReopened!==state.session){moneyReopened=state.session;if(moneyKept()?.open)openMoneyEntry();}if(state.view==='chart'&&state.moneyEntry){updateIdentity();$('mainContent').innerHTML=moneyEntryView();fcMount($('mainContent'));$('breadcrumb').textContent=state.moneyEntry.values.recipe==='expense'?'New expense':'New money entry';return;}_moneyRender();};
async function openMoneyEntry(projectId, prefill = null, bankContext = null) {
  const session = state.session;
  try {
    const project = (state.projects || []).find(row => row.id === projectId);
    if (!bankContext && !project?.company_id && !state.coaEntity) await coaLoad();
    const companyId = bankContext?.entityId || project?.company_id || state.coaEntity;
    if (!companyId) throw new Error('Set up a company in Books before recording an expense.');
    const options = await api('/api/finance-ledger/entry-form/'+companyId);
    if (state.session !== session) return;
    if (bankContext && (state.view !== 'bankfeed' || state.bf.entityId !== bankContext.entityId || state.bf.bankId !== bankContext.bankId)) return;
    const recipe = options.recipes.find(row => row.key === 'expense') || (!bankContext && options.recipes[0]);
    if (!recipe) throw new Error('Set up expenses for this company first.');
    const projectValue = project?.company_id && (!bankContext || Number(project.company_id) === Number(companyId)) ? String(project.id) : '';
    const initial = {...(prefill || {})};
    const notices = [];
    if (bankContext) {
      if (Number(options.entity_id) !== Number(companyId) || !recipe.paid_through.some(a => String(a.id) === String(initial.paid_through_id)))
        throw new Error('This bank account is not available for the selected company. Check Books and try again.');
      initial.project_id = projectValue;
      if (projectId && !projectValue) notices.push('The suggested project does not belong to this company. Choose the correct project.');
      if (initial.expense_account_id && !recipe.items.some(a => String(a.id) === String(initial.expense_account_id))) {
        initial.expense_account_id = '';
        notices.push('Choose an expense account for this company.');
      }
    }
    state.moneyEntry = {options, originalCompanyId: options.entity_id, idempotencyKey: formRequestKey(), projectId: projectValue, bankContext,
      values: {recipe: recipe.key, project_id: projectValue, date: options.today, settlement: recipe.default_settlement,
        gst_rate: '0', gst_mode: 'none', gst_type: 'intra', ...initial}};
    const kept = !bankContext && !prefill ? moneyKept() : null;
    if (kept && Number(kept.company) === Number(options.entity_id) && options.recipes.some(row => row.key === kept.values?.recipe) && Object.entries(kept.values).some(([name, value]) => value && ['amount', 'reference', 'note', 'expense_account_id', 'vendor_id', 'km'].includes(name))) {
      state.moneyEntry.values = {...state.moneyEntry.values, ...kept.values, ...(projectValue ? {project_id: projectValue} : {})};
      state.moneyEntry.items = kept.items || undefined;
      state.moneyEntry.projectId = state.moneyEntry.values.project_id || '';
      state.moneyEntry.back = true;
    }
    moneyReopened = state.session;
    if (state.view !== 'chart') state.moneyReturn = state.view;
    switchView('chart');
    if (notices.length) notify(notices.join(' '), true);
  } catch (error) { notify(error.message, true); }
}
async function openBooksExpense(projectId) { return openMoneyEntry(projectId); }
document.addEventListener('click',async e=>{
  const newButton=e.target.closest('[data-action=coa-new-entry]');
  if(newButton){e.stopImmediatePropagation();await openMoneyEntry();return;}
  if(e.target.closest('[data-money=start-over]')){moneyForgetKept();await openMoneyEntry(Number(state.moneyEntry?.projectId)||null);return;}
  if(e.target.closest('[data-money=cancel]')){moneyForgetKept();state.moneyEntry=null;if(state.moneyReturn){state.view=state.moneyReturn;state.moneyReturn=null;}render();}
},true);
async function switchMoneyProject(m, form, v, previousProject) {
  const project = (state.projects || []).find(row => String(row.id) === v.project_id);
  const companyId = project?.company_id ?? m.originalCompanyId;
  const request = {};
  m.companyRequest = request;
  form.querySelector('button[type="submit"]').disabled = true;
  try {
    const options = companyId === m.options.entity_id ? m.options : await api('/api/finance-ledger/entry-form/'+companyId);
    if (state.moneyEntry !== m || m.companyRequest !== request || !form.isConnected) return;
    const values = Object.fromEntries(new FormData(form));
    const recipe = options.recipes.find(row => row.key === values.recipe);
    if (!recipe) throw new Error('Set up this entry type for the project’s company first.');
    if (companyId !== m.options.entity_id) {
      for (const name of ['expense_account_id','paid_through_id','category_id','item_id','party_id','bank_id']) values[name] = '';
      if (Array.isArray(m.items)) m.items = m.items.map(it => ({...it, account: ''}));
    }
    values.receipt_id = '';
    m.options = options;
    m.projectId = v.project_id;
    m.values = values;
    render();
    document.querySelector('#moneyEntryForm [name="project_id"]')?.focus();
  } catch (error) {
    if (state.moneyEntry !== m || m.companyRequest !== request || !form.isConnected) return;
    form.elements.project_id.value = previousProject;
    m.values = Object.fromEntries(new FormData(form));
    form.querySelector('button[type="submit"]').disabled = false;
    notify(error.message, true);
  } finally {
    if (m.companyRequest === request) m.companyRequest = null;
  }
}
function moneyRenderKeepFocus(target){
  const el=target||document.activeElement;
  const form=el&&el.closest&&el.closest('#moneyEntryForm');
  const snap=form?{
    id:el.id||'',
    name:el.name||'',
    itemIdx:el.closest&&el.closest('[data-i]')?el.closest('[data-i]').dataset.i:null,
    itemKey:el.dataset&&el.dataset.k||null,
    zx:el.dataset&&el.dataset.zx||null,
  }:null;
  render();
  if(!snap)return;
  const nextForm=document.querySelector('#moneyEntryForm');
  if(!nextForm)return;
  let next=null;
  if(snap.id)next=nextForm.querySelector('#'+CSS.escape(snap.id));
  if(!next&&snap.itemIdx!==null&&snap.itemKey)next=nextForm.querySelector(`[data-i="${snap.itemIdx}"] [data-k="${snap.itemKey}"]`);
  if(!next&&snap.name)next=nextForm.querySelector(`[name="${CSS.escape(snap.name)}"]`);
  if(!next&&snap.zx)next=nextForm.querySelector(`[data-zx="${CSS.escape(snap.zx)}"]`);
  if(next&&typeof next.focus==='function')next.focus();
}
document.addEventListener('change',e=>{
  if(!e.target.closest('#moneyEntryForm')||!['recipe','settlement','gst_rate','project_id','vendor_id','category_id','expense_account_id','customer_id','billable','tax_bps'].includes(e.target.name))return;
  const m=state.moneyEntry;
  const v=Object.fromEntries(new FormData(e.target.form));
  if(e.target.name==='project_id'){
    switchMoneyProject(m,e.target.form,v,m.projectId||'');
    return;
  }
  if(m.companyRequest)return;
  m.values=v;
  if(e.target.name==='recipe'){
    const r=state.moneyEntry.options.recipes.find(x=>x.key===v.recipe);
    v.settlement=r.default_settlement;v.item_id='';v.party_id='';
  }else if(e.target.name==='customer_id'){
    if(!v.customer_id){v.billable='';v.markup='';}
  }else if(e.target.name==='category_id'){
    const r=state.moneyEntry.options.recipes.find(x=>x.key===v.recipe);
    const category=r.categories.find(c=>String(c.id)===v.category_id);
    if(category)v.expense_account_id=String(category.expense_account_id);
  }else if(e.target.name==='expense_account_id'){
    v.category_id='';
  }else if(e.target.name==='gst_rate'){
    if(v.gst_rate==='0')v.gst_mode='none';else if(v.gst_mode==='none')v.gst_mode='extra';
  }
  moneyRenderKeepFocus(e.target);
});
for(const kind of ['input','change'])document.addEventListener(kind,e=>{const form=e.target.closest?.('#moneyEntryForm')||(kind==='change'&&document.getElementById('moneyEntryForm'));if(form)moneyKeep(form);});
document.addEventListener('submit',async e=>{
  if(e.target.id!=='moneyEntryForm')return;e.preventDefault();
  const button=e.submitter;if(button?.disabled)return;if(button)button.disabled=true;
  const m=state.moneyEntry,v=Object.fromEntries(new FormData(e.target)),r=m.options.recipes.find(x=>x.key===v.recipe);
  try {
    const direct=r.key==='expense';
    const receipts=direct&&typeof formReceiptIds==='function'?formReceiptIds(e.target):[];
    const data=direct?directExpenseData(v,m.idempotencyKey,receipts):v.settlement==='split'&&SPLIT_RECIPES.includes(r.key)?null:recipeEntryData(v,r,m.idempotencyKey,m.options.entity_id);
    const draft=data?await api('/api/finance-ledger/proposals',{method:'POST',body:JSON.stringify({
      kind:direct?'finance_expense':'finance_text_entry',data,evidence:'Money form completed by a person',
    })}):await api('/api/books/entry-split',{method:'POST',body:JSON.stringify({entries:splitEntries(v,r,m.idempotencyKey,m.options.entity_id)})});
    const another=Boolean(e.submitter?.dataset.next);
    moneyForgetKept();state.moneyEntry=null;state.coa=null;if(state.moneyReturn){state.view=state.moneyReturn;state.moneyReturn=null;}render();notify('Ticket #'+draft.ticket_id+' opened. Review it before posting.');
    if(another){await openBooksExpense();}
    else{if(typeof senseOfferImmediateReview==='function')await senseOfferImmediateReview(draft.ticket_id,'Expense draft ready');if(typeof refresh==='function')refresh();}
  }catch(err){if(button)button.disabled=false;moneyFormError(e.target,err.message);}
});

/* M63: what is wrong is said inside the form. A toast stays until closed and can cover the very button needed to send the correction. */
function moneyFormError(form,message) {
  if(!form.isConnected){notify(message,true);return;}
  let box=form.querySelector('[data-money-error]');
  if(!box){
    box=document.createElement('p');box.className='notice fail';box.setAttribute('role','alert');box.dataset.moneyError='';
    const actions=form.querySelector('.zx-footer, .g-actions');
    if(actions)actions.before(box);else form.appendChild(box);
  }
  box.textContent=plainChangeCopy(message);
  box.scrollIntoView?.({block:'nearest'});
}

function billableMarkup(text) {   // "12.5" (a percentage) -> 1250 basis points
  const percent=Number(String(text||'0').trim()||0);
  if(!Number.isFinite(percent)||percent<0||percent>100)throw new Error('The mark-up is a percentage from 0 to 100.');
  return Math.round(percent*100);
}

function directExpenseData(values,requestKey,receipts=[]) {
  const itemised=zxLinesPayload(values);          // several accounts and/or GST; null for a plain expense
  const parts=itemised?null:/^(\d+|\d{1,2}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+)(?:\.(\d{1,2}))?$/.exec(String(values.amount||'').trim());
  const paise=itemised?itemised.total:(parts?Number(parts[1].replace(/,/g,''))*100+Number((parts[2]||'').padEnd(2,'0')):0);
  if(!Number.isSafeInteger(paise)||paise<=0||paise>=1e14)throw new Error('Enter an amount in rupees with up to two decimal places.');
  return {date:values.date,amount_paise:paise,vendor_id:Number(values.vendor_id)||null,no_vendor:values.vendor_id==='none',
    ...(values.vendor_id==='none'?{no_vendor_name:values.no_vendor_name.trim()}:{}),
    ...(values.category_id?{category_id:Number(values.category_id)}:{}),
    ...(values.customer_id?{customer_id:Number(values.customer_id)}:{}),
    ...(values.billable&&values.customer_id?{billable:true,markup_bps:billableMarkup(values.markup)}:{}),
    ...(String(values.reference||'').trim()?{reference_number:String(values.reference).trim()}:{}),
    ...(receipts.length?{receipt_ids:receipts}:{}),
    expense_account_id:itemised?itemised.lines[0].expense_account_id:(Number(values.expense_account_id)||null),paid_through_id:Number(values.paid_through_id)||null,
    ...(itemised?{lines:itemised.lines,tax_mode:itemised.mode,...(itemised.place?{place_of_supply:itemised.place}:{})}:{}),
    personal_payment:values.paid_through_id==='personal',
    project_id:Number(values.project_id)||null,receipt_id:Number(values.receipt_id)||null,note:values.note,request_key:requestKey};
}

/* One payment made partly from the bank and partly in cash: two ordinary entries, sent for approval together. */
function splitEntries(v,r,requestKey,companyId) {
  const total=rupeesToPaise(v.amount),bank=rupeesToPaise(v.bank_part),cash=rupeesToPaise(v.cash_part);
  if(!bank||!cash)throw new Error('Enter both amounts: how much from the bank and how much in cash.');
  if(bank+cash!==total)throw new Error('The bank and cash amounts must add up to the amount.');
  return [['bank',v.bank_part],['cash',v.cash_part]].map(([settlement,amount])=>
    recipeEntryData({...v,amount,settlement},r,requestKey+':'+settlement,companyId));
}

function recipeEntryData(v,r,requestKey,companyId=state.coaEntity) {
  const item=r.items.find(x=>String(x.id)===v.item_id),party=r.parties.find(x=>String(x.id)===v.party_id),accounts={};
  const slots={amount:v.amount,date:v.date,reference:v.reference,settlement:v.settlement,gst_rate:v.gst_rate||'0',gst_mode:v.gst_mode||'none',gst_type:v.gst_type||'intra'};
  if(item){accounts.item=item.id;slots.item=v.description||item.name;}
  if(party){slots[r.party_word+'_party']=party.name;if(r.key!=='purchase'||v.settlement==='credit')accounts.party=party.id;}
  else if(v.party)slots[r.party_word+'_party']=v.party;
  if(v.settlement==='bank')accounts.bank=Number(v.bank_id);
  return {entity_id:companyId,recipe:r.key,project_id:Number(v.project_id)||null,slots,accounts,idempotency_key:requestKey};
}

// Mileage: kilometres times the rate per kilometre fills the amount, and says so in the note.
function zxMileage(km, rate) {
  const distance = Number(km), perKm = Number(rate);
  if (!(distance > 0) || !(perKm > 0)) return null;
  const paise = Math.round(distance * perKm * 100);
  return {amount: `${Math.floor(paise / 100)}.${String(paise % 100).padStart(2, '0')}`, note: `Mileage: ${distance} km at ₹${perKm} per km`};
}

document.addEventListener('input',e=>{
  e.target.closest('#moneyEntryForm')?.querySelector('[data-money-error]')?.remove();
  if((e.target.name==='km'||e.target.name==='km_rate')&&e.target.closest('#moneyEntryForm')){
    const form=e.target.form,trip=zxMileage(form.elements.km.value,form.elements.km_rate.value);
    if(trip){
      form.elements.amount.value=trip.amount;form.elements.amount.dispatchEvent(new Event('input',{bubbles:true}));
      if(!form.elements.note.value||form.elements.note.value.startsWith('Mileage: '))form.elements.note.value=trip.note;
    }
  }
  if(e.target.closest('#moneyEntryForm')&&state.moneyEntry)state.moneyEntry.values=Object.fromEntries(new FormData(e.target.form));
});


/* Zoho Books "Itemize": split one expense across several expense accounts, each with its own amount and GST rate. */
const ZX_STATE_MISSING = 'Set your company\u2019s GST state first, so the right GST is claimed. <button type="button" class="zx-link" data-view="taxtools">Set the GST state</button>';
function zxGst() { return (state.moneyEntry.options.recipes.find(x => x.key === 'expense') || {}).gst || {company_state: zxCompanyState()}; }
function zxRefreshTotals(form) {
  const gst = zxGst();
  const f = zxFigures(Object.fromEntries(new FormData(form)), gst);
  const box = form.querySelector('[data-zx-totals]');
  if (box) box.innerHTML = zxTotalsHtml(f);
  const posHint = form.querySelector('[data-zx-pos-hint]');
  if (posHint && f) {
    if (!gst.company_state) posHint.innerHTML = ZX_STATE_MISSING;
    else posHint.textContent = !f.intra
      ? (gst.inter_ready ? 'Another state: IGST is claimed.' : 'Ask Accounts to set up the Input IGST account first.')
      : (gst.intra_ready ? 'Your own state: CGST and SGST are claimed.' : 'Ask Accounts to set up the Input CGST and Input SGST accounts first.');
  }
}
document.addEventListener('click', async e => {
  const b = e.target.closest && e.target.closest('#moneyEntryForm [data-zx]');
  if (!b || !state.moneyEntry) return;
  const m = state.moneyEntry, v = m.values = Object.fromEntries(new FormData(b.form || document.querySelector('#moneyEntryForm')));
  const action = b.dataset.zx;
  if (action === 'itemize') {
    m.items = [{account: v.expense_account_id || '', desc: '', amount: v.amount || '', tax: v.tax_bps || '0'}, {account: '', desc: '', amount: '', tax: v.tax_bps || '0'}];
    m.single = {...v};               // travel details and the rest of the single-line form, for Back to a single account
    v.itemize = '1';
    render();
    document.querySelector('#moneyEntryForm [data-i="0"] [data-k="account"]')?.focus();
    return;
  } else if (action === 'add-item') {
    if ((m.items || []).length < 10) m.items.push({account: '', desc: '', amount: '', tax: '0'});
    render();
    const lastIdx = (m.items || []).length - 1;
    document.querySelector(`#moneyEntryForm [data-i="${lastIdx}"] [data-k="account"]`)?.focus();
    return;
  } else if (action === 'remove-item') {
    if ((m.items || []).length > 1) m.items.splice(Number(b.dataset.i), 1);
    moneyRenderKeepFocus(b);
    return;
  } else if (action === 'single') {
    const extraHasData = (m.items || []).slice(1).some(it => it.account || String(it.amount || '').trim() || String(it.desc || '').trim());
    if (extraHasData && typeof askConfirm === 'function') {
      const ok = await askConfirm('Switching back to a single account will discard lines 2 and onward. Continue?');
      if (!ok) return;
    }
    const first = (m.items || [])[0] || {};
    v.expense_account_id = first.account || ''; v.amount = first.amount || ''; v.tax_bps = first.tax || '0';
    for (const [key, was] of Object.entries(m.single || {})) if (!(key in v)) v[key] = was;      // kilometres, rate and category come back
    delete v.itemize; m.items = null; m.single = null;
    render();
    document.querySelector('#zx-expense_account_id')?.focus();
    return;
  }
  render();
});
document.addEventListener('input', e => {
  const f = e.target.closest && e.target.closest('#moneyEntryForm .zx-item-field');
  if (f && state.moneyEntry) {
    const i = Number(f.closest('[data-i]').dataset.i);
    state.moneyEntry.items[i][f.dataset.k] = f.value;
  }
  const form = e.target.closest && e.target.closest('#moneyEntryForm');
  if (form && state.moneyEntry && (f || ['amount', 'tax_mode', 'place_of_supply'].includes(e.target.name))) zxRefreshTotals(form);
});
document.addEventListener('change', e => {
  const form = e.target.closest && e.target.closest('#moneyEntryForm');
  if (!form || !state.moneyEntry) return;
  const f = e.target.closest('.zx-item-field');
  if (f) {
    state.moneyEntry.items[Number(f.closest('[data-i]').dataset.i)][f.dataset.k] = f.value;
    if (f.dataset.k === 'tax') {                      // a line with GST shows the GST rows: draw the page again
      state.moneyEntry.values = Object.fromEntries(new FormData(form));
      moneyRenderKeepFocus(f);
    } else zxRefreshTotals(form);
  } else if (['tax_mode', 'place_of_supply'].includes(e.target.name)) {
    state.moneyEntry.values = Object.fromEntries(new FormData(form));
    zxRefreshTotals(form);
  }
});
