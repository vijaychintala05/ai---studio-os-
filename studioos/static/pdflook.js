'use strict';
/* Settings -> Document look (Admin only): the logo, brand colour and company details printed on every PDF, and one
   sample of each PDF layout. The look is a display preference, saved by PUT /api/settings/pdf-branding with an audit
   entry; it never changes a business record. Loaded after gapkit.js. */

const PL_URL = '/api/settings/pdf-branding';

/* What the form shows: unsaved edits (kept while a picture is read) over what the server has. */
function plDraft(saved) {
  return {...saved, ...(state.gk.ui.plDraft || {})};
}

function plLogo(draft) {
  const raw = draft.logo_png_base64;
  return raw
    ? `<img class="pl-logo" alt="Your logo" src="data:image/png;base64,${esc(raw)}">`
    : '<p class="muted">No logo yet. PDFs show your company name instead.</p>';
}

function plView() {
  const title = 'Document look';
  const sub = 'The logo, colour and company details on your invoices, bills, purchase orders, vouchers and statements.';
  const saved = gkGet('pl:brand', () => api(PL_URL));
  if (!saved || saved.gkError) return head(title, sub) + gkWait(saved);
  const d = plDraft(saved);
  const form = `<form class="g-form" data-gk-submit="save">` +
    `<div class="pl-logo-row">${plLogo(d)}<div>` +
    `<label class="g-field"><span>Logo (PNG or JPG, under 300 KB)</span><input class="form-input" type="file" name="logo_file" accept="image/png,image/jpeg" data-gk-change="logo"></label>` +
    (d.logo_png_base64 ? gkButton('remove-logo', 'Remove logo') : '') + `</div></div>` +
    `<label class="g-field"><span>Brand colour</span><input class="form-input pl-colour" type="color" name="colour" value="${esc(d.colour)}" aria-describedby="plColourHex"></label>` +
    `<p class="muted" id="plColourHex">${esc(d.colour)}. Used for headings, table headers and the top band. Light colours automatically get dark text.</p>` +
    gkInput('Name to print (leave blank to use the company name)', 'display_name', 'maxlength="120"', 'text', d.display_name) +
    gkInput('Address', 'address', 'maxlength="300"', 'text', d.address) +
    gkInput('Phone or email', 'contact', 'maxlength="160"', 'text', d.contact) +
    gkInput('Footer line (printed at the bottom of every page)', 'footer', 'maxlength="200"', 'text', d.footer) +
    gkInput('Bank details (printed under "How to pay" on invoices, statements and receipts)', 'bank_details', 'maxlength="300"', 'text', d.bank_details) +
    `<fieldset class="pl-designs"><legend>Design for each document</legend><p class="muted">Design A is the default. Design B is an alternate look for the same document. The payment voucher and the remittance advice have one design each.</p>` +
    saved.documents.filter(doc => doc.designs > 1).map(doc => gkSelect(doc.label, `design_${doc.key}`, [['a', 'Design A'], ['b', 'Design B']], (d.designs || {})[doc.key] || doc.design)).join('') + `</fieldset>` +
    `<fieldset class="pl-styles"><legend>Layout style for each document</legend><p class="muted">Standard is roomy. Compact fits more on a page, which suits long bills and statements.</p>` +
    saved.documents.map(doc => gkSelect(doc.label, `style_${doc.key}`, [['standard', 'Standard'], ['compact', 'Compact']], (d.styles || {})[doc.key] || doc.style)).join('') + `</fieldset>` +
    `<label class="checkbox-row"><input type="checkbox" name="show_payments_default"${d.show_payments_default ? ' checked' : ''}> <span>Show payment history on bill and invoice PDFs by default (you can still switch it on or off for each PDF)</span></label>` +
    `<div><button type="submit" class="btn btn-primary btn-sm">Save look</button></div></form>`;
  const rows = saved.documents.map(doc => {
    const sample = key => `/api/settings/pdf-branding/preview.pdf?doc=${encodeURIComponent(key)}`;
    const other = doc.designs > 1
      ? ` <a class="btn btn-secondary btn-sm" href="${sample(doc.key)}&design=${(((d.designs || {})[doc.key] || doc.design) === 'a') ? 'b' : 'a'}" target="_blank" rel="noopener">Sample of the other design</a>` : '';
    const withPay = ['sales_invoice', 'supplier_bill'].includes(doc.key)
      ? ` <a class="btn btn-secondary btn-sm" href="${sample(doc.key)}&payments=true" target="_blank" rel="noopener">Sample with payments</a>` : '';
    return [`<strong>${esc(doc.label)}</strong><div class="muted">${esc(doc.about)}</div>`,
      `<a class="btn btn-secondary btn-sm" href="${sample(doc.key)}" target="_blank" rel="noopener">Sample</a>${other}${withPay}`];
  });
  return head(title, sub) +
    gkPanel('Logo and colour', 'Save, then open a sample below to see it. Samples use made-up names and amounts.', form) +
    gkPanel('Your PDF layouts', 'Each job has its own layout.', gkTable(['Document', 'Preview'], rows, 'No layouts.'));
}

/* Remember what is typed so far, then read the chosen picture as text the server can check. */
function plRemember(form) {
  const v = gkValues(form);
  state.gk.ui.plDraft = {...(state.gk.ui.plDraft || {}), display_name: v.display_name, address: v.address,
    contact: v.contact, footer: v.footer, bank_details: v.bank_details, colour: v.colour, show_payments_default: form.elements.show_payments_default.checked,
    styles: Object.fromEntries(Object.keys(v).filter(k => k.startsWith('style_')).map(k => [k.slice(6), v[k]])),
    designs: Object.fromEntries(Object.keys(v).filter(k => k.startsWith('design_')).map(k => [k.slice(7), v[k]]))};
}

async function plPickLogo(input) {
  plRemember(input.form);
  const file = input.files && input.files[0];
  if (!file) return;
  if (file.size > 300000) { notify('That picture is over 300 KB. Please choose a smaller one.', true); input.value = ''; return; }
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('The picture could not be read.'));
    reader.readAsDataURL(file);
  });
  state.gk.ui.plDraft.logo_png_base64 = url.split(',')[1] || '';
  state.gk.ui.plLogoChanged = true;
}

async function plSave(form) {
  plRemember(form);
  const d = state.gk.ui.plDraft;
  const body = {display_name: d.display_name, address: d.address, contact: d.contact, footer: d.footer,
    bank_details: d.bank_details, colour: d.colour, show_payments_default: d.show_payments_default, styles: d.styles, designs: d.designs};
  if (state.gk.ui.plLogoChanged) body.logo_png_base64 = d.logo_png_base64 || '';
  await api(PL_URL, {method: 'PUT', body: JSON.stringify(body)});
  state.gk.ui.plDraft = null;
  state.gk.ui.plLogoChanged = false;
  gkForget('pl:');
  notify('Saved. New PDFs will use this look.');
}

gkScreen('pdflook', {
  title: 'Document look', roles: ['admin'], view: plView,
  change: {logo: plPickLogo},
  click: {'remove-logo': el => { plRemember(el.form); state.gk.ui.plDraft.logo_png_base64 = ''; state.gk.ui.plLogoChanged = true; }},
  submit: {save: plSave},
});
