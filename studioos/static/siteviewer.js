'use strict';
/* Drawings on site: the register (one row for each drawing number, the revision in use first), a viewer that stays sharp when zoomed,
   snags as pins, checking older pins on a new revision, and comparing two revisions as an overlay, with a slider or side by side.
   Pages come as small squares prepared by the server (drawing_sheets.py), so a phone loads only what is on the screen. "Get ready for
   site" keeps the drawings in use on the phone for the day. Drawn with SVG: every size is an attribute, so there are no inline styles
   (strict CSP). Loaded after sitework.js. */

const SV_SCALE = 100000;                      // a pin's place is a share of the page, in whole hundred-thousandths
const SV_TONE = {'Open': 'bad', 'In progress': 'warn', 'Resolved': 'info', 'Closed': 'ok'};
const SV_KEEP_LEVELS = 3;                     // sizes kept on the phone: sharp enough to read a dimension, about 2 MB a page
const SV_MAX_PAGES = 12;

// ------------------------------------------------------------------ arithmetic (pure, tested with node)
// The smallest size that is still sharp for what is on the screen.
function svLevel(levels, shareShown, screenPx) {
  const want = screenPx * 0.8, hit = levels.findIndex(l => l.w * shareShown >= want);
  return hit < 0 ? levels.length - 1 : hit;
}
// The squares of one size that touch the view. Everything is in the coordinates of the largest size.
function svTiles(level, full, tile, view) {
  const k = full.w / level.w, out = [], last = n => Math.ceil(n / tile) - 1;
  const c0 = Math.max(0, Math.floor(view.x / k / tile)), c1 = Math.min(last(level.w), Math.floor((view.x + view.w) / k / tile));
  const r0 = Math.max(0, Math.floor(view.y / k / tile)), r1 = Math.min(last(level.h), Math.floor((view.y + view.h) / k / tile));
  for (let row = r0; row <= r1; row += 1) for (let col = c0; col <= c1; col += 1) {
    out.push({col, row, x: col * tile * k, y: row * tile * k, w: Math.min(tile, level.w - col * tile) * k, h: Math.min(tile, level.h - row * tile) * k});
  }
  return out;
}
// Zoom about a point, never further out than the whole page nor closer than 1/40 of it, and keep the page in sight.
function svZoom(view, by, at, full, shape) {
  const fit = svFit(full, shape), w = Math.min(fit.w, Math.max(full.w / 40, view.w / by)), k = w / view.w, h = w / shape;
  return svHold({x: at.x - (at.x - view.x) * k, y: at.y - (at.y - view.y) * k, w, h}, full);
}
function svFit(full, shape) {                  // shape: width over height of the screen area
  const w = Math.max(full.w, full.h * shape), h = w / shape;
  return {x: (full.w - w) / 2, y: (full.h - h) / 2, w, h};
}
function svHold(v, full) {
  const hold = (at, size, all) => size >= all ? (all - size) / 2 : Math.min(all - size, Math.max(0, at));
  return {...v, x: hold(v.x, v.w, full.w), y: hold(v.y, v.h, full.h)};
}
// Where the newer sheet lies on the older one: [a, b, c, d, e, f] for an SVG matrix(). fit is the four marked points as shares of each page.
function svLay(fit, a, b) {
  if (!fit) return [a.w / b.w, 0, 0, a.h / b.h, 0, 0];
  const [a1, a2, b1, b2] = [[fit[0], a], [fit[1], a], [fit[2], b], [fit[3], b]].map(([p, s]) => [p[0] * s.w, p[1] * s.h]);
  const [ax, ay, bx, by] = [a2[0] - a1[0], a2[1] - a1[1], b2[0] - b1[0], b2[1] - b1[1]], n = bx * bx + by * by;
  const re = (ax * bx + ay * by) / n, im = (ay * bx - ax * by) / n;
  return [re, im, -im, re, a1[0] - re * b1[0] + im * b1[1], a1[1] - im * b1[0] - re * b1[1]];
}

