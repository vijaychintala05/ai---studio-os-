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
  const mime = draft.logo_mime || 'image/png';
  return raw
    ? `<img class="pl-logo" alt="Your logo" src="data:${esc(mime)};base64,${esc(raw)}">`
    : '<p class="muted">No logo yet. PDFs show your name instead.</p>';
}

function plView() {
  const title = 'Document look';
  const sub = 'The logo, colour and details printed on every PDF.';
  const saved = gkGet('pl:brand', () => api(PL_URL));
  if (!saved || saved.gkError) return head(title, sub) + gkWait(saved);
  const d = plDraft(saved);
  const hasUnsaved = Boolean(state.gk.ui.plDraft || state.gk.ui.plLogoChanged);
  const active = state.gk.ui.plSection || 'brand';
  const tabs = [['brand','Branding'], ['templates','Templates'], ['payment','Payments']];
  const fields = `<div class="pl-logo-row">${plLogo(d)}<div>` +
    `<label class="g-field"><span>Logo (PNG or JPG, under 300 KB)</span><input class="form-input" type="file" name="logo_file" accept="image/png,image/jpeg" data-gk-change="logo"></label>` +
    (d.logo_png_base64 ? gkButton('remove-logo', 'Remove logo') : '') + `</div></div>` +
    `<label class="g-field"><span>Brand colour</span><div class="row-actions"><input class="form-input pl-colour" type="color" name="colour" value="${esc(d.colour)}" aria-describedby="plColourHex"><input class="form-input" type="text" name="colour_hex" required value="${esc(d.colour)}" maxlength="7" pattern="^#[0-9a-fA-F]{6}$" aria-label="Brand colour hex code"></div></label>` +
    `<p class="muted" id="plColourHex">${esc(d.colour)}. Used for headings, table headers and the top band. Light colours automatically get dark text.</p>` +
    gkInput('Name to print (leave blank to use the company name)', 'display_name', 'maxlength="120"', 'text', d.display_name) +
    `<label class="g-field"><span>Address</span><textarea class="form-input" name="address" rows="3" maxlength="300">${esc(d.address || '')}</textarea></label>` +
    gkInput('Phone or email', 'contact', 'maxlength="160"', 'text', d.contact) +
    gkInput('Footer line (printed at the bottom of every page)', 'footer', 'maxlength="200"', 'text', d.footer);
  const payment = `<label class="g-field"><span>Bank details (printed under "How to pay" on invoices, statements and receipts)</span><textarea class="form-input" name="bank_details" rows="3" maxlength="300">${esc(d.bank_details || '')}</textarea></label>` +
    gkInput('UPI ID (unpaid invoices print a QR code for the amount due)', 'upi_id', 'maxlength="120" placeholder="name@bank"', 'text', d.upi_id) +
    gkInput('Pay link from your payment company (printed on unpaid invoices)', 'pay_link', 'maxlength="200" placeholder="https://"', 'url', d.pay_link) +
    `<label class="checkbox-row"><input type="checkbox" name="show_payments_default"${d.show_payments_default ? ' checked' : ''}> <span>Show payment history on bill and invoice PDFs by default (you can still switch it on or off for each PDF)</span></label>`;
  const templates = saved.documents.map(doc => {
    const key = esc(doc.key);
    const design = doc.designs > 1
      ? gkSelect('Design', 'design_' + key, [['a','Design A'],['b','Design B']], d.designs?.[doc.key] || doc.design)
      : '<span class="muted">Single design</span>';
    const style = gkSelect('Spacing', 'style_' + key, [['standard','Standard'],['compact','Compact']], d.styles?.[doc.key] || doc.style);
    const sample = '/api/settings/pdf-branding/preview.pdf?doc=' + encodeURIComponent(doc.key);
    const withPay = ['sales_invoice','supplier_bill'].includes(doc.key)
      ? `<a href="${sample}&payments=true" target="_blank" rel="noopener">Sample with payments</a>` : '';
    return `<article class="pl-template"><div><h3>${esc(doc.label)}</h3><p>${esc(doc.about)}</p>
      <details><summary>Saved samples</summary><a href="${sample}" target="_blank" rel="noopener">Saved PDF</a> ${withPay}</details></div>
      ${design}${style}<button type="button" class="btn btn-secondary btn-sm" data-pl-preview="${key}">Preview</button>
      <div class="pl-result" role="status"></div></article>`;
  }).join('');
  return head(title, sub) + `<form class="pl-editor" data-gk-submit="save">
    <div class="pl-toolbar"><div class="sense-filter-bar">${tabs.map(([key,label]) =>
      `<button type="button" class="sense-filter-pill${key === active ? ' active' : ''}" data-pl-section="${key}" aria-pressed="${key === active}">${label}</button>`).join('')}</div>
      <div class="row-actions"><span role="status" data-pl-dirty>${hasUnsaved ? 'Unsaved changes' : ''}</span>
      <button type="submit" class="btn btn-primary btn-sm">Save look</button></div></div>
    <div data-pl-panel="brand"${active === 'brand' ? '' : ' hidden'}>${gkPanel('Logo and colour', 'These details appear across your PDFs.', '<div class="pl-brand">' + fields + '</div>')}</div>
    <div data-pl-panel="templates"${active === 'templates' ? '' : ' hidden'}>${gkPanel('Your PDF layouts',
      'Preview unsaved changes with fictional data. Compact spacing fits more rows on each page.', templates)}</div>
    <div data-pl-panel="payment"${active === 'payment' ? '' : ' hidden'}>${gkPanel('Payment details',
      'Choose what clients see on their documents.', '<div class="pl-payment">' + payment + '</div>')}</div>
    </form>`;

}

