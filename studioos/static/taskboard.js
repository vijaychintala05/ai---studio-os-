/* The task board: drag a card to another stage with a mouse, pen or finger, and one shared way to move a task.
   The board sorts by the filter's order, not by hand, so a drop chooses the column only. The status menu on every card
   does the same move without dragging. The server still decides: a refused move puts the card back and says why. */
const tpDrag = {press: null, live: null, busy: new Set(), endedAt: 0};
const TP_DRAG_START_PX = 5;
const TP_TOUCH_HOLD_MS = 220;   // a finger that moves sooner is scrolling
const TP_EASE = 'cubic-bezier(0.22,1,0.36,1)';

const tpStill = () => typeof uiReducedMotion === 'function' && uiReducedMotion();
const tpBoardCards = () => [...document.querySelectorAll('#mainContent .tp-kanban .tp-task-card')];
const tpBoardCard = id => tpBoardCards().find(c => Number(c.dataset.recordId) === Number(id));

function tpBoardSnapshot() {
  const board = document.querySelector('#mainContent .tp-kanban');
  return board && {left: board.scrollLeft, top: window.scrollY, rects: new Map(tpBoardCards().map(c => [c.dataset.recordId, c.getBoundingClientRect()]))};
}

// Cards glide from where they were to where they are now, instead of jumping.
function tpBoardGlide(before) {
  const board = document.querySelector('#mainContent .tp-kanban');
  if (!before || !board) return;
  board.scrollLeft = before.left;
  window.scrollTo({top: before.top, behavior: 'instant'});   // a redraw must not move the page under the person
  if (tpStill()) return;
  for (const card of tpBoardCards()) {
    const was = before.rects.get(card.dataset.recordId);
    if (!was) continue;
    const is = card.getBoundingClientRect();
    const dx = was.left - is.left, dy = was.top - is.top;
    if (Math.abs(dx) + Math.abs(dy) < 2) continue;
    card.animate([{transform: `translate(${dx}px,${dy}px)`}, {transform: 'none'}], {duration: 280, easing: TP_EASE});
  }
}

function tpBoardCounts() {
  document.querySelectorAll('#mainContent .tp-kanban-col').forEach(col => {
    const n = col.querySelectorAll('.tp-task-card').length;
    const count = col.querySelector('.tp-kanban-count');
    if (count) count.textContent = String(n);
    const none = col.querySelector('.tp-kanban-empty');
    if (none) none.hidden = n > 0;
  });
}

/* The one way a status menu or a drop moves a task. */
async function tpMoveTask(id, nextStatus) {
  if (tpDrag.busy.has(id)) return;
  tpDrag.busy.add(id);
  let moved = false;
  let openDetails = false;
  try {
    const res = await api(`/api/tasks/${id}/transition`, {method: 'POST', body: JSON.stringify({status: nextStatus})});
    if (res.applied) {
      moved = true;
      notify(`Task moved to ${tpStatusWord(nextStatus)}.`);
    } else {
      notify(`Change request #${res.ticket_id} sent for approval. Track it in Inbox under Change requests.`);
    }
  } catch (err) {
    notify(err.message, true);
    openDetails = nextStatus === 'in_review' && String(err.message || '').toLowerCase().includes('evidence');
  }
  try {
    const before = tpBoardSnapshot();
    await refresh();
    tpBoardGlide(before);
    const card = tpBoardCard(id);
    if (card && moved) {
      card.classList.add('tp-card-landed');
      setTimeout(() => card.classList.remove('tp-card-landed'), 900);
    }
    if (openDetails) await openTaskDetailDrawer(id);
    else if (card && document.activeElement === document.body) card.focus({preventScroll: true});
  } finally {
    tpDrag.busy.delete(id);
  }
}

document.addEventListener('change', e => {
  const sel = e.target.closest && e.target.closest('[data-tp-move-id]');
  if (!sel) return;
  sel.disabled = true;
  tpMoveTask(Number(sel.dataset.tpMoveId), sel.value).finally(() => { sel.disabled = false; });
});

/* ---------------- Dragging ---------------- */
function tpDragStart() {
  const p = tpDrag.press;
  if (!p || !p.card.isConnected) { tpDrag.press = null; return; }
  clearTimeout(p.timer);
  const rect = p.card.getBoundingClientRect();
  const ghost = p.card.cloneNode(true);
  ghost.classList.add('tp-card-ghost');
  ghost.removeAttribute('tabindex');
  ghost.removeAttribute('data-record-id');
  ghost.setAttribute('aria-hidden', 'true');
  ghost.inert = true;
  ghost.style.width = `${rect.width}px`;
  document.body.append(ghost);
  p.card.classList.add('tp-card-source');
  document.body.classList.add('tp-dragging');
  p.card.closest('.tp-kanban').classList.add('tp-kanban-live');
  tpDrag.live = {...p, ghost, dx: p.x - rect.left, dy: p.y - rect.top, col: null, frame: 0};
  tpDrag.press = null;
  if (p.touch && navigator.vibrate) navigator.vibrate(12);
  tpDragPaint();
}