// ------------------------------------------------------------------ pages: from the phone when they are kept there, else from the server
const svQuery = o => Object.entries(o).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&');
const svKept = (id, page) => siteStoreTx('sheets', 'readonly', s => s.get(`${id}:${page}`));
async function svSheet(id, page, against, otherPage) {
  let kept = null;
  if (!against) kept = await svKept(id, page).catch(() => null);
  if (!swOffline()) {
    try {
      const meta = await api(`/api/site/drawings/${Number(id)}/sheet?${svQuery({page, against, other_page: against ? otherPage : undefined})}`);
      return {...meta, src: (n, t) => `/api/site/drawings/${Number(id)}/tile?${svQuery({page, level: n, col: t.col, row: t.row, against, other_page: against ? otherPage : undefined})}`};
    } catch (err) { if (!(err instanceof TypeError) || !kept) throw err instanceof TypeError ? new Error('This drawing is not on this phone. Open it with signal, or use Get ready for site first.') : err; }
  }
  if (!kept) throw new Error('This drawing is not on this phone. Use Get ready for site while you have signal.');
  return {...kept.meta, levels: kept.meta.levels.slice(0, SV_KEEP_LEVELS), kept: true, src: (n, t) => kept.tiles[`${n}_${t.col}_${t.row}`] || ''};
}
async function svKeepPage(id, page) {
  const meta = await api(`/api/site/drawings/${Number(id)}/sheet?page=${page}`), old = await svKept(id, page);
  if (old?.meta.key === meta.key) return meta;
  const tiles = {};
  for (let n = 0; n < Math.min(SV_KEEP_LEVELS, meta.levels.length); n += 1) {
    const l = meta.levels[n];
    const all = svTiles(l, l, meta.tile, {x: 0, y: 0, w: l.w, h: l.h});
    for (let i = 0; i < all.length; i += 6) {
      await Promise.all(all.slice(i, i + 6).map(async t => {
        const res = await fetch(`/api/site/drawings/${Number(id)}/tile?${svQuery({page, level: n, col: t.col, row: t.row})}`, {credentials: 'same-origin'});
        if (!res.ok) throw new Error('A page did not arrive. Try again.');
        tiles[`${n}_${t.col}_${t.row}`] = 'data:image/png;base64,' + await ppBase64(await res.blob());
      }));
    }
  }
  await siteStoreTx('sheets', 'readwrite', s => s.put({at: Date.now(), meta, tiles}, `${id}:${page}`));
  return meta;
}
const svReady = {busy: false, words: '', kept: null};
async function svKeptIds() {
  try { return new Set((await siteStoreTx('sheets', 'readonly', s => s.getAllKeys())).map(k => Number(String(k).split(':')[0]))); }
  catch (e) { return new Set(); }
}
async function svGetReady() {
  const session = state.session, use = swProject().drawings.map(g => g.revisions.find(r => r.in_use)).filter(r => r?.viewable);
  svReady.busy = true;
  try {
    await sitePackKeep(sw.owner, sw.pid, sw.data);
    const keep = new Set(sw.data.projects.length > 1 ? await svKeptIds() : []);
    let n = 0;
    for (const r of use) {
      n += 1;
      svReady.words = `Saving drawing ${n} of ${use.length}…`;
      swPaint();
      let pages = 1;
      for (let page = 1; page <= Math.min(pages, SV_MAX_PAGES); page += 1) {
        pages = (await svKeepPage(r.id, page)).pages;
        if (session !== state.session) return;
      }
      keep.delete(r.id);
    }
    for (const g of swProject().drawings) for (const r of g.revisions) if (!r.in_use && keep.has(r.id)) {      // a replaced revision leaves the phone
      const old = (await siteStoreTx('sheets', 'readonly', s => s.getAllKeys())).filter(k => String(k).startsWith(r.id + ':'));
      for (const k of old) await siteStoreTx('sheets', 'readwrite', s => s.delete(k));
    }
    svReady.words = 'Ready. Snags, checklists and these drawings open without signal for 24 hours.';
  } catch (err) {
    svReady.words = err?.name === 'QuotaExceededError' ? 'This phone is full. Free some space and try again.' : err instanceof TypeError ? 'The signal dropped. Try again where it is better.' : err.message;
  }
  svReady.busy = false;
  svReady.kept = await svKeptIds();
  swPaint();
}

// ------------------------------------------------------------------ the register
function svTab(p) {
  const d = sw.data, offline = swOffline(), can = d.can_manage || state.user?.role === 'architect';
  if (!svReady.kept) { svReady.kept = new Set(); svKeptIds().then(ids => { if (ids.size) { svReady.kept = ids; swPaint(); } }); }
  const open = r => r.viewable ? `<button type="button" class="btn btn-secondary" data-sv="open" data-id="${Number(r.id)}">Open</button>` : r.has_file ? '<span class="muted">Open its file in Drawings and milestones</span>' : '<span class="muted">No file yet</span>';
  const rev = r => `<li class="sv-rev"><span><strong>${esc(r.revision)}</strong> ${r.in_use ? swChip('In use on site', 'ok') : r.replaced ? swChip('Replaced', 'bad') : swChip(({draft: 'Draft', in_review: 'In review', revision_requested: 'Sent back', approved: 'Approved', issued_gfc: 'Issued'})[r.status] || r.status, 'info')}
    ${r.in_use ? `<small class="muted">Marked by ${esc(r.issued_by)} ${esc(swTime(r.issued_at))}</small>` : ''}</span><span class="row-actions">${open(r)}
    ${can && !offline && !r.in_use && !r.replaced && r.has_file && r.status !== 'revision_requested' ? r.asked ? '<span class="muted">Waiting for approval</span>'
      : `<button type="button" class="btn btn-secondary" data-sv="use" data-id="${Number(r.id)}">${d.can_manage ? 'Mark for site use' : 'Ask to use on site'}</button>` : ''}</span></li>`;
  const cards = p.drawings.map(g => {
    const now = g.revisions.find(r => r.in_use), others = g.revisions.filter(r => !r.in_use);
    const pins = now ? now.pins.filter(x => { const s = p.snags.find(i => i.id === x.snag_id); return s && s.status !== 'Closed'; }).length : 0;
    return `<li class="sv-card"><div class="sv-top"><div><h3>${esc(g.no)}</h3><p>${esc(g.title)}</p></div>${now?.viewable ? `<button type="button" class="btn btn-primary" data-sv="open" data-id="${Number(now.id)}">Open ${esc(now.revision)}</button>` : ''}</div>
      <p class="sw-chips">${now ? swChip(`${now.revision} in use on site`, 'ok') : swChip('Nothing marked for site use', 'warn')}${pins ? `<span class="muted">${pins} open ${pins === 1 ? 'snag' : 'snags'}</span>` : ''}
      ${now?.review.length ? swChip(`${now.review.length} older ${now.review.length === 1 ? 'pin' : 'pins'} to check`, 'warn') : ''}${now && svReady.kept.has(now.id) ? swChip('On this phone', 'info') : ''}</p>
      ${g.choose ? '<p class="sw-back">More than one revision was marked issued before. Choose the one the site should use.</p>' : ''}
      <details class="sw-more"${now ? '' : ' open'}><summary>${now ? `All revisions (${g.revisions.length})` : 'Revisions'}</summary><ul class="sv-revs">${(now ? [now, ...others] : others).map(rev).join('')}</ul></details></li>`;
  }).join('');
  return `${offline || !p.drawings.some(g => g.in_use_id) ? '' : `<section class="sw-part sv-ready"><h2>Get ready for site</h2><p class="muted">Saves this site and its drawings in use on this phone, to work without signal.</p>
      <button type="button" class="btn btn-secondary sw-big" data-sv="ready"${svReady.busy ? ' disabled' : ''}>${icon('offline', 20)} ${svReady.busy ? 'Saving…' : 'Save on this phone'}</button>${svReady.words ? `<p class="sw-note" role="status">${esc(svReady.words)}</p>` : ''}</section>`}
    ${cards ? `<ul class="sw-list">${cards}</ul>` : `<p class="sw-none">No drawings are registered for this site yet. ${d.can_manage ? 'Add them in Drawings and milestones.' : ''}</p>`}`;
}

