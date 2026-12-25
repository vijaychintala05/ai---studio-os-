"""Records walk: for each kind of record, open its New form and its Edit form in Chromium, list every field of both,
and say where they do not match. Then change one harmless text field on the Edit form, send it, approve the change
request through the API (never by a click), and open Edit again to see whether the new value shows.

Only the made-up firm that run_walk.py seeds is touched. Nothing is deleted, paid, sent or approved by a click:
every click other than the edit form's own Save button is checked against explore.NEVER, and the New forms are
only read, never sent.

Writes records.json (the findings: type, issue, detail, create_shot, edit_shot), records_detail.json (every field
dump, how each form was opened, network and JS errors per type) and shots/records-*.jpg.
"""
import json, re, time
from pathlib import Path

from playwright.sync_api import sync_playwright

from explore import NEVER, OWNER_PASSWORD

BUDGET_SECONDS = 30 * 60

FIELDS_JS = r'''(scope) => {
  const roots = [...document.querySelectorAll(scope)];
  for (const r of roots) for (const d of r.querySelectorAll('details')) d.open = true;   // folded sections count too
  const vis = (el) => { const s = getComputedStyle(el); return el.getClientRects().length > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const clean = (t) => String(t || '').replace(/\s+/g, ' ').trim();
  const words = (node) => { if (!node) return ''; const c = node.cloneNode(true);
    c.querySelectorAll('input, select, textarea, datalist, button, small.muted, .tp-hint').forEach(x => x.remove()); return clean(c.textContent); };
  const labelFor = (el) => {
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) return words(l); }
    const wrap = el.closest('label');
    if (wrap) { const s = wrap.querySelector(':scope > span, :scope > strong'); return s ? clean(s.textContent) : words(wrap); }
    const field = el.closest('.field, .g-field, .zx-row');
    if (field) { const l = field.querySelector('label, .zx-label, span'); if (l) return words(l); }
    const by = el.getAttribute('aria-labelledby'); if (by && document.getElementById(by)) return clean(document.getElementById(by).textContent);
    return clean(el.getAttribute('aria-label') || el.placeholder || '');
  };
  const keyOf = (el) => { if (el.name) return el.name;
    for (const a of el.attributes) if (/^data-[a-z]+-(f|field)$/.test(a.name) && a.value) return a.value;
    return el.id || ''; };
  const out = []; const seen = new Set();
  for (const r of roots) for (const el of r.querySelectorAll('input, select, textarea')) {
    if (seen.has(el)) continue; seen.add(el);
    if (el.type === 'hidden' || el.type === 'submit' || el.type === 'button' || !vis(el)) continue;
    const f = {key: keyOf(el), label: labelFor(el).slice(0, 120), name: el.name || '', id: el.id || '', tag: el.tagName.toLowerCase(),
      type: el.tagName === 'INPUT' ? (el.getAttribute('type') || 'text') : el.tagName.toLowerCase(), required: !!el.required,
      maxlength: el.maxLength > -1 ? el.maxLength : null, minlength: el.minLength > -1 ? el.minLength : null,
      readonly: !!(el.readOnly || el.disabled), placeholder: (el.placeholder || '').slice(0, 80),
      form: el.form ? (el.form.id || el.form.getAttribute('data-gk-submit') || el.form.getAttribute('data-sales-form') || '') : ''};
    if (el.type === 'checkbox' || el.type === 'radio') f.value = el.checked;
    else if (el.type === 'password') f.value = el.value ? '(filled)' : '';
    else f.value = String(el.value).slice(0, 200);
    if (el.tagName === 'SELECT') {
      f.options = [...el.options].slice(0, 80).map(o => clean(o.text).slice(0, 60));
      f.option_count = el.options.length;
      f.selected_text = el.selectedOptions[0] ? clean(el.selectedOptions[0].text).slice(0, 80) : '';
    }
    out.push(f);
  }
  return {fields: out, roots: roots.length,
    title: clean((roots[0] && (roots[0].closest('dialog, .sense-drawer, .panel') || roots[0]).querySelector('h1, h2, h3, .panel-title, #modalTitle, #senseDrawerTitle')?.textContent) || '').slice(0, 120)};
}'''

ALERT_JS = r'''() => [...document.querySelectorAll('.toast, [role=alert], [role=status], .notice.fail, .form-error')]
  .filter(el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden')
  .map(el => el.innerText.replace(/\s+/g, ' ').trim()).filter(Boolean).slice(0, 6)'''


class Stop(Exception):
    """A click the safety list refuses, or a form that never opened."""


