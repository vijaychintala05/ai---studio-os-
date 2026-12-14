"""Explore every StudioOS screen in Chromium and record what each one shows.

For each main view, at desktop and phone width: screenshot it, list its buttons,
tabs and form fields, then click each sub-section and each New/Add/Edit button
once and record the panel that opens. Collects console errors, failed requests
and pages wider than the screen. Writes index.json plus screenshots.
"""
import json, re, time
from pathlib import Path

from playwright.sync_api import sync_playwright

OWNER_PASSWORD = 'FictionalOwnerLoginPassword2026'
VIEWS = ('home', 'mywork', 'projects', 'books', 'team', 'tickets', 'account', 'assistant')
SIZES = {'desktop': (1440, 900), 'phone': (390, 844)}
NAV_SELECTOR = ('#mainContent :is([data-bk],[data-pp],[data-tab],[data-mw-nav],[data-home],[role=tab],'
                '[data-sales-action],[data-view],[data-sense-new],[data-action],[data-record-type])')
OPENER = re.compile(r'^\s*(\+\s*)?(new|add|create|edit|record|raise|log|make|apply|ask)\b', re.I)
NEVER = re.compile(r'sign out|log ?out|delete|remove|deactivate|activate|retire|close|mark (as )?(done|paid|complete)|pay |submit|approve|reject|reverse|void|restore|backup|reset|'
                   r'run now|send|e-?mail|disable|archive|cancel this|undo|merge|install|switch off|revoke|lock', re.I)

DUMP_JS = r'''(scope) => {
  const root = document.querySelector(scope) || document.body;
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const text = (el) => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 80);
  const attrs = (el) => { const o = {}; for (const a of el.attributes) if (/^(id|name|data-|role|aria-label|type|href)/.test(a.name)) o[a.name] = a.value.slice(0, 80); return o; };
  const labelFor = (el) => { if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) return text(l); }
    const w = el.closest('label, .field'); return w ? text(w.querySelector('label') || w) : (el.getAttribute('aria-label') || el.placeholder || ''); };
  const dialogs = [...document.querySelectorAll('[role=dialog],[aria-modal=true],.ov-sheet,.dp-sheet,.sense-drawer,.panel,.drawer')].filter(vis);
  const scopes = [root, ...dialogs];
  const seen = new Set(); const buttons = []; const fields = [];
  for (const s of scopes) {
    for (const el of s.querySelectorAll('button, a[href], [role=button], [role=tab], [data-action], [data-bk], [data-pp]')) {
      if (seen.has(el) || !vis(el)) continue; seen.add(el);
      buttons.push({text: text(el), tag: el.tagName.toLowerCase(), attrs: attrs(el), disabled: !!el.disabled});
    }
    for (const el of s.querySelectorAll('input, select, textarea')) {
      if (seen.has(el)) continue; seen.add(el);
      if (el.type === 'hidden') { fields.push({hidden: true, name: el.name, value: String(el.value).slice(0, 60)}); continue; }
      if (!vis(el)) continue;
      const f = {label: labelFor(el).slice(0, 80), tag: el.tagName.toLowerCase(), type: el.type, name: el.name, id: el.id,
        required: el.required, value: el.type === 'checkbox' || el.type === 'radio' ? el.checked : String(el.value).slice(0, 80),
        readonly: el.readOnly || el.disabled};
      if (el.tagName === 'SELECT') f.options = [...el.options].slice(0, 15).map(o => o.text.slice(0, 40));
      fields.push(f);
    }
  }
  const headings = [...document.querySelectorAll('#mainContent h1, #mainContent h2, #mainContent h3, [role=dialog] h2, [role=dialog] h3')]
    .filter(vis).map(text).slice(0, 25);
  const wide = [...document.querySelectorAll('#mainContent *')].filter(el => { const r = el.getBoundingClientRect();
    return vis(el) && r.right > innerWidth + 2 && getComputedStyle(el).position !== 'fixed' && !el.closest('[style*="overflow"],.table-wrap,.scroll-x,table'); })
    .slice(0, 6).map(el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.split(' ')[0] : '') + ' ' + text(el).slice(0, 40));
  const errors = [...document.querySelectorAll('.error, .form-error, [role=alert], .toast.error, .notice-error')].filter(vis).map(text).filter(Boolean).slice(0, 8);
  return {headings, buttons, fields, dialogs: dialogs.map(d => d.getAttribute('aria-label') || text(d).slice(0, 60)),
    page_width: document.documentElement.scrollWidth, screen_width: innerWidth, too_wide: wide, error_text: errors,
    empty_states: [...document.querySelectorAll('.empty, .empty-state, .muted')].filter(vis).map(text).filter(t => /no |nothing|empty|yet/i.test(t)).slice(0, 8)};
}'''