// ------------------------------------------------------------------ the viewer
const SVG = 'http://www.w3.org/2000/svg';
const svEl = (name, attrs = {}, into) => { const el = document.createElementNS(SVG, name); for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v); if (into) into.append(el); return el; };
let sv = null;          // {rev, group, page, view, sheets:[{meta, g, layer}], panes:[svg], mode, tap}

// One page as squares inside a <g>; draw() adds what the view needs and drops what it no longer needs.
function svLayer(meta, group) {
  const full = meta.levels.at(-1), shown = new Map();
  const base = svEl('g', {}, group), sharp = svEl('g', {}, group);
  const put = (n, t, into) => {
    const key = `${n}_${t.col}_${t.row}`;
    if (shown.has(key)) return key;
    const href = meta.src(n, t);
    if (href) shown.set(key, svEl('image', {x: t.x, y: t.y, width: t.w, height: t.h, href, preserveAspectRatio: 'none'}, into));
    return key;
  };
  for (const t of svTiles(meta.levels[0], full, meta.tile, {x: 0, y: 0, w: full.w, h: full.h})) put(0, t, base);
  return {meta, full, draw(view, px) {
    const n = svLevel(meta.levels, view.w / full.w, px * Math.min(2, window.devicePixelRatio || 1)), keep = new Set();
    if (n > 0) for (const t of svTiles(meta.levels[n], full, meta.tile, view)) keep.add(put(n, t, sharp));
    for (const [key, el] of shown) if (!key.startsWith('0_') && !keep.has(key) && (keep.size === 0 || shown.size > 90)) { el.remove(); shown.delete(key); }
  }};
}