class Records:
    def __init__(self, page, url, out):
        self.page, self.url, self.out = page, url.rstrip('/'), out
        self.events, self.responses, self.findings, self.detail, self.n = [], [], [], [], 0
        page.on('pageerror', lambda e: self.events.append(f'JavaScript error: {e}'[:300]))
        page.on('console', lambda m: m.type == 'error' and not m.text.startswith('Failed to load resource') and self.events.append(f'Console: {m.text[:200]}'))
        page.on('response', lambda r: self.responses.append(r))
        page.on('dialog', lambda d: d.dismiss())   # a native confirm is never accepted

    # ------------------------------------------------------------------ browser helpers
    def settle(self, extra=0.3):
        try:
            self.page.wait_for_load_state('networkidle', timeout=5000)
        except Exception:
            pass
        time.sleep(extra)

    def home(self):
        self.page.goto(self.url)
        self.page.wait_for_function('() => typeof state !== "undefined" && state.user && document.querySelector("#mainContent")', timeout=15000)
        self.settle()

    def view(self, name):
        self.page.evaluate('(v) => switchView(v)', name)
        self.settle()

    def call(self, js, arg=None):
        self.page.evaluate(js, arg)
        self.settle()

    def click(self, selector, text=None, allow=False, timeout=8000):
        """Click the first visible match. Unless allow (only the edit form's own Save button), a label the NEVER list
        names is refused."""
        loc = self.page.locator(selector)
        if text:
            loc = loc.filter(has_text=text)
        loc = loc.filter(visible=True).first
        loc.wait_for(state='visible', timeout=timeout)
        label = (loc.inner_text(timeout=2000) or loc.get_attribute('aria-label') or '').strip()
        if not allow and NEVER.search(label):
            raise Stop(f'refused to click {label!r} ({selector})')
        loc.click(timeout=timeout)
        self.settle()
        return label

    def wait(self, scope, timeout=10000):
        try:
            self.page.locator(scope).filter(visible=True).first.wait_for(state='visible', timeout=timeout)
        except Exception as error:
            raise Stop(f'form {scope} did not show: {str(error).splitlines()[0][:150]}')
        self.settle(0.4)

    def shot(self, label):
        self.n += 1
        name = f'records-{self.n:03d}-{re.sub(r"[^a-z0-9]+", "-", label.lower())[:60]}.jpg'
        try:
            self.page.screenshot(path=str(self.out / 'shots' / name), full_page=True, timeout=15000, type='jpeg', quality=55)
        except Exception as error:
            return f'screenshot failed: {str(error)[:100]}'
        return name

    def fields(self, scope):
        return self.page.evaluate(FIELDS_JS, scope)

    def alerts(self):
        try:
            return self.page.evaluate(ALERT_JS)
        except Exception:
            return []

    def csrf(self):
        return next((c['value'] for c in self.page.context.cookies() if c['name'] == 'studioos_csrf'), '')

    def api(self, method, path, data=None):
        r = self.page.request.fetch(self.url + path, method=method, data=data,
                                    headers={'X-CSRF-Token': self.csrf(), 'Content-Type': 'application/json'})
        try:
            body = r.json()
        except Exception:
            body = r.text()[:300]
        if r.status >= 400:
            raise RuntimeError(f'{method} {path}: HTTP {r.status}: {str(body)[:300]}')
        return body

    def approve(self, ticket_id):
        ticket = self.api('GET', f'/api/tickets/{ticket_id}')
        prints = {item['id']: item['review_fingerprint'] for item in ticket.get('items', []) if 'review_fingerprint' in item}
        return self.api('POST', f'/api/tickets/{ticket_id}/approve-and-save', {
            'confirmed': ['duplicate', 'amount'], 'review_fingerprints': prints,
            'note': 'Fictional records walk: approved through the API after the edit form'})

    def take_network(self):
        """Writes (non-GET calls to /api/) and every HTTP error since the last call."""
        writes, errors = [], []
        for r in self.responses:
            try:
                method, path = r.request.method, r.url.split('://', 1)[-1].split('/', 1)[-1][:160]
                if r.status >= 400:
                    errors.append(f'HTTP {r.status} {method} /{path}')
                if method != 'GET' and '/api/' in r.url:
                    entry = {'method': method, 'path': '/' + path, 'status': r.status}
                    try:
                        body = r.json()
                        if isinstance(body, dict):
                            entry.update({k: body[k] for k in ('ticket_id', 'state', 'direct_saved', 'detail') if k in body})
                    except Exception:
                        pass
                    writes.append(entry)
            except Exception:
                continue
        self.responses.clear()
        return writes, errors

    def take_events(self):
        out = self.events[:]
        self.events.clear()
        return out

    def find(self, type_, issue, detail, create_shot='', edit_shot=''):
        self.findings.append({'type': type_, 'issue': issue, 'detail': detail, 'create_shot': create_shot, 'edit_shot': edit_shot})


# ---------------------------------------------------------------------- comparing two forms
def _norm(label):
    return re.sub(r'\s+', ' ', str(label or '').replace('*', '').replace(' ', ' ')).strip().strip(':').lower()


def _loose(label):
    return re.sub(r'\s*\([^)]*\)', '', _norm(label)).strip()


def _empty(value):
    return value is None or value == '' or value == [] or value == {}


def _flat(saved):
    out = {}
    for k, v in (saved or {}).items():
        out[k] = v
        if isinstance(v, dict):
            for sk, sv in v.items():
                out.setdefault(f'{k}_{sk}', sv)
    return out


def _pair(create, edit):
    """Match the fields of two forms: by key (name or data-*-f), then by label without its brackets."""
    pairs, left, right = [], list(create), list(edit)
    for f in list(left):
        g = next((g for g in right if f['key'] and g['key'] == f['key']), None)
        if g:
            pairs.append((f, g, 'key')); left.remove(f); right.remove(g)
    for f in list(left):
        g = next((g for g in right if _loose(f['label']) and _loose(g['label']) == _loose(f['label'])), None)
        if g:
            pairs.append((f, g, 'label')); left.remove(f); right.remove(g)
    return pairs, left, right


def _show(f):
    return f"{f['label'] or '(no label)'} [{f['key'] or f['tag']}]"


