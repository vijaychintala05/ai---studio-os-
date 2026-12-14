'use strict';
/* Chart of accounts: change an account as a change request (POST /api/books/accounts/update). The form has the same
   fields as making an account (account_fields.js), filled in with what the chosen account holds now, and only what was
   changed is sent. Loaded after chart.js and gapkit.js. */

function aeRows(nodes, out = []) {
  for (const n of nodes || []) { out.push(n); aeRows(n.children, out); }
  return out;
}

function aeAccounts() {
  return aeRows(state.coa?.chart?.tree || state.coa?.chart?.accounts || []).filter(a => a.id);
}

function aeFieldsFor(account) {
  const parents = aeAccounts().filter(a => a.active !== false)
    .map(a => ({id: a.id, nature: a.nature, label: `${a.name}${a.account_type_label ? ` [${a.account_type_label}]` : ''}`}));
  return accountEditFieldsHtml(account, {types: state.coa?.chart?.account_types || [], parents});
}

function aePanel() {
  const c = state.coa;
  if (!c?.entity || !['admin', 'manager', 'accounts'].includes(state.user?.role)) return '';
  const list = aeAccounts();
  if (!list.length) return '';
  return gkPanel('Change an account', 'The change waits for approval; past entries are not rewritten. Only what you change is sent.',
    gkForm('account', gkSelect('Account', 'account_id', list.map(a => [a.id, `${a.code || ''} ${a.name}`.trim()]), list[0].id, 'data-ae-account') +
      `<div class="g-form" data-ae-fields>${aeFieldsFor(list[0])}</div>` +
      gkInput('Why', 'why', 'required maxlength="400"'), 'Draft account change'));
}

Object.assign(GK_SCREENS._any.submit, {
  account: async form => {
    const v = gkValues(form);
    const account = aeAccounts().find(a => Number(a.id) === Number(v.account_id));
    if (!account) throw new Error('Choose an account to change.');
    const changes = accountEditChanges(account, v);
    if (!Object.keys(changes).length) throw new Error('Nothing is changed yet. Change a field first.');
    await gkDraft('/api/books/accounts/update', {entity_id: state.coa.entity.id, account_id: Number(account.id),
      ...changes, why: v.why, request_key: gkKey()}, 'Account change drafted');
  },
});

/* Choosing another account fills the form with what that account holds. */
document.addEventListener('change', e => {
  if (!e.target?.matches?.('[data-ae-account]')) return;
  const box = e.target.closest('form')?.querySelector('[data-ae-fields]');
  const account = aeAccounts().find(a => Number(a.id) === Number(e.target.value));
  if (box && account) box.innerHTML = aeFieldsFor(account);
});

const _aeRender = render;
render = function () {
  _aeRender();
  if (state.view !== 'chart' || state.moneyEntry) return;
  const main = $('mainContent');
  const panel = aePanel();
  if (panel && main?.insertAdjacentHTML) main.insertAdjacentHTML('beforeend', panel);
};