function svFind(id) {
  for (const group of swProject().drawings) { const rev = group.revisions.find(r => r.id === id); if (rev) return {group, rev}; }
  return {};
}
async function svOpen(id, page = 1, view = null) {
  const {group, rev} = svFind(id);
  if (!rev) return;
  let box = document.getElementById('svBox');
  if (!box) {
    box = document.createElement('dialog');
    box.id = 'svBox';
    box.className = 'sv';
    box.setAttribute('aria-labelledby', 'svTitle');
    document.body.append(box);
    box.addEventListener('cancel', e => { e.preventDefault(); svBack(); });
    box.addEventListener('keydown', svKey);
  }
  sv = {rev, group, page, view, layers: [], panes: [], mode: 'view', turn: (sv?.turn || 0) + 1, pointers: new Map()};
  box.innerHTML = `<header class="sv-head"><div><h2 id="svTitle" tabindex="-1">${esc(rev.no)} <span>${esc(rev.revision)}</span></h2><p class="sw-chips">${rev.in_use ? swChip('In use on site', 'ok') : rev.replaced ? swChip('Replaced. Do not build from this', 'bad') : swChip('Not marked for site use', 'warn')}</p></div>
    <button type="button" class="sw-close" data-sv="close" aria-label="Close the drawing">${icon('close', 22)}</button></header><div class="sv-say" id="svSay" role="status"></div>
    <div class="sv-area" id="svArea"><div class="loading">Opening the drawing…</div></div><footer class="sv-foot" id="svFoot"></footer>`;
  if (!box.open) box.showModal();
  document.getElementById('svTitle').focus();
  await svShow();
}
async function svShow() {
  const turn = ++sv.turn;
  try {
    const meta = await svSheet(sv.rev.id, sv.page);
    if (!sv || turn !== sv.turn) return;
    sv.pages = meta.pages;
    svPanes([[[meta]]]);
    svFoot();
  } catch (err) { if (sv && turn === sv.turn) svProblem(err.message); }
}
function svProblem(message) {
  document.getElementById('svArea').innerHTML = `<div class="notice fail" role="alert"><span>${esc(message)}</span><button type="button" class="btn btn-secondary" data-sv="again">Try again</button></div>`;
}
// panes: one list of layers for each picture shown. A layer is [meta, matrix?]. All panes share one view.
function svPanes(panes) {
  const area = document.getElementById('svArea');
  area.replaceChildren();
  area.classList.toggle('sv-two', panes.length > 1);
  sv.panes = panes.map((layers, n) => {
    const svg = svEl('svg', {class: 'sv-page', tabindex: '0', role: 'img', 'aria-label': `${sv.rev.no} page ${sv.page}`}, area);
    const made = layers.map(([meta, lay]) => { const g = svEl('g', lay ? {transform: `matrix(${lay.join(' ')})`} : {}, svg); return {...svLayer(meta, g), lay}; });
    return {svg, layers: made, pins: svEl('g', {class: 'sv-pins'}, svg), n};
  });
  sv.full = sv.panes[0].layers[0].full;
  sv.view = null;
  svDraw();
  area.insertAdjacentHTML('beforeend', `<div class="sv-zoom"><button type="button" data-sv="in" aria-label="Zoom in">+</button><button type="button" data-sv="out" aria-label="Zoom out">−</button><button type="button" data-sv="fit" aria-label="Show the whole page">${icon('scope', 20)}</button></div>`);
}
let svFrame = 0;
const svSoon = () => { if (!svFrame) svFrame = requestAnimationFrame(() => { svFrame = 0; if (sv) svDraw(); }); };
function svDraw() {
  if (!sv?.panes.length) return;
  const box = sv.panes[0].svg.getBoundingClientRect(), shape = (box.width || 1) / (box.height || 1);
  // The whole page stays whole when the bar under it grows or the phone is turned.
  if (!sv.view || (sv.whole && sv.whole === sv.view)) sv.view = sv.whole = svFit(sv.full, shape);
  else if (Math.abs(sv.view.w / sv.view.h - shape) > 0.001) sv.view = svHold({...sv.view, h: sv.view.w / shape}, sv.full);
  const v = sv.view;
  for (const pane of sv.panes) {
    pane.svg.setAttribute('viewBox', `${v.x} ${v.y} ${v.w} ${v.h}`);
    for (const layer of pane.layers) {
      let seen = v;
      if (layer.lay) {                          // the same view in the newer sheet's own coordinates (a small turn is covered by the margin)
        const [a, b, , , e, f] = layer.lay, n = layer.lay[0] * layer.lay[3] - layer.lay[1] * layer.lay[2], at = (x, y) => [(layer.lay[3] * (x - e) - layer.lay[2] * (y - f)) / n, (a * (y - f) - b * (x - e)) / n];
        const c = [at(v.x, v.y), at(v.x + v.w, v.y), at(v.x, v.y + v.h), at(v.x + v.w, v.y + v.h)], xs = c.map(p => p[0]), ys = c.map(p => p[1]);
        seen = {x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...xs) - Math.min(...xs), h: Math.max(...ys) - Math.min(...ys)};
      }
      layer.draw(seen, box.width);
    }
    svPins(pane, v.w / (box.width || 1));
  }
  const clip = document.getElementById('svClipBox');
  if (clip) { clip.setAttribute('x', v.x + v.w * sv.split); clip.setAttribute('y', v.y); clip.setAttribute('width', v.w); clip.setAttribute('height', v.h); }
}

// ------------------------------------------------------------------ pins
function svPinList() {
  if (sv.mode === 'compare' && sv.hidePins) return [];
  if (sv.mode === 'review') return sv.checking ? [{...sv.checking, ghost: true}] : [];
  if (sv.mode === 'lineup') return (sv.marks || []).filter(m => m.which === sv.step % 2 || sv.step > 3).map(m => ({x: m.p[0] * SV_SCALE, y: m.p[1] * SV_SCALE, page: sv.page, mark: true}));
  const own = sv.rev.pins.filter(p => p.page === sv.page);
  return sv.mode === 'place' && sv.spot ? [...own, {...sv.spot, ghost: true}] : own;
}
function svPins(pane, unit) {
  const list = svPinList(), sign = JSON.stringify([list.map(p => [p.id, p.snag_id, p.x, p.y, p.ghost, p.mark]), sv.mode]);
  if (pane.sign !== sign) {
    pane.sign = sign;
    pane.pins.replaceChildren();
    pane.made = list.map(p => {
      const s = p.snag_id && swProject().snags.find(i => i.id === p.snag_id), words = s ? `${s.title}, ${s.status_word}` : p.title || (p.mark ? 'Marked point' : 'New snag');
      const g = svEl('g', {class: `sv-pin sv-pin-${p.mark ? 'mark' : p.ghost ? 'ghost' : s ? SV_TONE[s.status] || 'info' : 'info'}`, ...(p.ghost || p.mark ? {} : {tabindex: '0', role: 'button', 'data-sv-pin': p.snag_id || '', 'aria-label': words})}, pane.pins);
      svEl('title', {}, g).textContent = words;
      svEl('circle', {r: 22, class: 'sv-hit'}, g);
      if (p.mark) { svEl('path', {d: 'M-14 0H14M0 -14V14', class: 'sv-cross'}, g); svEl('circle', {r: 9, class: 'sv-ring'}, g); }
      else { svEl('path', {d: 'M0 0C-5 -7 -11 -12 -11 -20A11 11 0 0 1 11 -20C11 -12 5 -7 0 0Z', class: 'sv-drop'}, g); svEl('circle', {cx: 0, cy: -20, r: 4, class: 'sv-dot'}, g); }
      return {g, p};
    });
  }
  for (const {g, p} of pane.made) g.setAttribute('transform', `translate(${p.x / SV_SCALE * sv.full.w} ${p.y / SV_SCALE * sv.full.h}) scale(${unit})`);
}