def compare(rec, type_, create, edit, saved, aliases, cshot, eshot):
    pairs, only_create, only_edit = _pair(create, edit)
    for f in only_create:
        rec.find(type_, 'field in create missing from edit', _show(f), cshot, eshot)
    for g in only_edit:
        rec.find(type_, 'field in edit missing from create', _show(g), cshot, eshot)
    for f, g, how in pairs:
        what = _show(g)
        if _norm(f['label']) != _norm(g['label']):
            rec.find(type_, 'label differs', f"create {f['label']!r} vs edit {g['label']!r} [{g['key']}]", cshot, eshot)
        if how == 'label' and f['key'] != g['key']:
            rec.find(type_, 'field name differs', f"{g['label']!r}: create {f['key']!r} vs edit {g['key']!r}", cshot, eshot)
        for attr in ('type', 'tag', 'required', 'maxlength', 'minlength'):
            if f.get(attr) != g.get(attr):
                rec.find(type_, f'{attr} differs', f'{what}: create {f.get(attr)!r} vs edit {g.get(attr)!r}', cshot, eshot)
        if f.get('readonly') != g.get('readonly'):
            rec.find(type_, 'read-only differs', f"{what}: create {'read-only' if f['readonly'] else 'editable'} vs edit {'read-only' if g['readonly'] else 'editable'}", cshot, eshot)
        if f['tag'] == 'select' and g['tag'] == 'select':
            a, b = set(f.get('options') or []), set(g.get('options') or [])
            if a != b:
                rec.find(type_, 'options differ', f"{what}: {f.get('option_count')} in create vs {g.get('option_count')} in edit; "
                         f"only in create {sorted(a - b)[:8]}; only in edit {sorted(b - a)[:8]}", cshot, eshot)
    flat = _flat(saved)
    for g in edit:
        if g['type'] in ('checkbox', 'radio', 'password'):
            continue
        key = aliases.get(g['key'], g['key'])
        if not key or key not in flat:
            continue
        value = flat[key]
        if isinstance(value, bool) or isinstance(value, (list, dict)):
            continue
        if not _empty(value) and _empty(g['value']):
            rec.find(type_, 'edit field empty although saved value is not', f'{_show(g)}: saved {key} = {str(value)[:80]!r}', cshot, eshot)
    return {'paired': [(f['key'], g['key'], how) for f, g, how in pairs], 'only_create': [_show(f) for f in only_create],
            'only_edit': [_show(g) for g in only_edit]}


# ---------------------------------------------------------------------- the record types
def _first(rows, rid, key='id'):
    return next((r for r in rows if r.get(key) == rid), None)


def _quick(rec, item):
    """The + New menu in the top bar, then one of its items. Home shows the chat's own New button instead, so open
    Money first."""
    rec.view('books')
    rec.click('#senseQuickNewBtn')
    return rec.click(f'#senseQuickNewMenu [data-sense-new="{item}"]')


def _people_view_edit(rec, rid):
    rec.view('team')
    rec.click(f'[data-action="user-edit-details"][data-id="{rid}"]')
    return 'view team (switchView), click "Change details"'


def _today(rec):
    return rec.page.evaluate('() => typeof localTodayIso === "function" ? localTodayIso() : new Date().toISOString().slice(0, 10)')


def _yesterday(rec):
    return rec.page.evaluate('() => { const d = new Date(); d.setDate(d.getDate() - 1); '
                             'return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0"); }')


def _party_saved(rec, rid):
    return rec.api('GET', f'/api/books/parties/{rid}')['party']


def _party_edit(rec, rid):
    rec.call('(id) => openParty(id)', rid)
    rec.click('[data-bk="party-edit"]')
    return 'openParty(id) (function), click "Edit details"'


def _quote_latest(rec, rid):
    quotes = rec.api('GET', '/api/sales/quotes')['quotes']
    first = _first(quotes, rid)
    if not first:
        return None
    same = [q for q in quotes if q['quote_number'] == first['quote_number'] and q['entity_id'] == first['entity_id']]
    return max(same, key=lambda q: (q['version'], q['id']))


def _quote_saved(rec, rid):
    q = _first(rec.api('GET', '/api/sales/quotes')['quotes'], rid) or {}
    line = (q.get('lines') or [{}])[0]
    return {**line, **q}


def _sales_quotes(rec):
    rec.view('sales')
    rec.click('[data-sales-action="quotes"]')


def _time_saved(rec, rid):
    e = _first(rec.api('GET', '/api/time/entries'), rid) or {}
    return {**e, 'hours': (e.get('minutes') or 0) / 60 or None}


def _person_saved(rec, rid):
    d = rec.api('GET', f'/api/people/{rid}')
    return {**d['person'], 'emergency_contact': d.get('emergency_contact') or {}, 'daily_minutes': d.get('daily_minutes')}


def _account_saved(rec, rid):
    entity = rec.ids.get('entity') or 1
    a = _first(rec.api('GET', f'/api/finance-ledger/chart/{entity}')['accounts'], rid) or {}
    return a


def _account_edit(rec, rid):
    rec.view('chart')
    rec.wait('[data-ae-account]', 20000)
    rec.page.locator('[data-ae-account]').first.select_option(str(rid))
    rec.settle()
    return 'view chart (switchView), choose the account in "Change an account"'


def _time_edit(rec, rid):
    rec.view('mytime')
    rec.call('() => { state.gk.ui.twSection = "submit"; render(); }')   # the section pill is labelled "Submit"
    rec.click(f'[data-gk-click="edit"][data-id="{rid}"]')
    return 'view mytime (switchView), section "Submit" via state.gk.ui (function, its pill is on the never list), click "Change"'


