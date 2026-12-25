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
  // Measure everything first, then move: mixing the two makes the browser lay the page out again for every card.
  const seen = r => r.bottom > 0 && r.top < window.innerHeight && r.right > 0 && r.left < window.innerWidth;
  const moves = tpBoardCards().map(card => ({card, was: before.rects.get(card.dataset.recordId), is: card.getBoundingClientRect()}))
    .filter(m => m.was && (seen(m.was) || seen(m.is)) && Math.abs(m.was.left - m.is.left) + Math.abs(m.was.top - m.is.top) >= 2);
  moves.forEach(({card, was, is}) => card.animate([{transform: `translate(${was.left - is.left}px,${was.top - is.top}px)`}, {transform: 'none'}], {duration: 240, easing: TP_EASE}));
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

// Every copy of a task the page holds: the task list, and the open project's own list.
function tpTaskRecords(id) {
  const project = state.pp?.data?.data?.tasks;
  return [state.tasks, project?.all_items, project?.items].flatMap(list => Array.isArray(list) ? list : []).filter(t => Number(t.id) === Number(id));
}

/* Puts one card in the column for its stage, in the order the board is sorted by, and redraws that card only.
   False when this card is not on a board on screen. */
function tpBoardPlace(id, status) {
  const card = tpBoardCard(id), col = document.querySelector(`#mainContent .tp-kanban-col[data-kanban-col="${status}"]`);
  const records = tpTaskRecords(id);
  if (!card || !col || !records.length) return false;
  records.forEach(t => { t.status = status; });
  tpFoldLane(status, false);                                                     // a folded stage opens, so the card can be seen
  const context = document.querySelector('#mainContent [data-tp-view]')?.dataset.tpCtx || 'global';
  const held = card.classList.contains('tp-card-source');
  const fresh = document.createElement('template');
  fresh.innerHTML = tpTaskCardHtml(records[0], {showProject: context === 'global', canAct: true, showMove: true});
  card.className = fresh.content.firstElementChild.className + (held ? ' tp-card-source' : '');
  card.innerHTML = fresh.content.firstElementChild.innerHTML;
  const there = [...col.querySelectorAll('.tp-task-card')].filter(c => c !== card);
  const order = {status: 'all', priority: 'all', taskType: 'all', sort: tpViewPrefs.filters[context]?.sort || 'due'};
  const pool = context === 'project' ? state.pp?.data?.data?.tasks?.all_items || state.tasks : state.tasks;
  const ids = new Set([Number(id), ...there.map(c => Number(c.dataset.recordId))]);
  const sorted = tpApplyInlineFilters((pool || []).filter(t => ids.has(Number(t.id))), order, context).map(t => Number(t.id));
  const after = new Set(sorted.slice(sorted.indexOf(Number(id)) + 1));
  const next = there.find(c => after.has(Number(c.dataset.recordId)));
  if (next) next.before(card); else (there[there.length - 1] || col.querySelector('.tp-kanban-head')).after(card);
  tpBoardCounts();
  return true;
}

/* After a move, the counts and lists on other screens catch up in the background. Nothing on this screen is drawn again. */
let tpSyncTimer = 0;
function tpQuietSync() {
  clearTimeout(tpSyncTimer);
  tpSyncTimer = setTimeout(async () => {
    if (tpDrag.live || tpDrag.busy.size) return tpQuietSync();
    const session = state.session, project = state.view === 'project' ? state.pp?.id : null, page = ticketPageKey();
    const paths = ['tasks', 'summary', 'work-queue', page, ...(project ? [`projects/${project}/page`] : [])];
    const got = await Promise.allSettled(paths.map(path => api('/api/' + path)));
    if (session !== state.session) return;
    if (tpDrag.live || tpDrag.busy.size) return tpQuietSync();                   // a newer move is on its way: these answers are already old
    const value = i => got[i]?.status === 'fulfilled' ? got[i].value : null;
    if (value(0)) state.tasks = value(0);
    if (value(1)) state.summary = value(1);
    if (value(2)) state.workQueue = value(2);
    if (value(3) && page === ticketPageKey()) { state.tickets = value(3); state.loadedTicketPage = page; }
    if (value(4) && state.pp?.id === project) {
      state.pp.data = value(4);
      const d = value(4).data?.tasks, line = document.querySelector('#mainContent .pp-task-sum');
      if (d && line) line.textContent = `${Number(d.open)} open, ${Number(d.overdue)} overdue, ${Number(d.done)} done`;
    }
    if (state.home) state.home.data = null;                                    // Home loads its own figures again when it is opened
    if (typeof navRefresh === 'function') navRefresh();
  }, 900);
}