// ------------------------------------------------------------------ the row under the drawing: what can be done now
const svSay = words => { const box = document.getElementById('svSay'); if (box) box.textContent = words; };
function svFoot() {
  const foot = document.getElementById('svFoot'), r = sv.rev, offline = swOffline();
  svSay('');
  const others = sv.group.revisions.filter(x => x.id !== r.id && x.viewable);
  const pages = sv.pages > 1 ? `<span class="sv-pages"><button type="button" class="btn btn-secondary" data-sv="page" data-by="-1"${sv.page <= 1 ? ' disabled' : ''} aria-label="Previous page">‹</button><span>Page ${sv.page} of ${sv.pages}</span>
    <button type="button" class="btn btn-secondary" data-sv="page" data-by="1"${sv.page >= sv.pages ? ' disabled' : ''} aria-label="Next page">›</button></span>` : '';
  if (sv.mode === 'view') {
    foot.innerHTML = `${r.in_use && r.review.length && !offline ? `<p class="sw-note">${r.review.length} ${r.review.length === 1 ? 'pin' : 'pins'} from an older revision. Check where ${r.review.length === 1 ? 'it goes' : 'they go'} on this one. <button type="button" class="btn btn-secondary" data-sv="review">Check pins</button></p>` : ''}
      ${pages}<span class="sv-acts">${r.replaced ? '' : `<button type="button" class="btn btn-primary" data-sv="place">${icon('snag', 18)} Report a snag here</button>`}${others.length && !offline ? '<button type="button" class="btn btn-secondary" data-sv="compare">Compare</button>' : ''}</span>`;
  }
  if (sv.mode === 'place') {
    svSay(sv.spot ? 'Tap again to change the place.' : 'Tap the place on the drawing. Zoom in first for a close spot.');
    foot.innerHTML = `<span class="sv-acts"><button type="button" class="btn btn-secondary" data-sv="stop">Cancel</button><button type="button" class="btn btn-primary" data-sv="placed"${sv.spot ? '' : ' disabled'}>Use this place</button></span>`;
  }
  if (sv.mode === 'review') {
    const p = sv.checking, s = p && swProject().snags.find(i => i.id === p.snag_id);
    if (!p) { sv.mode = 'view'; svFoot(); svDraw(); return; }
    svSay(`${sv.left} to check. ${s?.title || 'Snag'}${s?.place ? ', ' + s.place : ''}`);
    foot.innerHTML = sv.moving ? `<p class="muted">Tap where it goes on ${esc(r.revision)}.</p><span class="sv-acts"><button type="button" class="btn btn-secondary" data-sv="unmove">Back</button><button type="button" class="btn btn-primary" data-sv="decide" data-to="move"${sv.moved ? '' : ' disabled'}>Save new place</button></span>`
      : `<span class="sv-acts sv-three"><button type="button" class="btn btn-primary" data-sv="decide" data-to="same">Same place</button><button type="button" class="btn btn-secondary" data-sv="move">Move it</button><button type="button" class="btn btn-secondary" data-sv="decide" data-to="leave">Leave it out</button></span>
      <button type="button" class="btn btn-secondary" data-sv="stop">Stop checking</button>`;
  }
  if (sv.mode === 'compare') {
    foot.innerHTML = `<div class="sv-acts"><label class="sw-inline">With <select class="form-input" id="svAgainst">${others.map(x => `<option value="${Number(x.id)}"${x.id === sv.with.id ? ' selected' : ''}>${esc(x.revision)}${x.replaced ? ' (replaced)' : ''}</option>`).join('')}</select></label><label class="sw-tick"><input type="checkbox" id="svShowPins"${sv.hidePins ? '' : ' checked'}> Show snags</label></div>
      <div class="sw-choice" role="radiogroup" aria-label="How to compare">${[['overlay', 'Overlay'], ['slider', 'Slider'], ['side', 'Side by side']].map(([k, w]) => `<label><input type="radio" name="svHow" value="${k}"${sv.how === k ? ' checked' : ''}><span>${w}</span></label>`).join('')}</div>
      ${sv.how === 'overlay' ? '<p class="sv-key"><span class="sv-old">Removed</span><span class="sv-new">Added</span><span class="sv-same">No change</span></p>'
        : sv.how === 'slider' ? `<label class="sv-slide"><span>${esc(sv.older.revision)}</span><input type="range" id="svSplit" min="0" max="100" value="${Math.round(sv.split * 100)}" aria-label="Move between ${esc(sv.older.revision)} and ${esc(sv.newer.revision)}"><span>${esc(sv.newer.revision)}</span></label>`
        : `<p class="muted">${esc(sv.older.revision)} first, then ${esc(sv.newer.revision)}.</p>`}
      ${pages}<span class="sv-acts"><button type="button" class="btn btn-secondary" data-sv="lineup">Line up</button><button type="button" class="btn btn-secondary" data-sv="stop">Done comparing</button></span>`;
  }
  if (sv.mode === 'lineup') {
    const n = sv.step, which = n % 2 ? sv.newer : sv.older;
    svSay(`Step ${n + 1} of 4. ${n < 2 ? 'Tap a corner or column' : 'Tap a second one, far from the first,'} on ${which.revision}${n % 2 ? ': the same spot as before' : ''}.`);
    foot.innerHTML = `<span class="sv-acts"><button type="button" class="btn btn-secondary" data-sv="lineup-stop">Cancel</button><button type="button" class="btn btn-primary" data-sv="lineup-next"${sv.mark ? '' : ' disabled'}>${n === 3 ? 'Save line-up' : 'Next'}</button></span>`;
  }
}