def _items(rec):
    rec.view('reports')
    rec.click('[data-action="bm-tool"][data-tool="items"]', timeout=20000)


def _item_now(rec, rid):
    """An item change keeps the item but adds a new row: the item now is the newest row with the walk's name, or the row itself."""
    items = rec.api('GET', '/api/books/items')['items']
    row = _first(items, rid)
    if row:
        return row
    named = [x for x in items if str(x.get('name', '')).startswith('Fictional walk plywood')]
    return max(named, key=lambda x: x['id']) if named else {}


def _expense_edit(rec, rid):
    rec.view('books')
    rec.click('#mainContent [data-sense-new="expenses"]', timeout=15000)
    rec.click(f'[data-bk-expense-action][data-id="{rid}"]:not([data-bk-expense-action="reverse"])')
    return 'view books (switchView), click "Expenses", click "Change"'


def _expense_latest(rec, rid):
    """A corrected expense is a new one; the newest expense with the same supplier is the record now."""
    rows = rec.api('GET', '/api/books/expenses')['expenses']
    old = _first(rows, rid) or {}
    same = [x for x in rows if x.get('can_reverse') and x['id'] >= rid and (not old or x.get('vendor') == old.get('vendor'))]
    return max((x['id'] for x in same), default=rid)


def _work(rec, tab, kind, rid):
    rec.view('workmgmt')
    rec.call('(tab) => { state.wm.tab = tab; state.wm.edit = null; render(); }', tab)
    rec.click(f'[data-wm-edit="{kind}:{rid}"]', timeout=20000)
    return f'view workmgmt (switchView), tab "{tab}" via state.wm (function), click "Change"'


def _work_saved(rec, kind, rid):
    key = {'milestones': 'milestones', 'drawings': 'drawings', 'rfis': 'rfis', 'boq': 'boq'}[kind]
    return _first(rec.api('GET', f'/api/work-mgmt/{kind}')[key], rid) or {}


def _work_spec(type_, sid, tab, kind, form_id, change_name, value):
    scope = '#wmEditForm'
    return dict(type=type_, id=sid,
                create=lambda r: (r.view('workmgmt'), r.call('([tab, id]) => { state.wm.tab = tab; render(); wmOpenNew(Object.keys(WM_NEW).find(k => WM_NEW[k].id === id)); }', [tab, form_id]),
                                  f'view workmgmt (switchView), tab "{tab}"')[2],
                create_scope=f'#{form_id}', edit=lambda r, i: _work(r, tab, kind, i), edit_scope=scope,
                saved=lambda r, i: _work_saved(r, kind, i),
                aliases={'rate_rupees': 'rate_paise'},
                change=(f'{scope} [name="{change_name}"]', value), submit=f'{scope} button[type=submit]', check_key=change_name)


