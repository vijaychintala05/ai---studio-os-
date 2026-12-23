'use strict';
/* Theme choice: match the device (until one is picked), light, dark or sunlight. Loaded in <head> so the theme is set before the page paints.
   The choice is kept in this browser only; storage may be blocked, so every access is guarded. */
(function () {
  var THEMES = ['light', 'dark', 'sunlight'];
  function systemTheme() {
    try { return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'; } catch (e) { return 'light'; }
  }
  function read() {
    try {
      var v = localStorage.getItem('studioos-theme');
      if (THEMES.indexOf(v) >= 0) return v;
    } catch (e) { /* storage unavailable */ }
    return systemTheme();
  }
  function choice() {
    try {
      var v = localStorage.getItem('studioos-theme');
      if (THEMES.indexOf(v) >= 0) return v;
    } catch (e) { /* storage unavailable */ }
    return 'device';
  }
  window.studioThemeChoice = choice;
  function apply(t) { document.documentElement.setAttribute('data-theme', THEMES.indexOf(t) >= 0 ? t : 'light'); }
  function syncButtons() {
    var t = choice();
    var b = document.querySelectorAll('[data-theme-set]');
    for (var i = 0; i < b.length; i++) b[i].setAttribute('aria-pressed', String(b[i].getAttribute('data-theme-set') === t));
  }
  window.setStudioTheme = function (t) {
    if (t !== 'device' && THEMES.indexOf(t) < 0) return;
    apply(t === 'device' ? systemTheme() : t);
    try {
      if (t === 'device') localStorage.removeItem('studioos-theme');
      else localStorage.setItem('studioos-theme', t);
    } catch (e) { /* the choice just lasts until the page closes */ }
    syncButtons();
  };
  try {                                             // follow the device while nothing else is picked
    window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', function () { if (choice() === 'device') apply(systemTheme()); });
  } catch (e) { /* older browser: it is read again on the next visit */ }
  apply(read());
  window.addEventListener('storage', function (e) {
    if (e.key === 'studioos-theme') {
      var t = read();
      apply(t);
      syncButtons();
    }
  });
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-theme-set]');
    if (b) window.setStudioTheme(b.getAttribute('data-theme-set'));
  });
  document.addEventListener('DOMContentLoaded', function () {
    var t = read();
    apply(t);
    syncButtons();
  });
}());
