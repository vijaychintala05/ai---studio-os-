'use strict';
/* Money -> Tax rules: the dated rules the books use (rates, thresholds, codes), what applies on a given date, and
   drafts to add or retire a rule. The app does not decide what a rule means; the accountant does. Loaded after gapkit.js. */

const TR_KINDS = [['rate', 'Rate'], ['threshold', 'Threshold'], ['section_alias', 'Section name'], ['code', 'Code'], ['category', 'Category']];
const trKindName = k => (TR_KINDS.find(x => x[0] === k) || [0, k])[1];
function trFormatEntry(k, x) {
  if (typeof x === 'number' && /_bps$/i.test(k)) return `${k.replace(/_bps$/i, '')}: ${(x / 100).toFixed(2).replace(/\.00$/, '')}%`;
  if (typeof x === 'number' && /_paise$/i.test(k)) return `${k.replace(/_paise$/i, '')}: ₹${(x / 100).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`;
  return `${k} = ${typeof x === 'object' ? JSON.stringify(x) : x}`;
}
const trValueText = v => Object.entries(v || {}).map(([k, x]) => trFormatEntry(k, x)).join('; ');

/* "name = value" lines. Whole numbers stay numbers; decimals are refused so nothing is rounded silently. */
function trParseValue(text) {
  const out = {};
  for (const line of String(text || '').split('\n').map(l => l.trim()).filter(Boolean)) {
    const at = line.indexOf('=');
    if (at < 1) throw new Error(`Write each line as name = value (got "${line}").`);
    const key = line.slice(0, at).trim(), raw = line.slice(at + 1).trim();
    if (!raw) throw new Error(`"${key}" has no value.`);
    if (/^-?\d+\.\d+$/.test(raw)) throw new Error(`Use whole numbers for "${key}": rates in basis points (18% is 1800), money in paise.`);
    out[key] = /^-?\d{1,15}$/.test(raw) ? Number(raw) : raw;
  }
  if (!Object.keys(out).length) throw new Error('Give at least one value.');
  return out;
}

function trView() {
  const title = 'Tax rules';
  const sub = 'Dated rules used for tax. A new rule starts on its date; older entries keep the rule that applied then.';
  const rules = gkGet('tr:rules', () => api('/api/tax-rules'));
  let list = gkWait(rules);
  const mayChange = ['admin', 'accounts'].includes(state.user?.role);
  if (Array.isArray(rules)) {
    list = gkTable(['Kind', 'Rule', 'Applies to', 'Value', 'From', ''], rules.map(r => [esc(trKindName(r.kind)), esc(r.key), esc(r.scope || 'Everyone'),
      esc(trValueText(r.value)), esc(r.effective_from), mayChange ? gkButton('retire', 'Retire', `data-id="${Number(r.id)}"`) : '']), 'No tax rule has been recorded yet.');
  }
  const today = (typeof localTodayIso === 'function' ? localTodayIso() : new Date().toLocaleDateString('en-CA'));   // never the UTC day
  const ruleKeys = Array.isArray(rules) ? [...new Set(rules.map(r => r.key).filter(Boolean))].sort() : [];
  const keyDatalist = `<datalist id="trRuleKeys">${ruleKeys.map(k => `<option value="${esc(k)}">`).join('')}</datalist>`;
  const found = state.gk.ui.trFound;
  const answer = found === undefined ? '' : found === null ? '<div class="money-result-box"><p class="muted">No rule applies for that name and date.</p></div>'
    : `<div class="money-result-box"><p>Applies: <strong>${esc(trValueText(found.value))}</strong> from ${esc(found.effective_from)}${found.scope ? ' for ' + esc(found.scope) : ''}.</p></div>`;
  const ask = keyDatalist + gkForm('resolve', gkSelect('Kind', 'kind', TR_KINDS, 'rate') + gkInput('Rule name', 'key', 'required maxlength="60" list="trRuleKeys" placeholder="e.g. gst_design or tds_194c"') +
    gkInput('Date', 'on_date', 'required', 'date', today) + gkInput('For (optional, like vendor:12)', 'scope', 'maxlength="60"'), 'Show what applies') + answer;
  const add = mayChange ? gkPanel('Add a rule', 'Enter a normal percentage or rupee threshold (or use Advanced key=value lines below).',
    gkForm('add', gkSelect('Kind', 'kind', TR_KINDS, 'rate') + gkInput('Rule name (lower case)', 'key', 'required pattern="[a-z][a-z0-9_]{1,59}" list="trRuleKeys" placeholder="e.g. tds_194c_company"') +
      gkInput('For (empty = everyone, or like vendor:12)', 'scope', 'maxlength="60"') +
      gkInput('Rate (%) — optional quick entry', 'rate_pct', 'inputmode="decimal" placeholder="e.g. 18 or 2.5"') +
      gkInput('Threshold (₹) — optional quick entry', 'threshold_rs', 'inputmode="decimal" placeholder="e.g. 30000"') +
      '<label class="g-field"><span>Advanced values (optional, one "name = value" per line)</span><textarea class="form-input" name="value" rows="3" placeholder="rate_bps = 1800"></textarea></label>' +
      gkInput('Applies from', 'effective_from', 'required', 'date', today), 'Draft new rule')) : '';
  return head(title, sub) + gkSections('trSection', [
    ['current', 'Current rules', () => gkPanel('Current rules', '', list)],
    ['applies', 'What applies on a date', () => gkPanel('What applies on a date', 'Check before entering a bill or invoice.', ask)],
    mayChange && ['add', 'Add a rule', () => add],
  ]);
}

const trPropose = (kind, data) => gkDraft('/api/tax-rules/propose', {kind, data});

gkScreen('taxrules', {
  title: 'Tax rules', roles: ['admin', 'accounts'], view: trView,
  click: {retire: async el => { if (await askConfirm('Draft retiring this tax rule? It stays in force until approved.', 'Draft retirement')) await trPropose('tax_rule_retire', {rule_id: Number(el.dataset.id)}); }},
  submit: {
    resolve: async form => {
      const v = gkValues(form);
      state.gk.ui.trFound = undefined;
      const qs = new URLSearchParams({kind: v.kind, key: v.key, on_date: v.on_date, scope: v.scope || ''});
      state.gk.ui.trFound = (await api(`/api/tax-rules/resolve?${qs}`)).rule;
    },
    add: async form => {
      const v = gkValues(form);
      const val = String(v.value || '').trim() ? trParseValue(v.value) : {};
      const pct = String(v.rate_pct || '').trim();
      if (pct) {
        const bps = Math.round(Number(pct) * 100);
        if (!Number.isFinite(bps) || bps < 0 || bps > 10000) throw new Error('Enter a valid rate percentage (0 to 100).');
        val.rate_bps = bps;
      }
      const thr = String(v.threshold_rs || '').trim();
      if (thr) {
        const paise = typeof bkParsePaise === 'function' ? bkParsePaise(thr) : Math.round(Number(thr.replace(/,/g, '')) * 100);
        if (!Number.isFinite(paise) || paise < 0) throw new Error('Enter a valid threshold amount in rupees.');
        val.threshold_paise = paise;
      }
      if (!Object.keys(val).length) throw new Error('Enter a rate %, a threshold ₹, or at least one key = value line.');
      await trPropose('tax_rule_add', {kind: v.kind, key: v.key, scope: v.scope || '', value: val, effective_from: v.effective_from});
      gkForget('tr:');
    },
  },
});