def type_specs():
    """Each record type: how to open New and Edit, where their fields are, how to read the saved record, and which
    harmless text field to change."""
    return [
        dict(type='supplier', id='supplier',
             create=lambda r: (_quick(r, 'vendor'), 'click + New, click "Supplier"')[1], create_scope='#bkVendorForm',
             edit=_party_edit, edit_scope='#bkPartyEditForm', saved=_party_saved,
             change=('#bkPartyEditForm [name="billing_address"]', 'Fictional walk address, Plot 7'), submit='#bkPartyEditForm button[type=submit]',
             check_key='billing_address'),
        dict(type='client', id='client',
             create=lambda r: (_quick(r, 'client'), 'click + New, click "Client"')[1], create_scope='#senseClientForm',
             edit=_party_edit, edit_scope='#bkPartyEditForm', saved=_party_saved,
             change=('#bkPartyEditForm [name="billing_address"]', 'Fictional walk client address, Plot 9'), submit='#bkPartyEditForm button[type=submit]',
             check_key='billing_address'),
        dict(type='project', id='project',
             create=lambda r: (r.view('projects'), r.click('#mainContent [data-action="project"]'), 'view projects (switchView), click "New project"')[2],
             create_scope='#entryDialog #modalFields',
             edit=lambda r, i: (r.call('(id) => openProject(id)', i), r.click('[data-pp="edit-details"]', 'Edit project details'),
                                'openProject(id) (function), click "Edit project details"')[2],
             edit_scope='#entryDialog #modalFields', saved=lambda r, i: r.api('GET', f'/api/projects/{i}/page')['project'],
             aliases={'contract_value': 'contract_value_paise', 'budget': 'approved_budget_paise'},
             change=('#ppDesc', 'Fictional walk project description'), submit='#saveEntry', check_key='description'),
        dict(type='task', id='task',
             create=lambda r: (r.view('tasks'), r.click('#mainContent [data-action="task"]'), 'view tasks (switchView), click "New task"')[2],
             create_scope='#entryDialog #modalFields',
             edit=lambda r, i: (r.call('(id) => openTaskDetailDrawer(id)', i), r.click('[data-tp-action="edit-detail-task"]'),
                                'openTaskDetailDrawer(id) (function), click "Edit task"')[2],
             edit_scope='#entryDialog #modalFields', saved=lambda r, i: r.api('GET', f'/api/tasks/{i}'),
             aliases={'estimated_hours': 'estimated_minutes'},
             change=('#entryDialog [data-tp-field="description"]', 'Fictional walk task description'), submit='#saveEntry', check_key='description'),
        dict(type='account', id='account',
             create=lambda r: (r.view('chart'), r.click('[data-action="coa-toggle-form"]', '+ New account', timeout=20000),
                               'view chart (switchView), click "+ New account / sub-account"')[2],
             create_scope='#coaNewAccountForm', edit=_account_edit, edit_scope='form[data-gk-submit="account"]', saved=_account_saved,
             aliases={'parent_id': 'parent', 'is_active': 'active'},
             change=('form[data-gk-submit="account"] [name="description"]', 'Fictional walk account description'),
             fills=[('form[data-gk-submit="account"] [name="why"]', 'Fictional records walk check')],
             submit='form[data-gk-submit="account"] button[type=submit]', check_key='description'),
        dict(type='quote', id='quote',
             create=lambda r: (_sales_quotes(r), r.click('[data-sales-action="quote"]'), 'view sales (switchView), click "Quotes", click "New quote"')[2],
             create_scope='form[data-sales-form="quote"]',
             edit=lambda r, i: (_sales_quotes(r), r.click(f'[data-sales-action="revise"][data-id="{i}"]'),
                                'view sales (switchView), click "Quotes", click "Revise" (a revision is the only way to change a quote)')[2],
             edit_scope='form[data-sales-form="revise"]', saved=lambda r, i: _quote_saved(r, i),
             aliases={'number': 'quote_number', 'date': 'quote_date', 'until': 'valid_until', 'rate': 'rate_paise'},
             change=('form[data-sales-form="revise"] [name="note"]', 'Fictional walk quote note, revised'),
             submit='form[data-sales-form="revise"] button[type=submit]', check_key='note',
             after_id=lambda r, i: (_quote_latest(r, i) or {}).get('id', i)),
        dict(type='time entry', id='time',
             create=lambda r: (r.view('mytime'), r.call('() => { state.gk.ui.twSection = "add"; render(); }'), 'view mytime (switchView), section "Add time"')[2],
             create_scope='form[data-gk-submit="add"]', edit=_time_edit, edit_scope='form[data-gk-submit="editTime"]', saved=_time_saved,
             change=('form[data-gk-submit="editTime"] [name="note"]', 'Fictional walk time note, changed'),
             submit='form[data-gk-submit="editTime"] button[type=submit]', check_key='note'),
        dict(type='item', id='item',
             create=lambda r: (_items(r), 'view reports (switchView), click "Item list" (Add an item)')[1], create_scope='#bmItemAddForm',
             edit=lambda r, i: (_items(r), 'view reports (switchView), click "Item list" (the item\'s own row)')[1],
             edit_scope_fn=lambda i: f'form[data-bm-item-edit="{i}"]',
             saved=lambda r, i: _item_now(r, i),
             after_id=lambda r, i: _item_now(r, i).get('id', i),
             change_fn=lambda i: (f'form[data-bm-item-edit="{i}"] [name="name"]', 'Fictional walk plywood 18mm edited'),
             submit_fn=lambda i: f'form[data-bm-item-edit="{i}"] button[type=submit]', check_key='name'),
        dict(type='person', id='person',
             create=lambda r: (r.view('team'), r.click('#mainContent [data-action="user"]'), 'view team (switchView), click "Add person"')[2],
             create_scope='#entryDialog #modalFields', edit=_people_view_edit,
             edit_scope='form[data-gk-submit="job"], form[data-gk-submit="details"]', saved=_person_saved,
             all_scope='form[data-gk-submit="job"]',
             change=('form[data-gk-submit="job"] [name="work_location"]', 'Fictional walk studio, Hall 2'),
             fills=[('form[data-gk-submit="job"] [name="effective_from"]', _today)],
             all_fills=[('form[data-gk-submit="job"] [name="effective_from"]', _yesterday)],   # one job change a day
             submit='form[data-gk-submit="job"] button[type=submit]', check_key='work_location'),
        dict(type='expense', id='expense',
             create=lambda r: (_quick(r, 'books-expense'), 'click + New, click "Expense"')[1], create_scope='#moneyEntryForm',
             edit=_expense_edit, edit_scope='#bkExpenseEditForm',
             saved=lambda r, i: _first(r.api('GET', '/api/books/expenses')['expenses'], i) or {},
             aliases={'reference': 'reference_number', 'amount': 'amount_paise'},
             change=('#bkExpenseEditForm [name="note"]', 'Fictional walk expense note, changed'),
             fills=[('#bkExpenseEditForm [name="reason"]', 'Fictional records walk check')],
             submit='#bkExpenseEditForm button[type=submit]', check_key='note', after_id=_expense_latest),
        _work_spec('milestone', 'milestone', 'milestones', 'milestones', 'wmMilestoneForm', 'title', 'Fictional walk milestone, renamed'),
        _work_spec('drawing', 'drawing', 'drawings', 'drawings', 'wmDrawingForm', 'title', 'Fictional walk plan, renamed'),
        _work_spec('RFI', 'rfi', 'rfiboq', 'rfis', 'wmRfiForm', 'title', 'Fictional walk lintel level, renamed'),
        _work_spec('BOQ item', 'boq', 'rfiboq', 'boq', 'wmBoqForm', 'description', 'Fictional walk flooring, renamed'),
        dict(type='leave request', id=None,
             create=lambda r: (r.view('leave'), r.call('() => { state.gk.ui.peLeaveSection = "mine"; render(); }'), 'view leave (switchView), section "My leave"')[2],
             create_scope='form[data-gk-submit="ask"]', edit=None,
             no_edit='A leave request has no edit form: My requests offers only Cancel once approved.'),
    ]