// ------------------------------------------------------------------ comparing
async function svCompare() {
  const [older, newer] = sv.rev.id < sv.with.id ? [sv.rev, sv.with] : [sv.with, sv.rev], turn = ++sv.turn;
  Object.assign(sv, {older, newer, split: sv.split ?? 0.5});
  svFoot();
  svSay('Preparing the comparison…');
  try {
    if (sv.how === 'overlay') {
      const both = await svSheet(older.id, sv.page, newer.id, sv.page);
      if (!sv || turn !== sv.turn) return;
      sv.fit = both.fit;
      svPanes([[[both]]]);
    } else {
      const [a, b, both] = await Promise.all([svSheet(older.id, sv.page), svSheet(newer.id, sv.page), sv.fit === undefined ? svSheet(older.id, sv.page, newer.id, sv.page) : null]);
      if (!sv || turn !== sv.turn) return;
      if (both) sv.fit = both.fit;
      const lay = svLay(sv.fit, a.levels.at(-1), b.levels.at(-1));
      svPanes(sv.how === 'slider' ? [[[a], [b, lay]]] : [[[a]], [[b, lay]]]);
      if (sv.how === 'slider') {
        const clip = svEl('clipPath', {id: 'svClip', clipPathUnits: 'userSpaceOnUse'});
        svEl('rect', {id: 'svClipBox'}, clip);
        // The clip is on a wrapper in page coordinates, so the newer sheet's own turn and size do not change it.
        const svg = sv.panes[0].svg, wrap = svEl('g', {'clip-path': 'url(#svClip)'}), sheet = svg.children[1];
        svg.insertBefore(clip, svg.firstChild);
        svg.insertBefore(wrap, sheet);
        svEl('rect', {class: 'sv-paper', x: 0, y: 0, width: sv.full.w, height: sv.full.h}, wrap);
        wrap.append(sheet);
      }
      svDraw();
    }
    svSay(sv.fit ? 'Lined up with the points you marked.' : '');
  } catch (err) { if (sv && turn === sv.turn) { svSay(''); svProblem(err.message); } }
}
async function svLineupStep() {
  sv.mark = null;
  svFoot();
  const turn = ++sv.turn, meta = await svSheet((sv.step % 2 ? sv.newer : sv.older).id, sv.page);
  if (sv && turn === sv.turn) svPanes([[[meta]]]);
}

