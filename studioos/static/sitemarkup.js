'use strict';
/* Drawing over a photo: arrow, circle, box, free line and words in three colours, with undo and clear. The photo itself is never changed;
   the marks are kept beside it and drawn over it with SVG (no inline styles, strict CSP). On a photo that is not sent yet the marks travel
   with it, so this works without signal. Loaded after sitework.js. */

const MK_TOOLS = [['arrow', 'Arrow'], ['circle', 'Circle'], ['box', 'Box'], ['line', 'Draw'], ['text', 'Words']];
const MK_COLOURS = ['Red', 'Yellow', 'Blue'];

// ------------------------------------------------------------------ shapes (pure, tested with node)
// Whole numbers on a photo that is 1000 wide and `height` high.
const mkPoint = (x, y, height) => [Math.round(Math.min(1000, Math.max(0, x))), Math.round(Math.min(height, Math.max(0, y)))];
function mkArrow([x1, y1, x2, y2]) {          // the shaft and a head that keeps its size on long and short arrows
  const long = Math.hypot(x2 - x1, y2 - y1) || 1, size = Math.min(46, long * 0.5), turn = Math.atan2(y2 - y1, x2 - x1);
  const at = a => `${(x2 - size * Math.cos(turn + a)).toFixed(1)} ${(y2 - size * Math.sin(turn + a)).toFixed(1)}`;
  return `M${x1} ${y1}L${x2} ${y2}M${at(0.5)}L${x2} ${y2}L${at(-0.5)}`;
}
function mkSimplify(points, gap = 6) {        // a free line keeps a point only where the finger really moved, 200 at most
  let kept = points.filter((p, i) => i === 0 || i === points.length - 1);
  if (points.length > 2) {
    kept = [points[0]];
    for (const p of points.slice(1, -1)) if (Math.hypot(p[0] - kept.at(-1)[0], p[1] - kept.at(-1)[1]) >= gap) kept.push(p);
    kept.push(points.at(-1));
  }
  if (kept.length > 200) { const step = (kept.length - 1) / 199; kept = Array.from({length: 200}, (_, i) => kept[Math.round(i * step)]); }
  return kept.flat();
}
function mkUseful(shape) {                    // a tap that did not become a mark is dropped
  if (shape.t === 'text') return !!shape.s?.trim();
  if (shape.t === 'line') return shape.p.length >= 4 && Math.hypot(shape.p.at(-2) - shape.p[0], shape.p.at(-1) - shape.p[1]) + shape.p.length > 14;
  return Math.hypot(shape.p[2] - shape.p[0], shape.p[3] - shape.p[1]) > 14;
}
function mkShapeHtml(s, escape) {
  const c = `mk-c${Number(s.c)}`, [a, b, x, y] = s.p.map(Number);
  if (s.t === 'text') return `<text class="mk-words ${c}" x="${a}" y="${b}">${escape(s.s)}</text>`;
  const d = s.t === 'arrow' ? mkArrow([a, b, x, y]) : s.t === 'line' ? s.p.reduce((out, v, i) => out + (i % 2 ? ' ' : i ? 'L' : 'M') + Number(v), '') : '';
  const body = s.t === 'circle' ? n => `<ellipse class="${n}" cx="${(a + x) / 2}" cy="${(b + y) / 2}" rx="${Math.abs(x - a) / 2}" ry="${Math.abs(y - b) / 2}"/>`
    : s.t === 'box' ? n => `<rect class="${n}" x="${Math.min(a, x)}" y="${Math.min(b, y)}" width="${Math.abs(x - a)}" height="${Math.abs(y - b)}"/>` : n => `<path class="${n}" d="${d}"/>`;
  return body('mk-edge') + body(`mk-ink ${c}`);          // a white edge keeps every colour readable on any photo
}
// The marks over a photo that fills its box (object-fit: cover is "slice"; a whole photo is "meet").
function mkOver(markup, fit = 'slice') {
  return markup?.shapes?.length ? `<svg class="mk-over" viewBox="0 0 1000 ${Number(markup.height)}" preserveAspectRatio="xMidYMid ${fit}" aria-hidden="true">${markup.shapes.map(s => mkShapeHtml(s, esc)).join('')}</svg>` : '';
}