CHANGE_ALL_JS = r"""(scope) => {
  const form = document.querySelector(scope); const out = [];
  if (!form) return out;
  for (const d of form.querySelectorAll('details')) d.open = true;
  for (const b of form.querySelectorAll('[data-fc-add][aria-pressed="false"]')) b.click();   // the Add detail tray
  // Left alone: secrets and ids, and choices that the server rightly ties to other facts (GST treatment needs a
  // GSTIN, a project's client is fixed once quoted, the account picker reloads the form).
  const skip = /gstin|^pan$|ifsc|password|username|^why$|reason|effective_from|csrf|masked|account_number|^code$|number$|^account_id$|^gst_treatment$|^state_code$|^client_id$|^customer_id$|^send_for_revision$|^no_vendor_name$|^billable$/i;
  const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
  const iso = (d) => d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  const set = (el, v) => { const proto = el.tagName === 'SELECT' ? HTMLSelectElement : el.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement;
    Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, v);
    el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); };
  for (const el of form.querySelectorAll('input, select, textarea')) {
    const name = el.name || el.getAttribute('data-tp-field') || el.id;
    if (!name || el.disabled || el.readOnly || !vis(el) || ['hidden', 'submit', 'button', 'file', 'radio'].includes(el.type) || skip.test(name)) continue;
    const old = el.type === 'checkbox' ? String(el.checked) : el.value;
    let nv = null;
    if (el.tagName === 'SELECT') {
      if (el.multiple) continue;
      const opt = [...el.options].find(o => o.value && o.value !== 'none' && o.value !== el.value && !o.disabled && !/^\s*\+|add new|new client|new project/i.test(o.text));
      if (!opt) continue; nv = opt.value; set(el, nv);
    } else if (el.type === 'checkbox') { el.click(); nv = String(el.checked); }
    else if (el.type === 'date') {
      const d = new Date(); d.setDate(d.getDate() - 2);
      while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() - 1);   // a working day, not the weekly day off
      nv = iso(d);
      if (el.max && nv > el.max) nv = el.max; if (el.min && nv < el.min) nv = el.min;
      if (nv === old) { do { d.setDate(d.getDate() - 1); } while (d.getDay() === 0 || d.getDay() === 6); nv = iso(d); if (el.min && nv < el.min) continue; }
      set(el, nv);
    } else if (el.type === 'number' || el.inputMode === 'numeric' || el.inputMode === 'decimal') {
      if (/phone|mobile/i.test(name)) { nv = old === '9876543210' ? '9876543211' : '9876543210'; set(el, nv); }
      else { let n = (parseFloat(String(old).replace(/[^0-9.]/g, '')) || 0) + 1; if (el.max !== '' && n > Number(el.max)) n = Number(el.max) - 1; if (el.min !== '' && n < Number(el.min)) n = Number(el.min);
        nv = String(n); if (nv === old) continue; set(el, nv); }
    } else if (el.type === 'email') { nv = old === 'walk.check@example.com' ? 'walk.check2@example.com' : 'walk.check@example.com'; set(el, nv); }
    else if (el.type === 'tel' || /phone|mobile/i.test(name)) { nv = old === '9876543210' ? '9876543211' : '9876543210'; set(el, nv); }
    else if (el.type === 'text' || el.type === 'search' || el.tagName === 'TEXTAREA' || !el.type) {
      if (el.pattern || el.getAttribute('list')) continue;
      const ml = el.maxLength > 0 ? el.maxLength : 200;
      nv = (old ? (old.length + 2 <= ml ? old + ' W' : old.slice(0, ml - 2) + ' W') : ('Walk ' + name.replace(/[^a-z]/gi, ' ')).slice(0, ml));
      set(el, nv);
    } else continue;
    const lab = el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
    out.push({name, old, new: nv, label: ((lab || el.closest('label') || {}).textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80)});
  }
  return out;
}"""

VALUES_JS = r"""(scope) => { const form = document.querySelector(scope); const out = {};
  if (!form) return out;
  for (const el of form.querySelectorAll('input, select, textarea')) { const name = el.name || el.getAttribute('data-tp-field') || el.id;
    if (!name || name in out) continue; out[name] = el.type === 'checkbox' ? String(el.checked) : el.value; }
  return out; }"""


def _same_number(a, b):
    try:
        return float(str(a).replace(',', '')) == float(str(b).replace(',', ''))
    except ValueError:
        return False