// ------------------------------------------------------------------ taps, pinch and keys
function svAt(e, pane) {
  const box = pane.svg.getBoundingClientRect();
  return {x: sv.view.x + (e.clientX - box.left) / box.width * sv.view.w, y: sv.view.y + (e.clientY - box.top) / box.height * sv.view.h};
}
const svShape = () => sv.view.w / sv.view.h;
function svTapped(at) {
  const inside = at.x >= 0 && at.y >= 0 && at.x <= sv.full.w && at.y <= sv.full.h;
  if (!inside) return;
  const x = Math.round(at.x / sv.full.w * SV_SCALE), y = Math.round(at.y / sv.full.h * SV_SCALE);
  if (sv.mode === 'place') { sv.spot = {x, y, page: sv.page}; svFoot(); }
  if (sv.mode === 'review' && sv.moving) { sv.checking = {...sv.checking, x, y, page: sv.page}; sv.moved = true; svFoot(); }
  if (sv.mode === 'lineup') { sv.mark = [at.x / sv.full.w, at.y / sv.full.h]; sv.marks = [...sv.marks.filter(m => m.step !== sv.step), {step: sv.step, which: sv.step % 2, p: sv.mark}]; svFoot(); }
  svDraw();
}
document.addEventListener('pointerdown', e => {
  const svg = e.target.closest?.('.sv-page');
  if (!svg || !sv) return;
  svg.setPointerCapture?.(e.pointerId);
  sv.pointers.set(e.pointerId, {x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, at: Date.now(), pin: e.target.closest('[data-sv-pin]')});
  if (sv.pointers.size > 1) sv.pinched = true;
});
document.addEventListener('pointermove', e => {
  const p = sv?.pointers.get(e.pointerId);
  if (!p || !sv.view) return;
  const pane = sv.panes.find(x => x.svg === e.target.closest('.sv-page')) || sv.panes[0], box = pane.svg.getBoundingClientRect(), k = sv.view.w / box.width;
  if (sv.pointers.size === 1) sv.view = svHold({...sv.view, x: sv.view.x - (e.clientX - p.x) * k, y: sv.view.y - (e.clientY - p.y) * k}, sv.full);
  else {
    const other = [...sv.pointers].find(([id]) => id !== e.pointerId)[1], far = (a, b) => Math.hypot(a.x - b.x, a.y - b.y) || 1, here = {x: e.clientX, y: e.clientY};
    sv.view = svZoom(sv.view, far(here, other) / far(p, other), svAt({clientX: (here.x + other.x) / 2, clientY: (here.y + other.y) / 2}, pane), sv.full, svShape());
  }
  p.x = e.clientX;
  p.y = e.clientY;
  svSoon();
});
function svUp(e) {
  const p = sv?.pointers.get(e.pointerId);
  if (!p) return;
  sv.pointers.delete(e.pointerId);
  const tapped = e.type === 'pointerup' && !sv.pinched && Math.hypot(e.clientX - p.sx, e.clientY - p.sy) < 10 && Date.now() - p.at < 600;
  if (!sv.pointers.size) sv.pinched = false;
  if (!tapped) return;
  if (p.pin && sv.mode === 'view') { svPinOpen(p.pin); return; }
  const pane = sv.panes.find(x => x.svg.contains(e.target)) || sv.panes[0];
  svTapped(svAt(e, pane));
}
document.addEventListener('pointerup', svUp);
document.addEventListener('pointercancel', svUp);
document.addEventListener('wheel', e => {
  const svg = e.target.closest?.('.sv-page');
  if (!svg || !sv?.view) return;
  e.preventDefault();
  sv.view = svZoom(sv.view, e.deltaY < 0 ? 1.2 : 1 / 1.2, svAt(e, sv.panes.find(p => p.svg === svg)), sv.full, svShape());
  svSoon();
}, {passive: false});
function svPinOpen(pin) {
  const id = Number(pin.dataset.svPin);
  if (id) swSnagOpen(id); else notify('This pin was made as a task. Open it from Tasks.');
}
function svKey(e) {
  if (!sv?.view) return;
  const pin = e.target.closest?.('[data-sv-pin]');
  if (pin && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); svPinOpen(pin); return; }
  if (!e.target.closest?.('.sv-page')) return;
  const middle = {x: sv.view.x + sv.view.w / 2, y: sv.view.y + sv.view.h / 2}, step = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key];
  if (step) sv.view = svHold({...sv.view, x: sv.view.x + step[0] * sv.view.w / 6, y: sv.view.y + step[1] * sv.view.h / 6}, sv.full);
  else if (e.key === '+' || e.key === '=') sv.view = svZoom(sv.view, 1.4, middle, sv.full, svShape());
  else if (e.key === '-') sv.view = svZoom(sv.view, 1 / 1.4, middle, sv.full, svShape());
  else if (e.key === 'Enter' && sv.mode !== 'view') svTapped(middle);            // without a pointer, the middle of the screen is the place
  else return;
  e.preventDefault();
  svSoon();
}
function svClose() { const box = document.getElementById('svBox'); sv = null; if (box?.open) { box.close(); box.replaceChildren(); } }
function svBack() {          // Escape steps out of what is being done first, then closes
  if (!sv || sv.mode === 'view') { svClose(); return; }
  const compare = sv.mode === 'lineup';
  Object.assign(sv, {spot: null, checking: null, moving: false});
  sv.mode = compare ? 'compare' : 'view';
  if (compare) svCompare(); else svShow();
}
async function svNextPin(first) {
  const left = sv.rev.review;
  sv.left = left.length;
  sv.checking = left[0] || null;
  Object.assign(sv, {moving: false, moved: false});
  if (sv.checking && sv.checking.page !== sv.page && sv.checking.page <= sv.pages) { sv.page = sv.checking.page; await svShow(); }
  svFoot();
  svDraw();
  if (!first && !sv?.checking) notify('Every pin is checked.');
}