// Runs while a card is held: follows the pointer, marks the column under it, and scrolls near an edge.
function tpDragPaint() {
  const d = tpDrag.live;
  if (!d) return;
  if (!document.querySelector('#mainContent .tp-kanban')) { tpDragEnd(false); return; }   // the screen changed under the held card
  d.ghost.style.transform = `translate3d(${d.x - d.dx}px,${d.y - d.dy}px,0)${tpStill() ? '' : ' rotate(2deg)'}`;
  const under = document.elementFromPoint(d.x, d.y);
  let col = under && under.closest('.tp-kanban-col[data-tp-drop]');
  if (col && col.dataset.kanbanCol === d.from) col = null;
  if (col !== d.col) {
    d.col?.classList.remove('tp-col-over');
    col?.classList.add('tp-col-over');
    d.col = col;
  }
  const board = document.querySelector('#mainContent .tp-kanban');
  if (board) {
    const r = board.getBoundingClientRect();
    if (d.x > r.right - 56) board.scrollLeft += 12;
    else if (d.x < r.left + 56) board.scrollLeft -= 12;
  }
  if (d.y > window.innerHeight - 64) window.scrollBy(0, 12);
  else if (d.y < 64) window.scrollBy(0, -12);
  d.frame = requestAnimationFrame(tpDragPaint);
}

function tpDragClean(d) {
  cancelAnimationFrame(d.frame);
  d.col?.classList.remove('tp-col-over');
  document.querySelector('.tp-kanban-live')?.classList.remove('tp-kanban-live');
  document.body.classList.remove('tp-dragging');
}

// The held card settles into its place, then the real card is shown there.
function tpDragSettle(d, card) {
  const done = () => { d.ghost.remove(); card?.classList.remove('tp-card-source'); };
  if (!card || !card.isConnected || tpStill()) return done();
  const to = card.getBoundingClientRect();
  const run = d.ghost.animate([{transform: d.ghost.style.transform}, {transform: `translate3d(${to.left}px,${to.top}px,0) rotate(0deg)`}],
    {duration: 220, easing: TP_EASE, fill: 'forwards'});
  run.onfinish = done;
  run.oncancel = done;
}

function tpDragEnd(drop) {
  clearTimeout(tpDrag.press?.timer);
  tpDrag.press = null;
  const d = tpDrag.live;
  if (!d) return;
  tpDrag.live = null;
  tpDrag.endedAt = Date.now();
  tpDragClean(d);
  const card = d.card.isConnected ? d.card : tpBoardCard(d.id);
  const col = drop && d.col?.isConnected ? d.col : null;
  if (!col || !card) { tpDragSettle(d, card); return; }
  const before = tpBoardSnapshot();
  before.rects.delete(String(d.id));
  col.querySelector('.tp-kanban-head').after(card);   // shown at once; the server's answer confirms it or puts it back
  const menu = card.querySelector('[data-tp-move-id]');
  if (menu) menu.value = col.dataset.kanbanCol;
  tpBoardCounts();
  tpBoardGlide(before);
  tpDragSettle(d, card);
  tpMoveTask(d.id, col.dataset.kanbanCol);
}

document.addEventListener('pointerdown', e => {
  const card = e.target.closest && e.target.closest('.tp-kanban .tp-task-card[data-tp-drag]');
  if (!card || e.button !== 0 || !e.isPrimary || tpDrag.live || e.target.closest('button, a, select, input, textarea, label')) return;
  const id = Number(card.dataset.recordId);
  if (tpDrag.busy.has(id)) return;
  const touch = e.pointerType === 'touch';
  tpDrag.press = {card, id, from: card.closest('.tp-kanban-col').dataset.kanbanCol, pointer: e.pointerId, touch, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY};
  if (touch) tpDrag.press.timer = setTimeout(tpDragStart, TP_TOUCH_HOLD_MS);
});
document.addEventListener('pointermove', e => {
  const d = tpDrag.live || tpDrag.press;
  if (!d || e.pointerId !== d.pointer) return;
  d.x = e.clientX;
  d.y = e.clientY;
  if (tpDrag.live || Math.hypot(d.x - d.x0, d.y - d.y0) < TP_DRAG_START_PX) return;
  if (d.touch) { clearTimeout(d.timer); tpDrag.press = null; } else tpDragStart();
});
document.addEventListener('pointerup', e => {
  const d = tpDrag.live || tpDrag.press;
  if (!d || e.pointerId !== d.pointer) return;
  if (tpDrag.live) { cancelAnimationFrame(d.frame); d.x = e.clientX; d.y = e.clientY; tpDragPaint(); }
  tpDragEnd(true);
});
document.addEventListener('pointercancel', () => tpDragEnd(false));
window.addEventListener('blur', () => tpDragEnd(false));
document.addEventListener('touchmove', e => { if (tpDrag.live && e.cancelable) e.preventDefault(); }, {passive: false});
document.addEventListener('contextmenu', e => { if (tpDrag.live || tpDrag.press?.touch) e.preventDefault(); });
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || !tpDrag.live) return;
  e.preventDefault();
  e.stopPropagation();
  tpDragEnd(false);
}, true);
// Letting go of a card must not also open it.
document.addEventListener('click', e => {
  if (Date.now() - tpDrag.endedAt < 80 && e.target.closest && e.target.closest('.tp-kanban')) { e.preventDefault(); e.stopPropagation(); }
}, true);

// Opening the board or the cards brings them in one after another, once.
document.addEventListener('click', e => {
  if (!(e.target.closest && e.target.closest('[data-tp-view="kanban"], [data-tp-view="card"]')) || tpStill()) return;
  document.querySelectorAll('#mainContent .tp-task-card').forEach((card, i) => card.animate(
    [{opacity: 0, transform: 'translateY(8px)'}, {opacity: 1, transform: 'none'}],
    {duration: 260, delay: Math.min(i, 10) * 25, easing: TP_EASE, fill: 'backwards'}));
});
