'use strict';
// The shared text helpers every screen uses. Loaded before app.js; each function reads app.js helpers (esc, inr, state) only when called.
// One place for: rupees from paise, a role check against the server's role lists, and date arithmetic on YYYY-MM-DD text.

// Rupees from whole paise. Options: empty (shown for a missing value, default shows ₹0), abs (drop the sign),
// fixed (always two decimals, as on a document).
function paiseText(paise, opts) {
  const o = opts && typeof opts === 'object' ? opts : {};   // a stray array index (from .map) is ignored
  if (o.empty !== undefined && (paise === null || paise === undefined || paise === '')) return o.empty;
  let rupees = Number(paise || 0) / 100;
  if (o.abs) rupees = Math.abs(rupees);
  if (o.fixed) return (rupees < 0 ? '-' : '') + '₹' + Math.abs(rupees).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
  return inr(rupees);
}

// Is this person's role on a server role list? `name` is a key of roles.py (for example 'APPROVER_ROLES'); the lists come
// from the server when someone signs in. The browser only decides what to show; the server re-checks every request.
function roleIn(name, role) {
  const list = state.roles && state.roles[name];
  return Array.isArray(list) && list.includes(arguments.length > 1 ? role : state.user?.role);
}

// A YYYY-MM-DD day moved forward by whole days (never backward), as YYYY-MM-DD ('' when the input is not a day).
function addDaysIso(iso, days) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return '';
  const d = new Date(iso + 'T00:00:00Z');
  if (Number.isNaN(d.getTime())) return '';
  d.setUTCDate(d.getUTCDate() + Math.max(0, Number(days) || 0));
  return d.toISOString().slice(0, 10);
}

const PE_HALVES = {first: 'first half', second: 'second half'};
function leaveCancellationPrompt({start, end, half}) {
  const dates = start === end ? dayText(start) : `${dayText(start)} to ${dayText(end)}`;
  const portion = half && PE_HALVES[half] ? `, ${PE_HALVES[half]}` : '';
  return `Ask to cancel your leave for ${dates}${portion}?`;
}

// The 10 digits of an Indian mobile number however it was pasted ("+91 98480 33001"), or '' when it is not one. Same rule as validators.py.
function phoneDigits(text) {
  const bare = String(text || '').replace(/\p{Cf}/gu, '').replace(/[\s\-()\u2010-\u2015\u2212]/g, '');
  const digits = bare.startsWith('+91') ? bare.slice(3) : bare.length === 12 && bare.startsWith('91') ? bare.slice(2) : bare.length === 11 && bare.startsWith('0') ? bare.slice(1) : bare;
  return /^[6-9]\d{9}$/.test(digits) ? digits : '';
}