// ------------------------------------------------------------------ the photo, large, with its marks
let mk = null;          // {src, height, shapes, undone, tool, colour, edit, save, live}
function mkBox() {
  let box = document.getElementById('mkBox');
  if (!box) {
    box = document.createElement('dialog');
    box.id = 'mkBox';
    box.className = 'sv mk';
    box.setAttribute('aria-label', 'Photo');
    document.body.append(box);
    box.addEventListener('cancel', e => { e.preventDefault(); mkClose(); });
  }
  return box;
}
// photo: {url, markup}. save: null when it may only be looked at, else async markup => the photo's new marks.
async function mkOpen(photo, save, edit = false) {
  const box = mkBox(), img = new Image();
  box.innerHTML = '<div class="loading">Opening the photo…</div>';
  if (!box.open) box.showModal();
  try { await new Promise((yes, no) => { img.onload = yes; img.onerror = no; img.src = photo.url; }); }
  catch (e) { box.close(); notify('This photo needs signal.', true); return; }
  const height = photo.markup?.height || Math.min(10000, Math.max(100, Math.round(1000 * img.naturalHeight / img.naturalWidth)));
  mk = {photo, height, shapes: structuredClone(photo.markup?.shapes || []), tool: 'arrow', colour: 0, edit, save, live: null, changed: false};
  mkPaint();
}
function mkPaint() {
  const box = mkBox();
  box.innerHTML = `<header class="sv-head"><h2 id="mkTitle" tabindex="-1">${mk.edit ? 'Draw on the photo' : 'Photo'}</h2><button type="button" class="sw-close" data-mk="close" aria-label="Close">${icon('close', 22)}</button></header>
    <div class="sv-area"><svg id="mkPage" class="mk-page${mk.edit ? ' mk-edit' : ''}" viewBox="0 0 1000 ${mk.height}" role="img" aria-label="${mk.edit ? 'The photo. Draw with a finger or the mouse' : 'The photo with its marks'}"><image href="${esc(mk.photo.url)}" x="0" y="0" width="1000" height="${mk.height}" preserveAspectRatio="none"/><g id="mkMarks"></g></svg></div>
    <footer class="sv-foot">${mk.edit ? `<div class="sw-choice" role="radiogroup" aria-label="Tool">${MK_TOOLS.map(([k, w]) => `<label><input type="radio" name="mkTool" value="${k}"${mk.tool === k ? ' checked' : ''}><span>${w}</span></label>`).join('')}</div>
      <div class="sv-acts mk-row"><span class="mk-colours" role="radiogroup" aria-label="Colour">${MK_COLOURS.map((w, n) => `<label><input type="radio" name="mkColour" value="${n}"${mk.colour === n ? ' checked' : ''} aria-label="${w}"><span class="mk-dot mk-c${n}"></span></label>`).join('')}</span>
      <button type="button" class="btn btn-secondary" data-mk="undo">Undo</button><button type="button" class="btn btn-secondary" data-mk="clear">Clear</button></div>
      <div class="sv-acts"><button type="button" class="btn btn-primary" data-mk="save">Save marks</button></div>`
      : mk.save ? `<div class="sv-acts"><button type="button" class="btn btn-secondary" data-mk="edit">${mk.shapes.length ? 'Change the marks' : 'Draw on this photo'}</button></div>` : ''}</footer>`;
  mkMarks();
  document.getElementById('mkTitle').focus();
}
function mkMarks() {
  document.getElementById('mkMarks').innerHTML = [...mk.shapes, ...(mk.live && mk.live.t !== 'text' && mk.live.p.length >= 4 ? [mk.live] : [])].map(s => mkShapeHtml(s, esc)).join('');
  for (const key of ['undo', 'clear']) { const b = mkBox().querySelector(`[data-mk="${key}"]`); if (b) b.disabled = !mk.shapes.length; }
}
async function mkClose() {
  if (mk?.changed && !await askConfirm('Close without saving the marks?', 'Close')) return;
  mk = null;
  mkBox().close();
  mkBox().replaceChildren();
}
function mkAt(e) {
  const svg = document.getElementById('mkPage'), p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse());
  return mkPoint(p.x, p.y, mk.height);
}
document.addEventListener('pointerdown', e => {
  const svg = e.target.closest?.('.mk-edit');
  if (!svg || !mk || mk.live) return;
  svg.setPointerCapture?.(e.pointerId);
  const at = mkAt(e);
  mk.live = {t: mk.tool, c: mk.colour, p: mk.tool === 'text' || mk.tool === 'line' ? at : [...at, ...at], id: e.pointerId, path: [at]};
});
document.addEventListener('pointermove', e => {
  if (!mk?.live || mk.live.id !== e.pointerId) return;
  const at = mkAt(e);
  if (mk.live.t === 'line') { mk.live.path.push(at); mk.live.p = mk.live.path.flat(); }
  else if (mk.live.t !== 'text') mk.live.p = [...mk.live.p.slice(0, 2), ...at];
  mkMarks();
});
async function mkDone(e) {
  const live = mk?.live;
  if (!live || live.id !== e.pointerId) return;
  mk.live = null;
  if (e.type === 'pointerup') {
    let shape = {t: live.t, c: live.c, p: live.t === 'line' ? mkSimplify(live.path) : live.p};
    if (live.t === 'text') {
      const words = await requestDialog('Words on the photo', {initial: '', action: 'Add', maxLength: 60, hint: '60 letters at most'});
      if (!mk) return;
      shape = {...shape, s: String(words || '').trim().slice(0, 60)};
    }
    if (mkUseful(shape)) {
      if (mk.shapes.length >= 40) notify('40 marks is the most one photo can hold.', true);
      else { mk.shapes.push(shape); mk.changed = true; }
    }
  }
  mkMarks();
}
document.addEventListener('pointerup', mkDone);
document.addEventListener('pointercancel', mkDone);
document.addEventListener('change', e => {
  if (!mk) return;
  if (e.target.name === 'mkTool') mk.tool = e.target.value;
  if (e.target.name === 'mkColour') mk.colour = Number(e.target.value);
});
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-mk]');
  if (!b || !mk) return;
  const act = b.dataset.mk;
  if (act === 'close') mkClose();
  if (act === 'edit') { mk.edit = true; mkPaint(); }
  if (act === 'undo') { mk.shapes.pop(); mk.changed = true; mkMarks(); }
  if (act === 'clear') { mk.shapes = []; mk.changed = true; mkMarks(); }
  if (act === 'save') {
    b.disabled = true;
    try {
      await mk.save({height: mk.height, shapes: mk.shapes});
      mk.changed = false;
      mkClose();
    } catch (err) { b.disabled = false; notify(swWhy(err), true); }
  }
});