/* Remember what is typed so far, then read the chosen picture as text the server can check. */
function plRemember(form) {
  const v = gkValues(form);
  state.gk.ui.plDraft = {...(state.gk.ui.plDraft || {}), display_name: v.display_name, address: v.address,
    contact: v.contact, footer: v.footer, bank_details: v.bank_details, upi_id: v.upi_id, pay_link: v.pay_link, colour: v.colour, show_payments_default: form.elements.show_payments_default.checked,
    styles: Object.fromEntries(Object.keys(v).filter(k => k.startsWith('style_')).map(k => [k.slice(6), v[k]])),
    designs: Object.fromEntries(Object.keys(v).filter(k => k.startsWith('design_')).map(k => [k.slice(7), v[k]]))};
}

async function plPickLogo(input) {
  plRemember(input.form);
  const file = input.files && input.files[0];
  if (!file) return;
  if (!['image/png', 'image/jpeg'].includes(file.type)) {
    notify('Please choose a PNG or JPG image for the logo.', true);
    input.value = '';
    return;
  }
  if (file.size > 300000) { notify('That picture is over 300 KB. Choose one under 300 KB.', true); input.value = ''; return; }
  const url = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('The picture could not be read.'));
    reader.readAsDataURL(file);
  });
  state.gk.ui.plDraft.logo_png_base64 = url.split(',')[1] || '';
  state.gk.ui.plDraft.logo_mime = file.type || 'image/png';
  state.gk.ui.plLogoChanged = true;
}

function plSyncColour(input, fromHex) {
  const form = input.form;
  if (!form) return;
  const val = String(input.value || '').trim();
  if (fromHex && !/^#[0-9a-fA-F]{6}$/.test(val)) return;
  if (fromHex && form.elements.colour) form.elements.colour.value = val;
  if (!fromHex && form.elements.colour_hex) form.elements.colour_hex.value = val;
  const hint = document.getElementById('plColourHex');
  if (hint) hint.textContent = `${val}. Used for headings and the top band.`;
  plRemember(form);
}

function plBody(form) {
  plRemember(form);
  const d = state.gk.ui.plDraft;
  const body = {display_name: d.display_name, address: d.address, contact: d.contact, footer: d.footer,
    bank_details: d.bank_details, upi_id: d.upi_id, pay_link: d.pay_link, colour: d.colour, show_payments_default: d.show_payments_default, styles: d.styles, designs: d.designs};
  if (state.gk.ui.plLogoChanged) body.logo_png_base64 = d.logo_png_base64 || '';
  return body;
}

async function plSave(form) {
  const body = plBody(form);
  await api(PL_URL, {method: 'PUT', body: JSON.stringify(body)});
  state.gk.ui.plDraft = null;
  state.gk.ui.plLogoChanged = false;
  gkForget('pl:');
  notify('Saved. New PDFs will use this look.');
}

function plClearSample(form) {
  for (const box of form.querySelectorAll('.pl-result:not(:empty)')) {
    const url = box.querySelector('a')?.href;
    if (url) URL.revokeObjectURL(url);
    box.replaceChildren();
  }
}

document.addEventListener('input', event => {
  const form = event.target.closest('.pl-editor');
  if (!form) return;
  plClearSample(form);
  form.querySelector('[data-pl-dirty]').textContent = 'Unsaved changes';
  if (['colour','colour_hex'].includes(event.target.name)) plSyncColour(event.target, event.target.name === 'colour_hex');
  else plRemember(form);
});

document.addEventListener('click', async event => {
  const button = event.target.closest('[data-pl-section],[data-pl-preview]');
  if (!button) return;
  const form = button.form;
  const section = button.dataset.plSection;
  if (section) {
    if (!form.reportValidity()) return;
    state.gk.ui.plSection = section;
    for (const tab of form.querySelectorAll('[data-pl-section]')) {
      tab.classList.toggle('active', tab === button);
      tab.setAttribute('aria-pressed', String(tab === button));
    }
    for (const panel of form.querySelectorAll('[data-pl-panel]')) panel.hidden = panel.dataset.plPanel !== section;
    navRefresh();
    return;
  }
  if (!form.reportValidity()) return;
  plClearSample(form);
  const result = button.parentElement.querySelector('.pl-result');
  const loading = document.createTextNode('Preparing sample…');
  result.append(loading);
  const key = button.dataset.plPreview;
  try {
    const blob = await api(PL_URL + '/preview.pdf?doc=' + encodeURIComponent(key),
      {method:'POST', body:JSON.stringify(plBody(form)), responseType:'pdf'});
    if (!loading.isConnected) return;
    const url = URL.createObjectURL(blob);
    result.innerHTML = `<a class="btn btn-primary btn-sm" href="${esc(url)}" target="_blank" rel="noopener">Open sample PDF</a>
      <a class="btn btn-secondary btn-sm" href="${esc(url)}" download="sample-${esc(key)}.pdf">Download sample</a>`;
    setTimeout(() => {
      URL.revokeObjectURL(url);
      if (result.querySelector('a')?.href === url) result.textContent = 'Sample expired. Select Preview to refresh.';
    }, 300000);
  } catch (error) {
    if (loading.isConnected) result.textContent = error.message;
  }
});

gkScreen('pdflook', {
  title: 'Document look', roles: ['admin'], view: plView,
  change: {logo: plPickLogo},
  click: {'remove-logo': el => { plRemember(el.form); state.gk.ui.plDraft.logo_png_base64 = ''; state.gk.ui.plLogoChanged = true; }},
  submit: {save: plSave},
});