class Walker:
    def __init__(self, page, out, size):
        self.page, self.out, self.size = page, out, size
        self.events, self.records, self.n = [], [], 0
        page.on('pageerror', lambda e: self.events.append(f'JavaScript error: {e}'))
        page.on('console', lambda m: m.type == 'error' and not m.text.startswith('Failed to load resource') and self.events.append(f'Console: {m.text[:200]}'))
        page.on('response', lambda r: r.status >= 400 and self.events.append(f'HTTP {r.status} {r.request.method} {r.url.split("://", 1)[-1].split("/", 1)[-1][:120]}'))

    def settle(self):
        try:
            self.page.wait_for_load_state('networkidle', timeout=4000)
        except Exception:
            pass
        time.sleep(0.25)

    def dump(self, label, path):
        self.settle()
        self.n += 1
        name = f'{self.size}-{self.n:04d}-{re.sub(r"[^a-z0-9]+", "-", label.lower())[:60]}.jpg'
        try:
            self.page.screenshot(path=str(self.out / 'shots' / name), full_page=True, timeout=15000, type='jpeg', quality=55)
        except Exception as error:
            name = f'screenshot failed: {error}'[:120]
        try:
            info = self.page.evaluate(DUMP_JS, '#mainContent')
        except Exception as error:
            info = {'dump_error': str(error)[:200]}
        record = {'size': self.size, 'label': label, 'path': path, 'shot': name, 'events': self.events[:], **info}
        self.events.clear()
        self.records.append(record)
        return record

    def view(self, v):
        self.page.evaluate('(v) => switchView(v)', v)
        self.settle()

    def close_overlays(self):
        for _ in range(3):
            self.page.keyboard.press('Escape')
        for sel in ('[data-ov="close"]', '[data-dp-close]', '[aria-label="Close"]:visible', 'button:has-text("Cancel"):visible', 'button:has-text("Close"):visible'):
            try:
                loc = self.page.locator(sel)
                if loc.count():
                    loc.first.click(timeout=800)
            except Exception:
                pass

    def targets(self, pattern=None):
        loc = self.page.locator(NAV_SELECTOR)
        found, keys = [], set()
        for i in range(min(loc.count(), 200)):
            el = loc.nth(i)
            try:
                if not el.is_visible():
                    continue
                label = (el.inner_text(timeout=500) or el.get_attribute('aria-label') or '').strip().replace('\n', ' ')[:60]
                attrs = el.evaluate('e => [...e.attributes].filter(a => a.name.startsWith("data-") || a.name === "role").map(a => a.name + "=" + a.value).join(" ")')
            except Exception:
                continue
            if not label or NEVER.search(label):
                continue
            if pattern and not pattern.search(label):
                continue
            key = (label, attrs)
            if key in keys:
                continue
            keys.add(key)
            found.append(key)
        return found

    def click(self, key):
        label, attrs = key
        sel = NAV_SELECTOR
        loc = self.page.locator(sel)
        for i in range(min(loc.count(), 200)):
            el = loc.nth(i)
            try:
                if not el.is_visible():
                    continue
                l = (el.inner_text(timeout=500) or el.get_attribute('aria-label') or '').strip().replace('\n', ' ')[:60]
                a = el.evaluate('e => [...e.attributes].filter(a => a.name.startsWith("data-") || a.name === "role").map(a => a.name + "=" + a.value).join(" ")')
                if (l, a) == key:
                    el.click(timeout=3000)
                    return True
            except Exception:
                continue
        return False


def explore_view(w, v, budget):
    w.view(v)
    top = w.dump(f'{v}', [v])
    subs = [k for k in w.targets() if not OPENER.search(k[0])][:budget]
    for key in [None] + subs:
        if key is not None:
            w.close_overlays()
            w.view(v)
            if not w.click(key):
                continue
            w.dump(f'{v} > {key[0]}', [v, key[0]])
        for opener in w.targets(OPENER)[:12]:
            try:
                if not w.click(opener):
                    continue
                w.dump(f'{v} > {key[0] if key else ""} > {opener[0]}', [v, key[0] if key else '', opener[0]])
            except Exception as error:
                w.records.append({'size': w.size, 'label': f'{v} > {opener[0]}', 'click_error': str(error)[:200]})
            w.close_overlays()
            w.view(v)
            if key is not None:
                w.click(key)
                w.settle()
    return top


def run(url, out, mode):
    if mode == 'records':   # New form against Edit form for each record type (records.py)
        import records
        return records.run(url, out)
    out = Path(out)
    (out / 'shots').mkdir(parents=True, exist_ok=True)
    all_records = []
    started = time.monotonic()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for size, (width, height) in SIZES.items():
            context = browser.new_context(viewport={'width': width, 'height': height}, service_workers='block',
                                          is_mobile=size == 'phone', has_touch=size == 'phone', locale='en-IN', timezone_id='Asia/Kolkata')
            page = context.new_page()
            page.set_default_timeout(4000)
            w = Walker(page, out, size)
            page.goto(url)
            page.locator('#loginUsername').fill('admin')
            page.locator('#loginPassword').fill(OWNER_PASSWORD)
            page.locator('#loginPassword').press('Enter')
            w.settle()
            w.dump('after sign in', ['login'])
            for v in VIEWS:
                try:
                    explore_view(w, v, 40 if size == 'desktop' else 25)
                except Exception as error:
                    w.records.append({'size': size, 'label': v, 'view_error': str(error)[:300]})
                (out / 'index.json').write_text(json.dumps(all_records + w.records, indent=1))
                if time.monotonic() - started > 2400:
                    break
            all_records += w.records
            context.close()
        browser.close()
    (out / 'index.json').write_text(json.dumps(all_records, indent=1))
    print(f'walk: {len(all_records)} screens recorded in {time.monotonic() - started:.0f}s')
