'use strict';
const usd = n => { const v = Number(n); return Number.isFinite(v) ? esc(v > 0 && v < 0.01 ? 'less than 0.01' : v.toFixed(2)) : esc(n); };   // dollars as people write them
const AI_PROVIDER_WORDS = {openai: 'OpenAI', claude: 'Anthropic Claude', gemini: 'Google Gemini', recorded: 'Saved answers (tests only)'};
/* StudioOS v0.11.0 "AI reader" settings (Admin only): the master switch (OFF by default), provider,
   model, monthly spending cap and prices, privacy masking (ON by default), recent model calls, and
   suggestions for other names learnt from corrections. Keys are never typed here.
   Loaded after app.js and graph.js. */

Object.assign(state, {ai: {view: null, calls: null, sugg: null, saving: false, loading: false, failed: ''}});

const aiApi = (path, method, body) => api(path, body ? {method, body: JSON.stringify(body)} : undefined);

async function aiLoad() {
  const a = state.ai;
  [a.view, a.calls, a.sugg] = await Promise.all([aiApi('/api/ai/settings'), aiApi('/api/ai/calls?limit=30'),
    aiApi('/api/ai/alias-suggestions')]);
}

/* However the screen is opened (menu, search, Back, a reload), it loads itself once. */
function aiEnsureLoaded() {
  const a = state.ai;
  if (a.view || a.loading || a.failed) return;
  a.loading = true;
  aiLoad().then(() => { a.loading = false; if (state.view === 'aireader') render(); })
    .catch(err => { a.loading = false; a.failed = err.message || 'Could not load the AI settings.'; if (state.view === 'aireader') render(); });
}

const AI_OUTCOME = {
  ok: 'Used',
  blocked_cap: 'Monthly cap reached',
  blocked_off: 'AI is off',
  blocked_no_key: 'No server key',
  blocked_unpriced: 'Prices not set',
  invalid: 'Invalid reply',
  error: 'Provider error',
  timeout: 'Timed out',
};