document.addEventListener('click', async e => {
  const b = e.target.closest('[data-sv]');
  if (!b) return;
  const act = b.dataset.sv, id = Number(b.dataset.id);
  if (act === 'open') { svOpen(id); return; }
  if (act === 'ready') { svGetReady(); return; }
  if (act === 'use') {
    const {group, rev} = svFind(id), now = group.revisions.find(r => r.in_use), words = sw.data.can_manage;
    if (!await askConfirm(words ? `Mark ${rev.no} ${rev.revision} for site use?${now ? ` ${now.revision} will read Replaced on every phone.` : ''}` : `Ask a manager to put ${rev.no} ${rev.revision} in use on site?`, words ? 'Mark for site use' : 'Ask')) return;
    b.disabled = true;
    try {
      const r = await api('/api/site/save', {method: 'POST', body: JSON.stringify({kind: 'drawing_use', data: {project_id: sw.pid, drawing_id: id}, request_key: formRequestKey()})});
      notify(r.saved ? `${rev.no} ${rev.revision} is in use on site.` : 'Sent to a manager to approve.');
      await swLoad();
    } catch (err) { b.disabled = false; notify(swWhy(err), true); }
    return;
  }
  if (!sv) return;
  const middle = sv.view && {x: sv.view.x + sv.view.w / 2, y: sv.view.y + sv.view.h / 2};
  if (act === 'close') svClose();
  if (act === 'again') { if (sv.mode === 'compare') svCompare(); else svShow(); }
  if (act === 'in' || act === 'out') { sv.view = svZoom(sv.view, act === 'in' ? 1.6 : 1 / 1.6, middle, sv.full, svShape()); svDraw(); }
  if (act === 'fit') { sv.view = null; svDraw(); }
  if (act === 'page') { sv.page += Number(b.dataset.by); sv.fit = undefined; if (sv.mode === 'compare') svCompare(); else await svShow(); }
  if (act === 'place') { sv.mode = 'place'; sv.spot = null; svFoot(); svDraw(); }
  if (act === 'placed') {
    const pin = {drawing_id: sv.rev.id, page: sv.spot.page, x: sv.spot.x, y: sv.spot.y}, where = `${sv.rev.no} ${sv.rev.revision}, page ${sv.spot.page}`;
    sv.mode = 'view';
    sv.spot = null;
    svFoot();
    svDraw();
    swSnagForm({pin, where});
  }
  if (act === 'review') { sv.mode = 'review'; svNextPin(true); }
  if (act === 'move') { sv.moving = true; sv.moved = false; svFoot(); }
  if (act === 'unmove') { sv.checking = sv.rev.review[0]; sv.moving = false; svFoot(); svDraw(); }
  if (act === 'decide') {
    const to = b.dataset.to, p = sv.checking, rev = sv.rev.id;
    b.disabled = true;
    try {
      const made = await swSave('pin_review', {project_id: sw.pid, drawing_id: rev, decisions: [{pin_id: p.id, decision: to, ...(to === 'move' ? {page: sv.page, x: p.x, y: p.y} : {})}]}, formRequestKey());
      if (made) await swLoad();
      if (!sv) return;
      Object.assign(sv, svFind(rev));
      svNextPin();
    } catch (err) { b.disabled = false; notify(swWhy(err), true); }
  }
  if (act === 'compare') {
    const others = sv.group.revisions.filter(x => x.id !== sv.rev.id && x.viewable), older = others.filter(x => x.id < sv.rev.id).sort((x, y) => y.id - x.id)[0];
    Object.assign(sv, {mode: 'compare', how: 'overlay', with: older || others[0], fit: undefined, split: 0.5});
    svCompare();
  }
  if (act === 'stop') svBack();
  if (act === 'lineup') { Object.assign(sv, {mode: 'lineup', step: 0, marks: []}); svLineupStep().catch(err => svProblem(err.message)); }
  if (act === 'lineup-stop') svBack();
  if (act === 'lineup-next') {
    if (sv.step < 3) { sv.step += 1; svLineupStep().catch(err => svProblem(err.message)); return; }
    const at = n => sv.marks.find(m => m.step === n).p;
    b.disabled = true;
    try {
      await swSave('lineup', {project_id: sw.pid, drawing_id: sv.older.id, other_id: sv.newer.id, page: sv.page, other_page: sv.page, points: [at(0), at(2), at(1), at(3)]}, formRequestKey());
      Object.assign(sv, {mode: 'compare', fit: undefined});
      svCompare();
    } catch (err) { b.disabled = false; svSay(swWhy(err)); }
  }
});
document.addEventListener('change', e => {
  if (!sv) return;
  if (e.target.id === 'svAgainst') { sv.with = sv.group.revisions.find(r => r.id === Number(e.target.value)); sv.fit = undefined; svCompare(); }
  if (e.target.id === 'svShowPins') { sv.hidePins = !e.target.checked; svDraw(); }
  if (e.target.name === 'svHow') { sv.how = e.target.value; svCompare(); }
});
document.addEventListener('input', e => { if (sv && e.target.id === 'svSplit') { sv.split = Number(e.target.value) / 100; svSoon(); } });
window.addEventListener('resize', () => { if (sv) svSoon(); });

// ------------------------------------------------------------------ its place on the Site work screen
SW_TABS.splice(2, 0, ['drawings', 'Drawings']);
swMore.tabs.drawings = svTab;
// On a snag: the drawings it is placed on.
swMore.snag = s => {
  const on = [];
  for (const g of swProject().drawings || []) for (const r of g.revisions) for (const p of r.pins) if (p.snag_id === s.id && r.viewable) on.push([r, p]);
  return on.length ? `<div class="row-actions">${on.map(([r, p]) => `<button type="button" class="btn btn-secondary" data-sv-goto="${Number(r.id)}" data-page="${Number(p.page)}">${icon('visit', 18)} On ${esc(r.no)} ${esc(r.revision)}${r.replaced ? ' (replaced)' : ''}</button>`).join('')}</div>` : '';
};
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-sv-goto]');
  if (!b) return;
  await swSheetClose(true);
  svOpen(Number(b.dataset.svGoto), Number(b.dataset.page));
});
swMore.saved = () => { if (sv && sv.mode === 'view') { Object.assign(sv, svFind(sv.rev.id)); svFoot(); svDraw(); } };