// ------------------------------------------------------------------ its place on the Site work screen
function mkFind(kind, id) {
  const p = swProject();
  if (kind === 'snag') { for (const s of p.snags) { const ph = s.photos.find(x => x.id === id); if (ph) return {photo: ph, settled: s.status === 'Closed'}; } return null; }
  for (const o of [...p.reports, ...p.checks]) { const ph = o.photos.find(x => x.id === id); if (ph) return {photo: ph, settled: false}; }
  return null;
}
swMore.over = mkOver;
swMore.photo = b => {
  if (b.dataset.n !== undefined) {                       // a photo on the open form: the marks travel with it
    const chosen = swSheetPhotos[Number(b.dataset.n)];
    mkOpen(chosen, async markup => { chosen.markup = markup.shapes.length ? markup : null; swStrips(); }, true);
    return;
  }
  const kind = b.dataset.kind, id = Number(b.dataset.id), found = mkFind(kind, id);
  if (!found) return;
  const save = swOffline() || found.settled ? null : async markup => {
    const r = await api('/api/site/markups', {method: 'POST', body: JSON.stringify({photo_kind: kind, photo_id: id, markup})});
    found.photo.markup = r.markup;
    document.querySelectorAll(`[data-sw="photo"][data-kind="${kind}"][data-id="${id}"]`).forEach(x => { x.querySelector('.mk-over')?.remove(); x.querySelector('img')?.insertAdjacentHTML('afterend', mkOver(r.markup)); });
    notify('Marks saved.');
  };
  mkOpen(found.photo, save);
};