function aiLatency(ms) {
  const n = Number(ms || 0);
  if (!Number.isFinite(n) || n <= 0) return '—';
  return n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${(n / 1000).toFixed(2)} s`;
}

function aiStatusLine(st) {
  if (st.on) return `<span class="ai-pill ai-on">AI is ON</span> ${esc(st.provider)} · ${esc(st.model)}`;
  const why = [];
  if (!st.admin_switch) why.push('the switch below is off');
  if (!st.server_switch) why.push('live AI is turned off in server configuration');
  return `<span class="ai-pill ai-off">AI is OFF</span> The offline reader is used (${esc(why.join(' and ') || 'not ready')}).`;
}

function aiView() {
  const a = state.ai;
  if (!isAdmin()) return head('AI reader', 'Only the Admin can change AI settings.');
  if (!a.view && a.failed) return head('AI reader', 'Could not load the AI settings.') +
    `<div class="empty"><strong>${esc(a.failed)}</strong><p>Check the connection, then try again.</p><button class="btn" type="button" data-ai-retry>Try again</button></div>`;
  if (!a.view) { aiEnsureLoaded(); return head('AI reader', 'Loading…') + '<div class="loading">Loading…</div>'; }
  const s = a.view.settings, st = a.view.status;
  const opt = (v, l, cur) => `<option value="${esc(v)}" ${v === cur ? 'selected' : ''}>${esc(l)}</option>`;
  const calls = (a.calls?.calls || []);
  const sugg = (a.sugg?.suggestions || []);
  return head('AI reader', 'How chat messages become draft records. AI only reads; every draft still needs approval.') + `
  <section class="panel"><div class="panel-head"><div><div class="panel-title">Status</div><div class="panel-sub" id="aiStatus">${aiStatusLine(st)}</div></div></div>
    <div class="ai-stats">
      <div class="ai-stat"><span>This month (${esc(dayText(st.month + '-01').replace(/^\d+ /, ''))})</span><strong>$${usd(st.spent_usd)}</strong><small>of $${usd(st.cap_usd)} cap · estimated</small></div>
      <div class="ai-stat"><span>Key on the server</span><strong>${st.key_present ? 'Present' : 'Not set'}</strong><small>${esc(a.view.keys_note)}</small></div>
      <div class="ai-stat"><span>Prices entered</span><strong>${st.priced ? 'Yes' : 'No'}</strong><small>Needed to keep to the cap</small></div>
    </div></section>
  <section class="panel"><div class="panel-head"><div><div class="panel-title">Settings</div><div class="panel-sub">Saved for everyone. Changes are recorded in the Activity Log.</div></div></div>
    <form id="aiForm" class="ai-form">
      <label class="ai-switch"><input type="checkbox" name="enabled" ${s.enabled ? 'checked' : ''}> <span>Use an AI model to read chat messages</span></label>
      <label class="ai-switch"><input type="checkbox" name="masking" ${s.masking ? 'checked' : ''}> <span>Hide client names, phone numbers, e-mails and amounts from the AI (recommended)</span></label>
      <label class="ai-switch"><input type="checkbox" name="few_shot" ${s.few_shot ? 'checked' : ''}> <span>Show the AI a few earlier corrections as examples</span></label>
      <fieldset class="form-section"><legend>Model</legend><div class="form-section-body"><div class="ai-grid">
        <label>Provider<select class="form-input" name="provider">${opt('', 'Choose…', s.provider)}${a.view.providers.map(p => opt(p, AI_PROVIDER_WORDS[p] || p, s.provider)).join('')}</select></label>
        <label>Model name<input class="form-input" name="model" value="${esc(s.model)}" maxlength="100" autocomplete="off" spellcheck="false"></label>
        </div></fieldset><fieldset class="form-section"><legend>Spending limits</legend><div class="form-section-body"><div class="ai-grid">
        <label>Monthly cap (US$)<input class="form-input" name="monthly_cap_usd" value="${esc(s.monthly_cap_usd)}" inputmode="decimal"></label>
        <label>Input price per 1M tokens (US$)<input class="form-input" name="input_usd_per_1m" value="${esc(s.input_usd_per_1m)}" inputmode="decimal"></label>
        <label>Output price per 1M tokens (US$)<input class="form-input" name="output_usd_per_1m" value="${esc(s.output_usd_per_1m)}" inputmode="decimal"></label>
        <label>Longest reply (tokens)<input class="form-input" name="max_output_tokens" value="${Number(s.max_output_tokens)}" inputmode="numeric"></label>
      </div></fieldset>
      <p class="muted">Prices come from the provider's official price page. The cap is checked before every call using the worst case; the provider's invoice is what counts.</p>
      <button class="btn btn-primary" type="submit" id="aiSave" ${a.saving ? 'disabled' : ''}>${a.saving ? 'Saving…' : 'Save settings'}</button>
    </form></section>
  <section class="panel"><div class="panel-head"><div><div class="panel-title">Other names learnt from corrections</div><div class="panel-sub">When people correct the same words to the same choice three times, StudioOS suggests remembering it. Approving opens a change request.</div></div></div>
    ${sugg.length ? `<ul class="ai-sugg">${sugg.map((x, i) => `<li><span>“${esc(x.data.alias)}” means <strong>${esc(x.data.option || ('#' + x.data.target_id))}</strong> <small>(${esc(x.data.kind)}, corrected ${Number(x.times)} times)</small></span>
      <span><button class="btn btn-secondary btn-sm" data-ai="propose" data-i="${i}">Propose</button> <button class="btn btn-secondary btn-sm" data-ai="dismiss" data-i="${i}">Not this</button></span></li>`).join('')}</ul>`
      : '<p class="muted g-pad">No suggestions yet.</p>'}</section>
  <section class="panel"><div class="panel-head"><div><div class="panel-title">Recent AI calls</div><div class="panel-sub">One line per call or refusal. Messages and replies are never kept here.</div></div></div>
    ${calls.length ? `<div class="w-table-wrap"><table class="w-table ai-calls"><thead><tr><th>When</th><th>Outcome</th><th>Model</th><th>Size</th><th>Time</th><th>Cost</th></tr></thead><tbody>${calls.map(c =>
      `<tr><td>${esc((c.at || '').replace('T', ' ').slice(0, 16))}</td><td><span class="ai-out ai-out-${esc(c.outcome)}">${esc(AI_OUTCOME[c.outcome] || String(c.outcome || '').replace(/_/g, ' '))}</span></td><td>${esc(c.model)}</td><td>${Number(c.prompt_tokens)} → ${Number(c.output_tokens)}</td><td>${esc(aiLatency(c.latency_ms))}</td><td>$${esc(c.cost_usd)}</td></tr>`).join('')}</tbody></table></div>`
      : '<p class="muted g-pad">No AI calls yet.</p>'}</section>`;
}

const _aiRender = render;
render = function () {
  if (state.view === 'aireader') {
    document.body.classList.remove('chat-mode');   // v0.11.0: coming from the chat, the page must scroll again
    updateIdentity();
    $('mainContent').innerHTML = aiView();
    $('breadcrumb').textContent = 'AI reader';
    document.querySelectorAll('.nav-link').forEach(b => b.classList.toggle('active', b.dataset.view === state.view));
    return;
  }
  _aiRender();
};

document.addEventListener('click', async e => {
  if (e.target.closest('[data-view="aireader"]') || e.target.closest('[data-ai-retry]')) {
    if (state.ai.loading) return;
    state.ai.view = null; state.ai.failed = '';    // fresh figures each visit; the screen loads itself when drawn
    setTimeout(() => { if (state.view === 'aireader') render(); }, 0);
    return;
  }
  const b = e.target.closest('[data-ai]');
  if (!b) return;
  e.preventDefault();
  const x = (state.ai.sugg?.suggestions || [])[Number(b.dataset.i)];
  if (!x) return;
  try {
    b.disabled = true;
    if (b.dataset.ai === 'propose') {
      const r = await aiApi('/api/universal/proposals', 'POST', {kind: 'metadata_alias', data: x.data,
        evidence: `Corrected ${x.times} times in drafts`});
      notify(`Change request #${r.ticket_id} opened. The other name is used once it is approved.`);
    } else {
      await aiApi('/api/ai/alias-suggestions/dismiss', 'POST', {data: x.data});
      notify('StudioOS will not suggest this again.');
    }
    await aiLoad(); render();
  } catch (err) { b.disabled = false; notify(err.message, true); }
});