def walk_all_fields(rec, spec, rid, cshot):
    """Change every editable field of the Edit form at once, send, approve through the API, open Edit again, and say
    which fields did not keep their new value."""
    t = spec['type']
    if 'after_id' in spec:
        rid = spec['after_id'](rec, rid)   # step 5 may have replaced the record (a quote revision, a corrected expense)
    scope = spec['edit_scope_fn'](rid) if 'edit_scope_fn' in spec else spec.get('all_scope', spec['edit_scope'])
    submit = spec['submit_fn'](rid) if 'submit_fn' in spec else spec['submit']
    info = {'scope': scope}
    rec.detail[-1]['all_fields'] = info
    try:
        rec.home()
        spec['edit'](rec, rid)
        rec.wait(scope, 20000)
        rec.take_network(); rec.take_events()
        changed = rec.page.evaluate(CHANGE_ALL_JS, scope)
        rec.settle(0.3)
        for selector, fill in spec.get('all_fills', spec.get('fills', [])):
            box = rec.page.locator(selector).first
            box.fill(fill(rec) if callable(fill) else fill)
            box.dispatch_event('change')
        info['changed'] = changed
        info['shot_before'] = rec.shot(f'{t} all fields changed')
        rec.click(submit, allow=True)
        rec.settle(1.5)
        info['messages'] = rec.alerts()
        info['shot_after'] = rec.shot(f'{t} all fields sent')
    except Exception as error:
        info['error'] = str(error)[:400]
        rec.find(t, 'every-field edit: could not send', str(error)[:300], cshot)
        return
    writes, errors = rec.take_network()
    info.update(writes=writes, http_errors=errors, events=rec.take_events())
    for e in info['events']:
        rec.find(t, 'every-field edit: JS error', e, cshot, info['shot_after'])
    for w in writes:
        if w.get('status', 200) >= 400:
            rec.find(t, 'every-field edit refused', f"HTTP {w['status']} {w['path']}: {str(w.get('detail'))[:250]}", info['shot_before'], info['shot_after'])
    if not writes:
        rec.find(t, 'every-field edit sent nothing', f'messages {info.get("messages")}', info['shot_before'], info['shot_after'])
        return
    tickets = [w['ticket_id'] for w in writes if w.get('ticket_id') and not w.get('direct_saved') and w.get('state') != 'committed']
    try:
        for ticket in tickets:
            info.setdefault('approved', []).append(rec.approve(ticket).get('status'))
    except Exception as error:
        info['approve_error'] = str(error)[:400]
        rec.find(t, 'every-field edit: approval refused', str(error)[:300], info['shot_before'], info['shot_after'])
        return
    try:
        new_id = spec['after_id'](rec, rid) if 'after_id' in spec else rid
        rec.home()
        spec['edit'](rec, new_id)
        scope2 = spec['edit_scope_fn'](new_id) if 'edit_scope_fn' in spec else scope
        rec.wait(scope2, 20000)
        shown = rec.page.evaluate(VALUES_JS, scope2)
        info['reopen_shot'] = rec.shot(f'{t} all fields reopened')
        info['shown'] = shown
        lost = [c for c in changed if c['name'] in shown and shown[c['name']] != c['new'] and not _same_number(shown[c['name']], c['new'])]
        info['lost'] = lost
        for c in lost:
            rec.find(t, 'every-field edit: change not kept',
                     f"{c['label'] or c['name']} [{c['name']}]: was {c['old'][:60]!r}, set {c['new'][:60]!r}, Edit shows {shown[c['name']][:60]!r}",
                     info['shot_before'], info['reopen_shot'])
    except Exception as error:
        info['reopen_error'] = str(error)[:400]
        rec.find(t, 'every-field edit: could not re-check', str(error)[:300], cshot)