/* The one way a status menu or a drop moves a task. `from` is the stage the card stood in before it was moved. */
async function tpMoveTask(id, nextStatus, from) {
  if (tpDrag.busy.has(id)) return;
  tpDrag.busy.add(id);
  const place = status => {
    const before = tpBoardSnapshot();
    if (!tpBoardPlace(id, status)) return false;
    tpBoardGlide(before);
    return true;
  };
  let moved = false;
  let openDetails = false;
  try {
    const why = nextStatus === 'blocked' ? await tpAskBlocked() : '';         // Cancel puts the task back where it was
    const res = why === null ? null : await api(`/api/tasks/${id}/transition`, {method: 'POST', body: JSON.stringify({status: nextStatus, ...(why && {note: why})})});
    if (!res) {
      // nothing was asked for, so nothing is said
    } else if (res.applied) {
      moved = true;
      notify(`Task moved to ${tpStatusWord(nextStatus)}.`);
    } else {
      notify(res.repeat ? `This is already waiting for approval (change request #${res.ticket_id}).` : `Change request #${res.ticket_id} sent for approval. Track it in Inbox under Change requests.`);
    }
  } catch (err) {
    notify(err.message, true);
    openDetails = nextStatus === 'in_review' && String(err.message || '').toLowerCase().includes('evidence');
  }
  try {
    // On a board only the card moves. A list or a card grid has no column to move it to, so that is drawn again.
    const stays = !moved && tpBoardCard(id)?.closest('.tp-kanban-col').dataset.kanbanCol === from;
    if (from && (moved && tpBoardCard(id)?.closest('.tp-kanban-col').dataset.kanbanCol === nextStatus || stays || place(moved ? nextStatus : from))) {
      const menu = tpBoardCard(id)?.querySelector('[data-tp-move-id]');
      if (menu && stays) menu.value = from;
      tpQuietSync();
    } else await refresh();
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
  tpMoveTask(Number(sel.dataset.tpMoveId), sel.value, sel.closest('.tp-kanban-col')?.dataset.kanbanCol).finally(() => { sel.disabled = false; });
});

/* ---------------- Dragging ---------------- */
function tpDragStart() {
  const p = tpDrag.press;
  if (!p || !p.card.isConnected) { tpDrag.press = null; return; }
  clearTimeout(p.timer);
  const rect = p.card.getBoundingClientRect(), board = p.card.closest('.tp-kanban');
  const ghost = p.card.cloneNode(true);
  ghost.classList.add('tp-card-ghost');
  ghost.removeAttribute('tabindex');
  ghost.removeAttribute('data-record-id');
  ghost.setAttribute('aria-hidden', 'true');
  ghost.inert = true;
  ghost.style.width = `${rect.width}px`;
  ghost.style.transform = `translate3d(${rect.left}px,${rect.top}px,0)`;
  const shield = document.createElement('div');           // carries the grabbing hand, so no other element has to change
  shield.className = 'tp-drag-shield';
  tpDrag.live = {...p, ghost, shield, board, dx: p.x - rect.left, dy: p.y - rect.top, col: null, frame: 0, still: tpStill()};
  tpDragMeasure(tpDrag.live);
  tpDrag.press = null;
  document.body.append(shield, ghost);
  p.card.classList.add('tp-card-source');
  board.classList.add('tp-kanban-live');
  if (p.touch && navigator.vibrate) navigator.vibrate(12);
  tpDragPaint();
}

// Where the board and its columns are, measured once: while a card is held only scrolling moves them.
function tpDragMeasure(d) {
  const r = d.board.getBoundingClientRect(), sx = d.board.scrollLeft, sy = window.scrollY;
  d.area = {left: r.left, right: r.right, top: r.top + sy, bottom: r.bottom + sy, sx, sy, max: d.board.scrollWidth - d.board.clientWidth};
  d.cols = [...d.board.querySelectorAll('.tp-kanban-col[data-tp-drop]')].filter(el => el.dataset.kanbanCol !== d.from)
    .map(el => { const c = el.getBoundingClientRect(); return {el, left: c.left + sx, right: c.right + sx, top: c.top + sy, bottom: c.bottom + sy}; });
}

const tpDragAsk = d => { if (!d.frame) d.frame = requestAnimationFrame(tpDragPaint); };

// Follows the pointer, marks the column under it, and scrolls near an edge. Runs when the pointer moves, not all the time.
function tpDragPaint() {
  const d = tpDrag.live;
  if (!d) return;
  d.frame = 0;
  if (!d.board.isConnected) { tpDragEnd(false); return; }   // the screen changed under the held card
  d.ghost.style.transform = `translate3d(${d.x - d.dx}px,${d.y - d.dy}px,0)${d.still ? '' : ' rotate(2deg)'}`;
  const a = d.area, y = d.y + a.sy;
  const over = d.x >= a.left && d.x <= a.right && y >= a.top && y <= a.bottom;
  const col = over ? d.cols.find(c => d.x + a.sx >= c.left && d.x + a.sx <= c.right && y >= c.top && y <= c.bottom)?.el || null : null;
  if (col !== d.col) {
    d.col?.classList.remove('tp-col-over');
    col?.classList.add('tp-col-over');
    d.col = col;
  }
  const sideways = d.x > a.right - 56 && a.sx < a.max ? 12 : d.x < a.left + 56 && a.sx > 0 ? -12 : 0;
  const down = d.y > window.innerHeight - 64 ? 12 : d.y < 64 && a.sy > 0 ? -12 : 0;
  if (sideways) d.board.scrollLeft += sideways;
  if (down) window.scrollBy({top: down, behavior: 'instant'});
  if (sideways || down) tpDragAsk(d);
}
document.addEventListener('scroll', () => {
  const d = tpDrag.live;
  if (!d) return;
  d.area.sx = d.board.scrollLeft;
  d.area.sy = window.scrollY;
  tpDragAsk(d);
}, {capture: true, passive: true});
window.addEventListener('resize', () => { if (tpDrag.live) tpDragMeasure(tpDrag.live); });

function tpDragClean(d) {
  cancelAnimationFrame(d.frame);
  d.col?.classList.remove('tp-col-over');
  d.board.classList.remove('tp-kanban-live');
  d.shield.remove();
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
  const status = col.dataset.kanbanCol;
  tpBoardPlace(d.id, status);   // shown at once; the server's answer confirms it or puts it back
  tpBoardGlide(before);
  tpDragSettle(d, card);
  tpMoveTask(d.id, status, d.from);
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
  if (tpDrag.live) { tpDragAsk(d); return; }
  if ( Math.hypot(d.x - d.x0, d.y - d.y0) < TP_DRAG_START_PX) return;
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