document.addEventListener('submit', async e => {
  if (e.target.id !== 'aiForm') return;
  e.preventDefault();
  const f = new FormData(e.target);
  const body = {enabled: f.get('enabled') === 'on', masking: f.get('masking') === 'on', few_shot: f.get('few_shot') === 'on',
    provider: f.get('provider') || '', model: String(f.get('model') || '').trim(),
    monthly_cap_usd: String(f.get('monthly_cap_usd') || '0').trim(), input_usd_per_1m: String(f.get('input_usd_per_1m') || '').trim(),
    output_usd_per_1m: String(f.get('output_usd_per_1m') || '').trim(), max_output_tokens: Number(f.get('max_output_tokens') || 0)};
  const btn = $('aiSave');
  if (state.ai.saving) return;
  state.ai.saving = true;
  if (btn) { btn.disabled = true; btn.textContent = 'Saving…'; }
  try {
    state.ai.view = await aiApi('/api/ai/settings', 'PUT', body);
    state.ai.saving = false;
    notify(state.ai.view.status.on ? 'Saved. AI is on.' : 'Saved. AI is off; the offline reader is used.');
    render();
  } catch (err) {
    state.ai.saving = false;
    if (btn) { btn.disabled = false; btn.textContent = 'Save settings'; }
    notify(err.message, true);
  }
});