def walk_type(rec, spec):
    t = spec['type']
    info = {'type': t, 'started': round(time.monotonic() - rec.started, 1)}
    rec.detail.append(info)
    cshot = eshot = ''
    create = edit = None
    # 1-2. The New form.
    try:
        rec.home()
        rec.take_network(); rec.take_events()
        info['create_how'] = spec['create'](rec)
        rec.wait(spec['create_scope'], 20000)
        create = rec.fields(spec['create_scope'])
        cshot = rec.shot(f'{t} create')
        info.update(create_title=create['title'], create_fields=create['fields'], create_shot=cshot)
        if not create['fields']:
            rec.find(t, 'create form shows no fields', spec['create_scope'], cshot)
    except Exception as error:
        cshot = cshot or rec.shot(f'{t} create failed')
        info['create_error'] = str(error)[:400]
        rec.find(t, 'could not open the create form', str(error)[:300], cshot)
    info['create_events'] = rec.take_events()
    info['create_http_errors'] = rec.take_network()[1]
    for e in info['create_events']:
        rec.find(t, 'JS error on the create form', e, cshot)
    for e in info['create_http_errors']:
        rec.find(t, 'HTTP error opening the create form', e, cshot)

    # 3. The Edit form of a seeded record.
    rid = rec.ids.get(spec['id']) if spec['id'] else None
    if spec.get('edit') is None:
        rec.find(t, 'no edit form', spec.get('no_edit', 'This record type has no edit form.'), cshot)
        return
    if rid is None:
        rec.find(t, 'no seeded record to edit', f'seed.json has no {spec["id"]} id', cshot)
        return
    edit_scope = spec['edit_scope_fn'](rid) if 'edit_scope_fn' in spec else spec['edit_scope']
    saved = {}
    try:
        rec.home()
        info['edit_how'] = spec['edit'](rec, rid)
        rec.wait(edit_scope, 20000)
        edit = rec.fields(edit_scope)
        eshot = rec.shot(f'{t} edit')
        info.update(record_id=rid, edit_title=edit['title'], edit_fields=edit['fields'], edit_shot=eshot)
        saved = spec['saved'](rec, rid)
        info['saved'] = {k: v for k, v in saved.items() if not isinstance(v, (list, dict))}
    except Exception as error:
        eshot = eshot or rec.shot(f'{t} edit failed')
        info['edit_error'] = str(error)[:400]
        rec.find(t, 'could not open the edit form', str(error)[:300], cshot, eshot)
    info['edit_events'] = rec.take_events()
    info['edit_http_errors'] = rec.take_network()[1]
    for e in info['edit_events']:
        rec.find(t, 'JS error on the edit form', e, cshot, eshot)
    for e in info['edit_http_errors']:
        rec.find(t, 'HTTP error opening the edit form', e, cshot, eshot)

    # 4. Compare.
    if create and edit:
        info['comparison'] = compare(rec, t, create['fields'], edit['fields'], saved, spec.get('aliases', {}), cshot, eshot)
    if not edit:
        return

    # 5. Change one harmless field, send it, approve through the API, open Edit again.
    if spec.get('no_change'):
        rec.find(t, 'edit offers no text field to change', spec['no_change'], cshot, eshot)
        if spec.get('cleanup'):
            try:
                rec.click(spec['cleanup'])
            except Exception:
                pass
        return
    field, value = spec['change_fn'](rid) if 'change_fn' in spec else spec['change']
    submit = spec['submit_fn'](rid) if 'submit_fn' in spec else spec['submit']
    save = info['save'] = {'field': field, 'new_value': value}
    try:
        rec.take_network(); rec.take_events()
        for selector, fill in spec.get('fills', []) + [(field, value)]:
            box = rec.page.locator(selector).first
            box.fill(fill(rec) if callable(fill) else fill)
            box.dispatch_event('change')   # the forms read typed values on input or on change
        rec.settle(0.2)
        save['button'] = rec.click(submit, allow=True)   # the edit form's own Save / Send for approval button
        rec.settle(1.5)
        save['messages'] = rec.alerts()
        save['shot'] = rec.shot(f'{t} after save')
    except Exception as error:
        save['error'] = str(error)[:400]
        rec.find(t, 'could not send the edit', str(error)[:300], cshot, eshot)
    writes, errors = rec.take_network()
    save.update(writes=writes, http_errors=errors, events=rec.take_events())
    for e in save['events']:
        rec.find(t, 'JS error when saving the edit', e, cshot, eshot)
    for e in errors:
        rec.find(t, 'HTTP error when saving the edit', e, cshot, eshot)
    tickets = [w['ticket_id'] for w in writes if w.get('ticket_id') and not w.get('direct_saved') and w.get('state') != 'committed']
    direct = [w for w in writes if w.get('direct_saved') or w.get('state') == 'committed']
    save['change_request'] = bool(tickets)
    save['saved_directly'] = bool(direct)
    if not writes and 'error' not in save:
        rec.find(t, 'edit sent nothing', f'no write reached the server after {save.get("button")!r}; messages {save.get("messages")}', cshot, eshot)
    if not tickets and not direct:
        return
    try:
        for ticket in tickets:
            save.setdefault('approved', []).append(rec.approve(ticket).get('status'))
        new_id = spec['after_id'](rec, rid) if 'after_id' in spec else rid
        after = spec['saved'](rec, new_id)
        save['saved_after'] = after.get(spec['check_key'])
        if after.get(spec['check_key']) != value:
            rec.find(t, 'approved change not in the saved record', f"{spec['check_key']} = {str(after.get(spec['check_key']))[:80]!r}, expected {value!r}", cshot, eshot)
        rec.home()
        spec['edit'](rec, new_id)
        scope = spec['edit_scope_fn'](new_id) if 'edit_scope_fn' in spec else edit_scope
        rec.wait(scope, 20000)
        again = rec.fields(scope)
        save['reopen_shot'] = rec.shot(f'{t} edit after approval')
        shown = rec.page.locator(field).first.input_value()
        save['shown_after'] = shown
        if shown != value:
            rec.find(t, 'edit form does not show the approved change', f'{field} shows {shown[:80]!r}, expected {value!r}', cshot, save['reopen_shot'])
        save['reopen_field_count'] = len(again['fields'])
    except Exception as error:
        save['approve_error'] = str(error)[:400]
        rec.find(t, 'could not approve or re-check the edit', str(error)[:300], cshot, eshot)
    for e in rec.take_events():
        rec.find(t, 'JS error after approval', e, cshot, eshot)
    walk_all_fields(rec, spec, rid, cshot)


def run(url, out):
    out = Path(out)
    (out / 'shots').mkdir(parents=True, exist_ok=True)
    seed_file = out.parent / 'seed.json' if not (out / 'seed.json').exists() else out / 'seed.json'
    try:
        ids = json.loads(seed_file.read_text()).get('records', {})
    except Exception:
        ids = {}
    started = time.monotonic()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(viewport={'width': 1440, 'height': 900}, service_workers='block', locale='en-IN', timezone_id='Asia/Kolkata')
        page = context.new_page()
        page.set_default_timeout(8000)
        rec = Records(page, url, out)
        rec.ids, rec.started = ids, started
        page.goto(url)
        page.locator('#loginUsername').fill('admin')
        page.locator('#loginPassword').fill(OWNER_PASSWORD)
        page.locator('#loginPassword').press('Enter')
        rec.settle()
        for spec in type_specs():
            if time.monotonic() - started > BUDGET_SECONDS:
                rec.find(spec['type'], 'not walked', 'the records walk ran out of its 30 minutes')
                continue
            try:
                walk_type(rec, spec)
            except Exception as error:   # one type never stops the rest
                rec.find(spec['type'], 'walk failed', str(error)[:300], rec.shot(f'{spec["type"]} failed'))
            (out / 'records.json').write_text(json.dumps(rec.findings, indent=1))
            (out / 'records_detail.json').write_text(json.dumps(rec.detail, indent=1))
        context.close()
        browser.close()
    (out / 'records.json').write_text(json.dumps(rec.findings, indent=1))
    (out / 'records_detail.json').write_text(json.dumps(rec.detail, indent=1))
    counts = {}
    for f in rec.findings:
        counts[f['type']] = counts.get(f['type'], 0) + 1
    print(f'records: {len(rec.findings)} findings in {time.monotonic() - started:.0f}s: {counts}')
